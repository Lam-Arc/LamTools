"""Integrate the pinned Tide release with Sunday's existing local model supervisor."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile

import httpx

from . import tide_compact as t
from .binding import LiveEndpoint,publish
from .job import ModelJob
from .device import memory_snapshot
from lamtools_core.config.root import atomic_write_text


class TideDeployment:
    async def _queue_tide(self, picked=None):
        # (选择一次后验真、找齐资产并托管。)
        from .runtime import _space
        self._check_storage()
        if self.cpu_only:raise ValueError("当前选了仅 CPU。Tide 初版需要 NVIDIA 显卡，请先关闭仅 CPU。")
        await self._refresh_device(force=True)
        if error:=t.reason(self.tide_gpu):raise ValueError(error)
        if not t.bundle_exe().is_file():
            raise ValueError("此安装包不包含 Tide，请使用 Strata 预置或更新 Sunday。")
        capacity=memory_snapshot()
        if capacity.get("ramFreeMiB",0)<t.MIN_RAM or capacity.get("commitFreeMiB",0)<t.MIN_COMMIT:
            raise ValueError("当前内存余量不足，请关闭其他大型程序。建议使用 32 GB 内存的电脑。")
        locations=await asyncio.to_thread(t.candidates,self.weights,picked)
        missing=await asyncio.to_thread(t.missing_bytes,locations)
        if _space(self.weights)<missing+t.PREPARE_BYTES:
            raise ValueError("模型盘空间不足。请选择空间更充足的本机模型目录。")
        self.plan,self.spec,self.error=None,{},""
        self.loading={"engine":"strata","name":t.NAME,"context":t.CTX,"tide":True}
        self._schedule(lambda:self._tide_deploy(picked),"verify")

    async def _tide_deploy(self, picked):
        from .runtime import child_env,_free_port,check_port,low_memory,MEMORY_NOTICE,discover
        exe,worker=await asyncio.gather(asyncio.to_thread(t.bundle_check),asyncio.to_thread(t.worker_script))
        ref=t.REF if picked is None else t.REF+"-"+hashlib.sha256(os.path.normcase(str(picked)).encode()).hexdigest()[:16]
        port=self._registry().get(ref,{}).get("port",0)
        if port:check_port(port)
        port=_free_port(port)
        key=secrets.token_urlsafe(32)
        self.profile=tempfile.TemporaryDirectory(prefix="sunday-tide-",ignore_cleanup_errors=True)
        home=Path(self.profile.name)
        env=child_env(home)
        env.update(STRATA_API_KEY=key,HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",
                   CUDA_DEVICE_ORDER="PCI_BUS_ID",CUDA_VISIBLE_DEVICES="0")

        def progress(phase,pct):
            self.phase,self.progress=phase,pct

        control=await self._engine("strata")
        main,ple,tokenizer=await t.acquire_models(self.weights,picked,progress)
        dlls,self.tide_cuda=await t.get_cuda(self.root,self.cache,progress)
        req,out=home/"prepare.json",home/"prepared.json"
        req.write_text(json.dumps(dict(main=str(main),ple=str(ple),tokenizers=list(map(str,tokenizer)),
                                       target=str(t.prepared_folder(self.weights,main))),ensure_ascii=False),encoding="utf-8")
        entry=[str(control/"python"/"python.exe"),"-I","-B","-X","utf8","-u",str(worker)]
        self.phase="load"
        self.job=ModelJob([*entry,"prepare",str(control),str(req),str(out)],control,env)
        # A cold HDD store can spend several minutes writing the prepared views.
        await_seconds = 600 if self.media == "hdd" else 300
        async with asyncio.timeout(await_seconds):
            while self.job.process.poll() is None:
                if low_memory(memory_snapshot()):raise ValueError(MEMORY_NOTICE)
                await asyncio.sleep(.35)
        if self.job.process.poll()!=0 or not out.is_file():
            raise ValueError("Compact 准备失败。请检查模型文件和模型盘空间后重试。")
        self.job.close();self.job=None
        files={k:Path(v).resolve(strict=True) for k,v in json.loads(out.read_text(encoding="utf-8")).items()}
        if set(files)!={"gguf","pack","profile"} or any(not path.is_relative_to(self.weights.resolve()) for path in files.values()):
            raise ValueError("模型准备结果不一致，未启动。")
        if error:=t.reason(await asyncio.to_thread(t.gpu_snapshot)):raise ValueError(error)
        cfg=home/"launch.json"
        cfg.write_text(json.dumps(t.launch_profile(exe,dlls,files["gguf"],files["pack"],files["profile"],
                                                   ple,home,port),ensure_ascii=False),encoding="utf-8")
        self.job=job=ModelJob([*entry,"serve",str(control),str(cfg),str(exe),str(port)],control,env)
        # The previously tested HDD exhausted 180 seconds before opening its
        # port. Preserve the faster SSD limit and keep cancel/memory checks.
        startup_seconds = 720 if self.media == "hdd" else 180
        async with asyncio.timeout(startup_seconds):
            while True:
                if low_memory(memory_snapshot()):raise ValueError(MEMORY_NOTICE)
                if job.process.poll() is not None:raise ValueError("Tide 未能启动。请检查显卡、显存和模型盘。")
                if job.owns(port):
                    try:
                        ids=await discover(port,key)
                    except (httpx.HTTPError,TimeoutError,ValueError):
                        ids=[]
                    if t.MODEL_ID in ids:break
                await asyncio.sleep(.35)
        public=dict(engine="strata",ref=ref,model=t.MODEL_ID,name=t.NAME,context=t.CTX,port=port,tide=True)
        registered=self._registry()
        registered[ref]={**public,"storage":str(self.weights),**({"path":str(picked)} if picked is not None else {})}
        atomic_write_text(self.file,json.dumps(registered,ensure_ascii=False))
        self.active=public
        # First full Agent prefill is also disk-bound. Keep the normal idle
        # policy for SSD, remote providers and all already-started generations.
        self.endpoint=LiveEndpoint("strata",ref,f"http://127.0.0.1:{port}/v1",t.MODEL_ID,key,lambda:job.owns(port),
                                   first_reply_seconds=720 if self.media == "hdd" else None)
        publish(self.endpoint)
        self.memory_watch=asyncio.create_task(self._watch_memory(job))
