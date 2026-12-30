"""Integrate the pinned Tide release with Sunday's existing local model supervisor."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import secrets
import tempfile

import httpx

from lamtools_core.async_tasks import finish_on_cancel

from . import tide_compact as t
from .assets import ARCHIVES, archive_present
from .binding import LiveEndpoint,LocalModelUnavailableError,local_key,publish
from .job import ModelJob, lifecycle
from .device import memory_snapshot
from .file_verification import Verification
from .diagnostics import redacted_error_lines
from .registry_io import write_model_config


# Internal item in the existing model registry. Not a registered deployment.
TIDE_VERIFICATION_REF = "_tide_verified_files_v1"


def reports_vision(item, model_id: str = t.MODEL_ID) -> bool:
    if not isinstance(item,dict) or item.get("id")!=model_id:return False
    arch=item.get("architecture")
    modes=arch.get("input_modalities") if isinstance(arch,dict) else None
    return isinstance(modes,list) and "image" in modes


async def require_live_vision(port: int, key: str, model_id: str = t.MODEL_ID) -> None:
    # Check the authenticated, already-owned runtime; a text-only launch must never be advertised as visual.
    async with httpx.AsyncClient(trust_env=False,follow_redirects=False,timeout=3) as client:
        reply=await client.get(f"http://127.0.0.1:{port}/v1/models/{model_id}",
                               headers={"Authorization":f"Bearer {key}"})
        reply.raise_for_status()
        if not reports_vision(reply.json(), model_id):
            raise ValueError("Tide 已启动，但没有可用的 Qwen4 视觉组件。")


async def _wait_tide_ready(job: ModelJob, port: int, key: str, model_id: str) -> None:
    """Control owns startup deadlines; Sunday remains responsive to stop and child exit."""
    from .runtime import discover, _check_startup_memory

    while True:
        _check_startup_memory(memory_snapshot())
        if (code := job.process.poll()) is not None:
            # Only the owned worker's recent diagnostic; not its
            # environment, input config, or generated local API key.
            readers = getattr(job, "readers", ())
            if len(readers) > 1:
                await asyncio.to_thread(readers[1].join, 0.5)
            known_secrets = (*getattr(job, "diagnostic_secrets", ()), key)
            errors = redacted_error_lines(getattr(job, "stderr", b""), known_secrets, limit=1800)
            if not errors:
                errors = redacted_error_lines(getattr(job, "stdout", b""), known_secrets, limit=1800)
            detail = "\n".join(errors)
            if "Sunday Tide: CUDA device unavailable" in detail:
                detail = "Tide 无法初始化 NVIDIA CUDA 显卡。请检查 Windows 图形设置及笔记本智能显卡切换模式，为 tide.exe 选择高性能独立显卡后重启模型。\n" + detail
            raise ValueError(f"Tide 未能启动（退出码 {code}）。" + ("\n" + detail if detail else ""))
        if job.owns(port):
            try:
                ids=await discover(port,key)
            except (httpx.HTTPError,TimeoutError,ValueError):
                ids=[]
            if model_id in ids and job.process.poll() is None and job.owns(port):
                    return
        await asyncio.sleep(.35)


class TideDeployment:
    # user:你加油，我希望我一觉醒来能在 constant 上用上 tide x Interact x tts x stt+(视觉完成之后只让出自己托管的模型权重，继续使用同一供应商。)
    async def unload_tide_weights(self, expected_endpoint: LiveEndpoint | None) -> bool:
        """Try to park only the matching Tide runtime. The caller pauses its next request until synthesis completes."""
        async with self.lock:
            endpoint, job, active = self.endpoint, self.job, self.active or {}
            port = active.get("port")
            model = active.get("model")
            if (endpoint is None or endpoint is not expected_endpoint or job is None
                    or active.get("tide") is not True or endpoint.engine != "strata"
                    or not t.tide_model_id(model) or endpoint.model != model
                    or endpoint.ref != active.get("ref") or type(port) is not int or not 1024 <= port <= 65535
                    or endpoint.base_url != f"http://127.0.0.1:{port}/v1" or not job.owns(port)):
                return False
            try:
                key = local_key(endpoint.base_url, {"local_runtime":"strata","local_ref":endpoint.ref}, model)
            except LocalModelUnavailableError:
                return False
            try:
                # The pinned controller does the atomic FIFO/queue check. Do not poll status then force termination.
                async with asyncio.timeout(12), httpx.AsyncClient(
                        trust_env=False,follow_redirects=False,timeout=10) as client:
                    reply = await client.post(f"{endpoint.base_url}/unload?wait=0",
                        json={"model":model},headers={"Authorization":f"Bearer {key}"})
                    if reply.status_code == 409:
                        return False
                    reply.raise_for_status()
                    info = reply.json()
            except (httpx.HTTPError,TimeoutError,OSError,ValueError):
                return False
            if not isinstance(info,dict):
                return False
            activity = info.get("activity")
            parked = (info.get("status") in ("unloaded","not loaded") and info.get("service") == "strata"
                      and info.get("model") == model and info.get("loaded") is False
                      and info.get("auto_load") is True and isinstance(activity,dict)
                      and activity.get("in_flight") == 0)
            if not parked:
                return False
            owner_verified = job.owns(port)
            lifecycle("park", job, reason="private_voice", port=port, owner_verified=owner_verified,
                      result="parked" if info["status"] == "unloaded" else "already_parked")
            return owner_verified

    async def _plan_tide_import(self, picked: Path, *, vision_enabled=True) -> None:
        from .runtime import _space
        self._check_storage()
        await self._refresh_device(force=True)
        if not t.bundle_exe().is_file():
            raise ValueError("此安装包不包含 Tide，请更新 Sunday。")
        roots = (self.root / "models",)
        locations = await asyncio.to_thread(t.candidates, self.weights, picked, roots)
        dependencies = await asyncio.to_thread(t.dependency_plan, locations, picked)
        if vision_enabled:
            dependencies += await asyncio.to_thread(t.vision_dependency_plan,self.root,self.weights,picked,os.environ)
        missing = sum(item["bytes"] for item in dependencies if item["state"] == "missing")
        def component_plan():
            rows = []
            for key, label in (("strata", "Strata Control"), ("tide_cuda", "CUDA 运行组件")):
                url, _, size = ARCHIVES[key]
                present = (
                    self.ready_backend == "strata" and self.directory is not None
                    if key == "strata" else (t.pinned_cuda_folder(t.old_cuda(self.root)) and
                        (not vision_enabled or t.configured_vision(self.root, os.environ) is not None or
                         t.verified_vision_exe(t.old_cuda(self.root) / "strata-vision.exe")))
                )
                rows.append({"name": label, "bytes": size,
                             "state": "present" if present or archive_present(self.cache / url.rsplit("/", 1)[1], size) else "missing"})
            return rows
        components = await asyncio.to_thread(component_plan)
        stamp = await asyncio.to_thread(t.stamp_path, picked)
        gpu = self.tide_gpu
        launch_issue = ("当前选了仅 CPU。请切回自动以尝试启动 Tide。" if self.cpu_only else
                        t.reason(gpu, imported=True))
        estimated = t.reason(gpu)
        warnings = ["已识别 .strata 文件。完整兼容性在准备时由引擎确认。"]
        if estimated and not launch_issue:
            warnings.append("低于官方一键配置的显存估算（12 GB 级显卡、8.4 GiB 可用）。"
                            "手选可用更小的预填充与显存驻留尝试启动；不保证运行。")
        if gpu is not None:
            warnings.append(f"当前可用显存 {gpu.free / 1024:.1f} GiB / {gpu.total / 1024:.1f} GiB。")
        # The existing one-use deployment ticket binds this selection; the
        # full content hash and conversion run only after the user starts.
        self._plan({"engine":"strata","tideImport":True,"name":picked.stem,"context":0,
                    "bytes":stamp.size,"gb":missing / 1e9,"launchIssue":launch_issue,
                    "dependencies":dependencies, "components":components, "visionEnabled":vision_enabled,
                    "warnings":warnings},
                   {"engine":"strata","tideImport":True,"ref":"tide-import-plan",
                    "path":str(picked),"stamp":stamp,"visionEnabled":vision_enabled})

    async def _queue_tide(self, picked=None, *, previous_ref=None, previous_digest=None, library_ref=None, vision_enabled=True):
        # (选择一次后验真、找齐资产并托管。)
        from .runtime import _space
        self._check_storage()
        if self.cpu_only:raise ValueError("当前选了仅 CPU。Tide 初版需要 NVIDIA 显卡，请先关闭仅 CPU。")
        await self._refresh_device(force=True)
        if error:=t.reason(self.tide_gpu, imported=picked is not None):raise ValueError(error)
        if not t.bundle_exe().is_file():
            raise ValueError("此安装包不包含 Tide，请使用 Strata 预置或更新 Sunday。")
        capacity=memory_snapshot()
        if picked is None and (capacity.get("ramFreeMiB",0)<t.MIN_RAM or capacity.get("commitFreeMiB",0)<t.MIN_COMMIT):
            raise ValueError("当前内存余量不足，请关闭其他大型程序。建议使用 32 GB 内存的电脑。")
        roots = (self.root / "models",)
        locations=await asyncio.to_thread(t.candidates,self.weights,picked,roots)
        dependencies=await asyncio.to_thread(t.dependency_plan, locations, picked)
        if vision_enabled:
            dependencies += await asyncio.to_thread(t.vision_dependency_plan,self.root,self.weights,picked,os.environ)
        missing=sum(item["bytes"] for item in dependencies if item["state"] == "missing")
        if _space(self.weights)<missing+t.PREPARE_BYTES:
            raise ValueError("模型盘空间不足。请选择空间更充足的本机模型目录。")
        self.plan,self.spec,self.error=None,{},""
        self.loading={"engine":"strata","name":picked.stem if picked is not None else t.NAME,
                      "context":t.CTX,"tide":True,"custom":picked is not None,"dependencies":dependencies,"ref":previous_ref or library_ref or t.REF}
        self._schedule(lambda:self._tide_deploy(picked, previous_ref=previous_ref,
                                               previous_digest=previous_digest, companion_roots=roots, library_ref=library_ref, vision_enabled=vision_enabled),"verify")

    def _save_tide_verification(self, verification: Verification) -> None:
        registered = self._registry()
        before = registered.get(TIDE_VERIFICATION_REF, {}).get("files", {})
        if verification.records != before:
            # Keep this hidden from older registries too (no matching storage).
            registered[TIDE_VERIFICATION_REF] = {"engine": "strata", "storage": "", "files": verification.records}
            write_model_config(self.file, json.dumps(registered, ensure_ascii=False))

    async def _close_tide_preparation(self, job: ModelJob) -> None:
        # A finished converter can still have native handles and log readers
        # to join. Don't block Core or start the next worker until they close.
        async def close():
            await asyncio.to_thread(job.close)
            if self.job is job:
                self.job = None

        await finish_on_cancel(close(), name="tide-preparation-close")

    async def _prepare_tide_vision(self, control, dlls, picked, progress, verification, env, on_asset):
        # The official sidecar comes from the same pinned CUDA archive as the
        # DLLs. Reuse an exact already-converted projector; otherwise convert
        # the publisher's verified Vision.strata using the pinned Control tool.
        target=t.vision_projector(self.weights)
        reader=dlls/"strata-vision.exe"
        if not await asyncio.to_thread(t.verified_vision_exe,reader):
            raise ValueError("Tide 视觉组件校验未通过。")
        if target.exists():
            if target.stat().st_size!=t.VISION_MMPROJ_SIZE or await asyncio.to_thread(t.hash_file,target)!=t.VISION_MMPROJ_SHA:
                raise ValueError("Tide 视觉权重校验未通过，请重新获取。")
        else:
            source=await t.acquire_vision_source(self.weights,picked,progress,verification=verification,
                                                manager=self.pinned_transfer_manager,on_task=self._record_transfer)
            on_asset(t.VISION_SOURCE.filename,"verified")
            verification.confirm_paths()
            target.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent,prefix="vision-prepare-") as temp:
                output=Path(temp)/target.name
                self.phase="load"
                self.job=job=ModelJob([str(control/"python"/"python.exe"),"-I","-B","-X","utf8","-u",
                                       str(control/"tools"/"qwen4_vision_strata_to_gguf.py"),
                                       "--strata",str(source),"--out",str(output)],control,env)
                try:
                    async with asyncio.timeout(180):
                        while job.process.poll() is None:
                            await asyncio.sleep(.35)
                    if job.process.poll()!=0 or not output.is_file():
                        raise ValueError("Tide 视觉权重转换失败，请重试。")
                    if output.stat().st_size!=t.VISION_MMPROJ_SIZE or await asyncio.to_thread(t.hash_file,output)!=t.VISION_MMPROJ_SHA:
                        raise ValueError("Tide 视觉权重转换结果校验未通过。")
                    if not target.exists():
                        output.rename(target)
                    elif target.stat().st_size!=t.VISION_MMPROJ_SIZE or await asyncio.to_thread(t.hash_file,target)!=t.VISION_MMPROJ_SHA:
                        raise ValueError("Tide 视觉权重在准备时发生变化。")
                except Exception as error:
                    from .diagnostics import startup_report
                    self.error_diagnostic = startup_report(phase="vision_prepare", loading=self.loading, device=self.device,
                                                           error=error, job=job, exit_code=job.process.poll())
                    raise
                finally:
                    await self._close_tide_preparation(job)
        return t.VisionAssets(reader,target)

    async def _tide_deploy(self, picked, *, previous_ref=None, previous_digest=None, companion_roots=(), library_ref=None, vision_enabled=True):
        from .runtime import child_env, managed_port, check_port, _check_startup_memory
        vision=t.configured_vision(self.root,os.environ) if vision_enabled else None
        exe,worker=await asyncio.gather(asyncio.to_thread(t.bundle_check),asyncio.to_thread(t.worker_script))
        def progress(phase,pct):
            self.phase,self.progress=phase,pct

        registry_verification = self._registry().get(TIDE_VERIFICATION_REF, {})
        verification = Verification(registry_verification.get("files"))
        imported = await t.identify_import(picked, progress, verification=verification) if picked is not None else None
        # Old path-based records could only have been created with the official
        # weights. A silently replaced file must not take over an existing model.
        if previous_ref is not None and imported is not None:
            if imported.digest != (previous_digest or t.MODEL.digest):
                self._save_tide_verification(verification)
                raise ValueError("本机模型文件内容已改变。请重新选择它作为新模型导入。")
        # A provisional library record may be a newly acquired copy of a registered
        # model. Preserve the registered content identity and existing chats.
        registry = self._registry()
        canonical = None
        if imported is not None:
            canonical = next((r for r,v in registry.items() if v.get("model") == imported.model_id and
                (v.get("strata_digest")==imported.digest or imported.is_official and r==t.REF)),None)
        ref = previous_ref or canonical or library_ref or (imported.ref if imported else t.REF)
        model_id = imported.model_id if imported else t.MODEL_ID
        name = imported.name if imported else t.NAME
        port=self._registry().get(ref,{}).get("port",0)
        if port:check_port(port)
        port=managed_port(port)
        key=secrets.token_urlsafe(32)
        self.profile=tempfile.TemporaryDirectory(prefix="sunday-tide-",ignore_cleanup_errors=True)
        home=Path(self.profile.name)
        env=child_env(home)
        env.update(STRATA_API_KEY=key,HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",
                   CUDA_DEVICE_ORDER="PCI_BUS_ID",CUDA_VISIBLE_DEVICES="0")

        control=await self._engine("strata")
        def on_asset(name, state):
            for row in (self.loading or {}).get("dependencies", ()):
                if row["name"] == name and row["state"] != "imported":
                    row["state"] = state
                    break
        main,ple,tokenizer=await t.acquire_models(self.weights,picked,progress,companion_roots=companion_roots,
                                                verification=verification, manager=self.pinned_transfer_manager,
                                                on_task=self._record_transfer, on_asset=on_asset)
        verification.confirm_paths()
        # Remember validated content even if the engine later fails to start.
        # This does not register/rebind a model or mark any failed read as verified.
        self._save_tide_verification(verification)
        dlls,self.tide_cuda=await t.get_cuda(self.root,self.cache,progress, transfer=self.download_call,
                                             manager=self.pinned_transfer_manager, on_task=self._record_transfer,
                                             need_vision=vision_enabled and vision is None)
        if vision_enabled and vision is None:
            vision=await self._prepare_tide_vision(control,dlls,picked,progress,verification,env,on_asset)
            self._save_tide_verification(verification)
        req,out=home/"prepare.json",home/"prepared.json"
        req.write_text(json.dumps(dict(main=str(main),ple=str(ple),tokenizers=list(map(str,tokenizer)),
                                       target=str(t.prepared_folder(self.weights,main,imported)),
                                       reuse_upstream=imported is None or imported.is_official),ensure_ascii=False),encoding="utf-8")
        entry=[str(control/"python"/"python.exe"),"-I","-B","-X","utf8","-u",str(worker)]
        self.phase="load"
        verification.confirm_paths()
        self.job=ModelJob([*entry,"prepare",str(control),str(req),str(out)],control,env)
        # A cold HDD store can spend several minutes writing the prepared views.
        await_seconds = 600 if self.media == "hdd" else 300
        async with asyncio.timeout(await_seconds):
            while self.job.process.poll() is None:
                _check_startup_memory(memory_snapshot())
                await asyncio.sleep(.35)
        if self.job.process.poll()!=0 or not out.is_file():
            if imported is not None and not imported.is_official:
                raise ValueError("无法为所选 .strata 生成 Tide 部署文件。请检查模型是否兼容 Qwen4-35B-A3B，以及模型盘空间。")
            raise ValueError("Compact 准备失败。请检查模型文件和模型盘空间后重试。")
        lifecycle("stop", self.job, reason="prepare_complete", exit_code=0)
        await self._close_tide_preparation(self.job)
        verification.confirm_paths()
        files={k:Path(v).resolve(strict=True) for k,v in json.loads(out.read_text(encoding="utf-8")).items()}
        if set(files)!={"gguf","pack","profile"} or any(not path.is_relative_to(self.weights.resolve()) for path in files.values()):
            raise ValueError("模型准备结果不一致，未启动。")
        gpu = await asyncio.to_thread(t.gpu_snapshot)
        if error:=t.reason(gpu, imported=picked is not None):raise ValueError(error)
        # The pinned engine already uses mmap experts and growing INT8 KV.
        # Scale transient prefill and resident KV, not reported model limits.
        small_gpu = bool(picked is not None and t.reason(gpu))
        cfg=home/"launch.json"
        cfg.write_text(json.dumps(t.launch_profile(exe,dlls,files["gguf"],files["pack"],files["profile"],
                                                   ple,home,port,vision=vision,model_id=model_id,small_gpu=small_gpu),ensure_ascii=False),encoding="utf-8")
        self.job=job=ModelJob([*entry,"serve",str(control),str(cfg),str(exe),str(port)],control,env)
        # The source weights can live on another drive from the prepared cache.
        # Pinned Strata Control already monitors startup progress and exits on
        # real initialization failure. A separate wall-clock deadline here
        # only preempts its result; keep the cancellable wait for actual ready.
        await _wait_tide_ready(job,port,key,model_id)
        verification.confirm_paths()
        public=dict(engine="strata",ref=ref,model=model_id,name=name,context=t.CTX,port=port,tide=True,
                    custom=bool(imported and not imported.is_official), capability="text")
        if vision is not None:
            await require_live_vision(port,key,model_id)
            public["capability"]="multimodal"
        registered=self._registry()
        selected_source = {"path":str(imported.path),"strata_digest":imported.digest} if imported is not None else {}
        provisional = registered.pop(library_ref, {}) if library_ref and library_ref != ref else {}
        previous = registered.pop(ref, {})
        registered[ref]={**provisional, **previous, **public,"storage":str(self.weights),**selected_source,
                         "configured":True,"acquisition":"ready","visionEnabled":vision_enabled}
        write_model_config(self.file,json.dumps(registered,ensure_ascii=False))
        self.active=public
        # First full Agent prefill is also disk-bound. Keep the normal idle
        # policy for SSD, remote providers and all already-started generations.
        self.endpoint=LiveEndpoint("strata",ref,f"http://127.0.0.1:{port}/v1",model_id,key,lambda:job.owns(port),
                                   first_reply_seconds=720 if self.media == "hdd" else None,
                                   owner_status=lambda: job.owner_status(port), capability=public["capability"])
        publish(self.endpoint)
        lifecycle("ready", job, port=port, engine="strata", tide=True)
        self.memory_watch=asyncio.create_task(self._watch_memory(job))
