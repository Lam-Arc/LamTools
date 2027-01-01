"""Actual local subprocesses; no desktop, external server, or fake PID kills."""
import asyncio
import datetime
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from lamtools_core.tool import command_runner as runner
from lamtools_core.runtime.background_processes import BackgroundProcessRegistry

class BackgroundOwnershipTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.cwd=Path(self.temp.name)
        self.registry=BackgroundProcessRegistry()
        self.handles=[]
        original=subprocess.Popen
        def capture(*args,**kwargs):
            handle=original(*args,**kwargs)
            self.handles.append(handle)
            return handle
        self.patcher=patch.object(runner.subprocess,'Popen',side_effect=capture)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.addCleanup(self.temp.cleanup)
    async def asyncTearDown(self):
        for handle in self.handles:
            if handle.poll() is None: handle.kill()
            handle.wait(timeout=2)
    async def start(self, marker='hello', **kwargs):
        return await runner._run_background_subprocess(
            [sys.executable,'-u','-c',f'import time,sys; print({marker!r}); print({marker!r},file=sys.stderr); time.sleep(20)'],
            cwd=self.cwd,command='same command',process_registry=self.registry,
            session_id='test',run_id='run',**kwargs)
    async def wait_for(self,pred, limit=3):
        deadline=time.monotonic()+limit
        while not pred():
            if time.monotonic()>deadline: self.fail('condition not reached')
            await asyncio.sleep(.01)
    async def test_concurrent_logs_distinct_and_correct(self):
        class Frozen(datetime.datetime):
            @classmethod
            def now(cls,*args,**kwargs):
                return cls(2026,12,31,10,0,0)
        with patch.object(runner.datetime,'datetime',Frozen):
            a,b=await asyncio.gather(self.start('alpha'),self.start('beta'))
        self.assertEqual((a.exit_code,b.exit_code),(0,0))
        for key in ('stdout_log','stderr_log'):
            self.assertNotEqual(a.metadata[key],b.metadata[key])
            self.assertEqual(Path(a.metadata[key]).read_text().strip(),'alpha')
            self.assertEqual(Path(b.metadata[key]).read_text().strip(),'beta')
    async def test_cancel_probe_is_prompt(self):
        # Bound but not listening: never contact any unrelated service.
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
            probe=runner._BackgroundHttpProbe(f'http://127.0.0.1:{port}/',timeout_seconds=2.5)
            task=asyncio.create_task(self.start(http_probe=probe))
            await self.wait_for(lambda: bool(self.handles))
            await asyncio.sleep(.65)
            start=time.monotonic()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
            elapsed=time.monotonic()-start
            print('probe cancel ms:',round(elapsed*1000,1))
            await self.wait_for(lambda: self.handles[0].poll() is not None)
            self.assertLess(elapsed,.8)
            self.assertFalse(self.registry.list())
    async def test_repeated_cancel_while_registering_drains(self):
        entered=threading.Event(); release=threading.Event()
        register=self.registry.register
        def register_late(*a,**kw):
            entered.set()
            if not release.wait(3): raise RuntimeError('test registration gate timed out')
            return register(*a,**kw)
        with patch.object(self.registry,'register',side_effect=register_late):
            task=asyncio.create_task(self.start())
            try:
                await self.wait_for(entered.is_set)
                task.cancel(); await asyncio.sleep(.03)
                task.cancel(); await asyncio.sleep(.03)
                premature=task.done()
            finally: release.set()
            with self.assertRaises(asyncio.CancelledError): await task
            # On the broken path a worker can publish after the caller has returned.
            await asyncio.sleep(.12)
            self.assertFalse(premature,'cancel completed before worker settled')
            self.assertFalse(self.registry.list())
            self.assertIsNotNone(self.handles[0].poll())
    async def test_completed_persistent_ownership_not_cancelled_by_run_cleanup(self):
        result=await self.start(persistent=True)
        self.assertEqual(result.exit_code,0)
        self.assertEqual(self.registry.cleanup_run('test','run'),[])
        self.assertIsNone(self.handles[0].poll())
        self.assertEqual(self.registry.kill('test',result.metadata['pid']),'terminated')
    async def test_other_run_is_not_killed(self):
        result=await self.start()
        self.assertEqual(result.exit_code,0)
        self.assertEqual(self.registry.cleanup_run('test','unrelated'),[])
        self.assertIsNone(self.handles[0].poll())
        self.assertEqual(self.registry.kill('test',result.metadata['pid']),'terminated')
    async def test_cancel_during_startup(self):
        t=asyncio.create_task(self.start())
        await self.wait_for(lambda:bool(self.handles))
        t.cancel()
        with self.assertRaises(asyncio.CancelledError): await t
        await self.wait_for(lambda:self.handles[0].poll() is not None)
        self.assertFalse(self.registry.list())
if __name__=='__main__':unittest.main(verbosity=2)
