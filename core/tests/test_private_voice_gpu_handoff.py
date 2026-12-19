"""Regression for loss of a Tide idle/unload reply before private S2."""
import asyncio
from types import SimpleNamespace, SimpleNamespace as Box
from unittest.mock import AsyncMock

from lamtools_core.local_models import runtime as rt
from lamtools_core.local_models.private_s2 import PRIVATE_S2_MIN_FREE_MIB

def held(unload):
    return Box(active={"tide":True}, endpoint=object(), loading=None, worker=None,
               unload_tide_weights=unload)

def test_already_free_no_redundant_unload(monkeypatch):
    monkeypatch.setattr(rt.tide_compact,"gpu_snapshot",lambda: SimpleNamespace(free=PRIVATE_S2_MIN_FREE_MIB))
    row=held(AsyncMock(return_value=False))
    assert asyncio.run(rt.DesktopModels._prepare_private_voice(row))
    row.unload_tide_weights.assert_not_called()

def test_broken_ack_does_not_hide_real_gpu_release(monkeypatch):
    meter=iter([600,10482])
    monkeypatch.setattr(rt.tide_compact,"gpu_snapshot",lambda: SimpleNamespace(free=next(meter)))
    row=held(AsyncMock(return_value=False))
    assert asyncio.run(rt.DesktopModels._prepare_private_voice(row))
    row.unload_tide_weights.assert_awaited_once_with(row.endpoint)

def test_same_owned_endpoint_must_remain_current(monkeypatch):
    monkeypatch.setattr(rt.tide_compact,"gpu_snapshot",lambda: SimpleNamespace(free=600))
    row=held(None)
    async def replace(ignored):
        row.endpoint=object()
        return True
    row.unload_tide_weights=replace
    assert not asyncio.run(rt.DesktopModels._prepare_private_voice(row))

def test_no_tide_does_not_touch_gpu(monkeypatch):
    def wrong():
        raise AssertionError("Do not probe if no Tide is deployed")
    monkeypatch.setattr(rt.tide_compact,"gpu_snapshot",wrong)
    row=held(AsyncMock())
    row.active=None
    assert asyncio.run(rt.DesktopModels._prepare_private_voice(row))
    row.unload_tide_weights.assert_not_called()
