"""user:“实现这个插件，也正好实验我们的新插件架构”+(宿主仅作生命周期和审批桥接，业务全部交由一个 Rust 控制器)。"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
import subprocess
from lamtools_core.tool import ToolResult

ROOT = Path(__file__).resolve().parent


def _consume_transaction(task):
    if not task.cancelled():
        task.exception()


class NetworkRuntime:
    def __init__(self, context):
        self.context = context
        self.data_dir = Path(context.app_data_dir or context.data_dir or ROOT) / 'plugins' / 'easynet' / 'data'
        self.process = None
        self._lock = asyncio.Lock()
        self._sequence = 0
        self._stopping = False
        self._engine_lock = asyncio.Lock()
        self._job = None
        self._protocol_failed = False
        # user:“改名儿是小事儿 主要是够不够 easy 和Stable”+(控制器异常退出后要能自己拉起来，用户不必重启整个应用)。
        self._context = None
        self._last_restart = 0.0
        self._watchdog = None
        self._shutting_down = False
        self._proxy_desired = False
        from .subscription_jobs import SubscriptionJobs
        self._subscriptions = SubscriptionJobs(self._call_once, self._prepare_subscription_engine)

    @property
    def lifecycle_processes(self):
        return [self.process] if self.process is not None and not self._stopping else []

    @property
    def tool_handlers(self):
        return {'network_download': self.network_download}

    async def network_download(self, call):
        # user:“把 download 给做成一个工具，传参下载链接，可指定为前台和后台，以及路径”+(薄封装现有 aria2 队列；后台立即返回，前台轮询到结束或超时)。
        args = call.arguments if isinstance(call.arguments, dict) else {}
        # user:“修”+(下载参数原样交给 Rust 统一验证和补默认值；工具只管理等待方式)。
        fields = ('url', 'filename', 'directory', 'connections', 'proxy', 'route', 'sha256', 'bytes_per_second')
        # JSON null means "not supplied": a strict schema exposes every
        # property, so a model with nothing to say sends null. Forwarding it
        # made the controller reject the whole download ("限速应为非负整数").
        payload = {key: args[key] for key in fields if args.get(key) is not None}
        url = payload.get('url', '')
        filename = payload.get('filename', '')
        directory = payload.get('directory', '')
        try:
            added = await self.call('transfer.add', payload)
        except Exception as exc:  # noqa: BLE001 - tool handlers report failures instead of raising
            return ToolResult(call_id=call.id, name=call.name, status='failed', error=str(exc))
        gid = str(added.get('gid') or '')
        directory = str(added.get('directory') or directory)
        result = {
            'gid': gid,
            'filename': str(added.get('filename') or filename),
            'directory': directory,
            'url': url,
        }
        if args.get('foreground') is not True:
            result['status'] = str(added.get('status') or 'waiting')
            return ToolResult(call_id=call.id, name=call.name, status='ok', content=json.dumps(result, ensure_ascii=False))
        try:
            wait_seconds = max(1, min(900, int(args.get('wait_seconds') or 300)))
        except (TypeError, ValueError):
            wait_seconds = 300
        deadline = time.monotonic() + wait_seconds
        status = 'unknown'
        while time.monotonic() < deadline:
            try:
                snapshot = await self.call('transfer.list', {})
            except Exception as exc:  # noqa: BLE001
                result.update({'status': 'unknown', 'error': str(exc)})
                return ToolResult(call_id=call.id, name=call.name, status='failed', content=json.dumps(result, ensure_ascii=False), error=str(exc))
            row = next((item for item in snapshot.get('tasks', []) if item.get('gid') == gid), None)
            status = str(row.get('status') or '') if row else ''
            if status == 'complete':
                result.update({
                    'status': 'complete',
                    'path': str(Path(directory) / result['filename']) if directory else result['filename'],
                    'total_bytes': row.get('totalLength', ''),
                })
                return ToolResult(call_id=call.id, name=call.name, status='ok', content=json.dumps(result, ensure_ascii=False))
            if status in {'error', 'removed'}:
                result['status'] = status
                result['error'] = str(row.get('errorCode') or '下载未完成')
                return ToolResult(call_id=call.id, name=call.name, status='failed', content=json.dumps(result, ensure_ascii=False), error=result['error'])
            if status in {'paused', 'recoverable'}:
                result.update({'status': status, 'still_running': False})
                return ToolResult(call_id=call.id, name=call.name, status='ok', content=json.dumps(result, ensure_ascii=False))
            await asyncio.sleep(min(1.5, max(0, deadline - time.monotonic())))
        result.update({'status': status or 'unknown', 'still_running': status in {'active', 'waiting'}, 'timed_out': True, 'waited_seconds': wait_seconds})
        return ToolResult(call_id=call.id, name=call.name, status='ok', content=json.dumps(result, ensure_ascii=False))

    async def start(self, context, *, preserve_subscriptions=False):
        self._context = context
        if self.process is not None and self.process.returncode is None:
            return
        if os.name != 'nt':
            raise RuntimeError('Network Exploration 当前仅支持 Windows 桌面端')
        binary = ROOT / 'bin' / 'sunday-network-controller.exe'
        if not binary.is_file():
            raise RuntimeError('缺少 Rust 控制器，请运行 scripts/build-network-controller.ps1 后重启 Sunday')
        self.data_dir.mkdir(parents=True, exist_ok=True)
        # Credentials and the temporary Mihomo YAML are private to this Windows
        # account. No elevation, user profile configuration or system ACL is changed.
        account = await asyncio.create_subprocess_exec('whoami', '/user', '/fo', 'csv', '/nh', stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        output, _ = await account.communicate()
        import csv
        sid = next(csv.reader(output.decode(errors='replace').strip().splitlines()))[-1]
        if not sid.startswith('S-1-'):
            raise RuntimeError('无法确认当前 Windows 用户，未启动网络服务')
        permissions = await asyncio.create_subprocess_exec('icacls.exe', str(self.data_dir), '/inheritance:r', '/grant:r', f'*{sid}:(OI)(CI)F', '*S-1-5-18:(OI)(CI)F', stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        if await permissions.wait() != 0:
            raise RuntimeError('无法保护插件凭据目录，未启动网络服务')
        self._stopping = False
        self._protocol_failed = False
        self.process = await asyncio.create_subprocess_exec(str(binary), str(self.data_dir), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=5 * 1024 * 1024, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            from .process_job import ProcessJob
            self._job = ProcessJob(self.process.pid)
            if self._watchdog is None or self._watchdog.done():
                self._shutting_down = False
                self._watchdog = asyncio.create_task(self._watch())
            state = await self.call('status', {})
            # user:“尤其是代理、加速和下载的关系”+(仅恢复控制器记住的应用内线路，不隐式应用系统设置)
            await self.call('routes.restore', {})
            if any(row.get('status') not in {'complete', 'removed'} for row in state.get('downloads', [])):
                await self.call('transfer.recover', {})
        except BaseException:
            await self.stop(preserve_subscriptions=preserve_subscriptions)
            raise

    @staticmethod
    def _needs_restart(message):
        return any(marker in message for marker in ('未运行', '提前退出', '响应格式无效', '响应不匹配'))

    async def _restart_controller(self):
        now = time.monotonic()
        if now - self._last_restart < 20:
            raise RuntimeError('网络控制器刚刚重启过，请稍后再试')
        self._last_restart = now
        context = self._context
        if context is None:
            raise RuntimeError('网络控制器未运行，且缺少重启所需的上下文')
        desired = self._proxy_desired
        try:
            await self.stop(context, preserve_subscriptions=True)
        except RuntimeError:
            pass
        await self.start(context, preserve_subscriptions=True)
        if desired:
            try:
                await self._call_once('proxy.start', {})
            except Exception:  # noqa: BLE001 - 恢复失败不影响控制器已经回来
                pass

    async def _watch(self):
        # user:“改名儿是小事儿 主要是够不够 easy 和Stable”+(后台静默崩溃时自己恢复，用户看到的只是短暂重连，而不是整个插件变成未就绪)。
        while not self._shutting_down:
            await asyncio.sleep(5)
            try:
                async with self._lock:
                    process = self.process
                    dead = process is None or process.returncode is not None or self._protocol_failed
                if dead:
                    await self._restart_controller()
                else:
                    await self._call_once('routes.current', {})
            except Exception:  # noqa: BLE001 - 看门狗不能把插件带崩
                continue

    async def _prepare_subscription_engine(self):
        from .engine_install import ensure_bundled_engine
        async with self._engine_lock:
            await ensure_bundled_engine(
                ROOT, self.data_dir, 'mihomo', preserve_existing_geo=self._proxy_desired,
            )

    async def call(self, method, params):
        if method == 'proxy.config':
            return self._subscriptions.start(params)
        if method == 'proxy.subscriptions' and params.get('action') == 'activate':
            choice = params.get('id')
            if not isinstance(choice, str) or not choice:
                raise ValueError('缺少订阅 ID')
            return self._subscriptions.start({}, choice=choice)
        if method == 'proxy.subscription_job':
            return await self._subscriptions.control(params)
        try:
            return await self._call_once(method, params)
        except RuntimeError as exc:
            if not self._needs_restart(str(exc)):
                raise
            await self._restart_controller()
            return await self._call_once(method, params)

    async def _call_once(self, method, params):
        # user:“建议还是集成一下吧，尽量不把这些安装操作留给用户”+(随插件提供并自动准备成熟内核，页面不要求用户安装)。
        if method in {'proxy.start', 'transfer.add', 'transfer.recover'}:
            from .engine_install import ensure_bundled_engine
            async with self._engine_lock:
                await ensure_bundled_engine(ROOT, self.data_dir, 'mihomo' if method == 'proxy.start' else 'aria2')
        sent = asyncio.Event()
        transaction = asyncio.create_task(self._pipe_rpc(method, params, sent))
        try:
            return await asyncio.shield(transaction)
        except asyncio.CancelledError:
            if not sent.is_set():
                # A disconnected caller's still-queued request must not execute.
                transaction.cancel()
            # Once written, the controller owes this request exactly one
            # response. The transaction owns the lock and drains that response
            # without the lifetime of a page, WebSocket, or caller.
            transaction.add_done_callback(_consume_transaction)
            raise

    async def _pipe_rpc(self, method, params, sent):
        async with self._lock:
            process = self.process
            if process is None or process.returncode is not None or self._protocol_failed:
                raise RuntimeError('网络控制器未运行，请重新启用插件；原有状态会保留')
            self._sequence += 1
            request_data = {'id': self._sequence, 'method': method, 'params': params}
            if method in {'transfer.add', 'transfer.action', 'accelerator.start', 'accelerator.stop'}:
                from lamtools_core.config.network import transfer_policy_snapshot
                request_data['network'] = transfer_policy_snapshot()
            request = json.dumps(request_data, ensure_ascii=False).encode() + b'\n'
            if len(request) > 2 * 1024 * 1024:
                raise ValueError('请求超过 2 MB')
            try:
                async with asyncio.timeout(90):
                    sent.set()
                    process.stdin.write(request)
                    await process.stdin.drain()
                    # user:“调查并检修 constant 内 sunday 出现过的所有报错，整理并给出方案，然后修复，不要出错”+(EOF 是进程退出，非 JSON；异常帧会破坏请求对应关系，必须废弃这条流)。
                    raw = await process.stdout.readline()
                    if not raw:
                        raise RuntimeError('网络控制器提前退出，未返回响应；请检查是否重复启动或控制器状态异常')
                    try:
                        response = json.loads(raw)
                    except (ValueError, UnicodeError) as exc:
                        raise RuntimeError('网络控制器响应格式无效') from exc
                    if not isinstance(response, dict) or not ('result' in response or 'error' in response):
                        raise RuntimeError('网络控制器响应格式无效')
                    if response.get('id') != self._sequence:
                        raise RuntimeError('网络控制器响应不匹配')
            except BaseException:
                # A cancelled read must never leave a response for the next call.
                # Closing stdin lets Rust restore its owned network settings.
                if process.stdin:
                    process.stdin.close()
                from lamtools_core.distribution import clear_local_route
                clear_local_route(self)
                self._protocol_failed = True
                raise
            if 'routes' in response:
                self._sync_distribution_route(response['routes'])
            if 'error' in response:
                raise ValueError(response['error'])
            return response['result']

    async def install_engine(self, params):
        from .engine_install import install_engine
        return await install_engine(self.data_dir, params)

    def _sync_distribution_route(self, routes):
        from lamtools_core.config.network import register_easynet_routes
        self._proxy_desired = bool(routes.get('proxy'))

        def url(port):
            return f"http://127.0.0.1:{port}" if type(port) is int and 0 < port <= 65535 else ""

        if 'proxy_endpoint' in routes or 'accelerator_endpoint' in routes:
            register_easynet_routes(
                self, proxy=url(routes.get('proxy_endpoint')), accelerator=url(routes.get('accelerator_endpoint')),
            )
        else:
            endpoint = routes.get('distribution') or {}
            kind, port = endpoint.get('kind'), endpoint.get('port')
            register_easynet_routes(
                self, proxy=url(port) if kind == 'proxy' else "",
                accelerator=url(port) if kind == 'accelerator' else "",
            )

    async def stop(self, context=None, *, preserve_subscriptions=False):
        if not preserve_subscriptions:
            await self._subscriptions.stop()
        from lamtools_core.distribution import clear_local_route
        clear_local_route(self)
        self._shutting_down = True
        watchdog = self._watchdog
        self._watchdog = None
        if watchdog is not None and not watchdog.done():
            watchdog.cancel()
        self._stopping = True
        process = self.process
        if process is None or process.returncode is not None:
            if self._job:
                self._job.close()
                self._job = None
            self._check_restored()
            return
        if process.stdin:
            process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 25)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
        finally:
            if self._job:
                self._job.close()
                self._job = None
        self._check_restored()

    def _check_restored(self):
        state_file = self.data_dir / 'state.json'
        if state_file.is_file():
            state = json.loads(state_file.read_text(encoding='utf-8'))
            if any(row.get('status') in {'applied', 'prepared', 'recovery_required'} for row in state.get('transactions', [])):
                raise RuntimeError('网络配置尚未完全恢复；已保留快照，请在重新启用插件后核对恢复记录')


def create_plugin(context):
    runtime = NetworkRuntime(context)
    return {'runtime': runtime, 'tool_handlers': runtime.tool_handlers}


async def manifest_tool(call):
    return ToolResult(call_id=call.id, name=call.name, status='failed', error='网络运行时尚未启动，请重新启用网络插件')
