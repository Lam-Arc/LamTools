from __future__ import annotations

import argparse

import pytest

from lamtools_core.cli_commands.direct import cmd_direct_list
from lamtools_core.direct.service import DirectCallService
from lamtools_core.direct.store import DirectCallRecord, DirectCallStore


@pytest.mark.asyncio
async def test_cli_history_does_not_write_even_old_format_unfinished_entries(tmp_path, capsys):
    store = DirectCallStore(tmp_path / "direct_calls")
    path = store.save(DirectCallRecord(id="previous", status="running"))
    before = path.read_bytes()

    assert await cmd_direct_list(argparse.Namespace(
        data_dir=tmp_path, work_root=None, limit=20, offset=0,
        output_type="", status="", json=True,
    )) == 0
    assert '"status": "running"' in capsys.readouterr().out
    assert path.read_bytes() == before
    assert set(item.name for item in path.parent.iterdir()) == {path.name}


def test_recovery_requires_a_released_writer_lease_and_does_not_touch_legacy_unknown(tmp_path):
    store = DirectCallStore(tmp_path / "direct_calls")
    active = store.claim("active", new=True)
    assert active is not None
    path = store.save(DirectCallRecord(id="active", status="running", prompts=["fixture"]))
    legacy_path = store.save(DirectCallRecord(id="legacy", status="running"))
    try:
        initial_bytes = path.read_bytes()
        legacy_bytes = legacy_path.read_bytes()
        view = DirectCallService(data_dir=tmp_path)
        assert path.read_bytes() == initial_bytes
        assert view.store.recover() == 0
        assert not view.cancel("active")
        assert not view.delete("active")
        assert path.read_bytes() == initial_bytes
    finally:
        active.release()
    assert view.store.recover() == 1
    assert view.store.get("active").status == "failed"
    assert view.store.recover() == 0
    assert legacy_path.read_bytes() == legacy_bytes


def test_os_lease_serializes_recovery_between_distinct_processes(tmp_path):
    import os
    import subprocess
    import sys

    parent = DirectCallStore(tmp_path / "direct_calls")
    code = """
from pathlib import Path
from lamtools_core.direct.store import DirectCallRecord, DirectCallStore
import sys
store = DirectCallStore(Path(sys.argv[1]))
lease = store.claim('child-active', new=True)
assert lease is not None
store.save(DirectCallRecord(id='child-active', status='running'))
print('ready', flush=True)
assert input() == 'finish'
lease.release()
"""
    with subprocess.Popen(
        [sys.executable, "-c", code, os.fspath(parent.root)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as child:
        # readline observes the record only after the child has acquired the OS lease.
        assert child.stdout.readline().strip() == "ready"
        assert parent.recover() == 0
        out, errors = child.communicate("finish\n", timeout=10)
        assert child.returncode == 0, out + errors
    assert parent.recover() == 1
    assert parent.get("child-active").status == "failed"
