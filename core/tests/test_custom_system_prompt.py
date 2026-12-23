from __future__ import annotations

import pytest
from lamtools_core.config.operations import build_config_operation_catalog


GET = "config.custom_system_prompt.get"
SET = "config.custom_system_prompt.set"
CUSTOM = "  \u4f60\u662f\u6d4b\u8bd5\u52a9\u624b\uff0c\u4e2d\u82f1\u6df7\u5408\u3002\u2728\n\nKeep these spaces.  \n"


@pytest.mark.asyncio
async def test_config_round_trip_keeps_prompt_exact_and_type_errors_leave_saved_value(isolated_config_root):
    catalog = build_config_operation_catalog()
    assert (await catalog.execute(GET, {})).payload == {"enabled": False, "text": ""}
    for enabled in (True, False):
        payload = {"enabled": enabled, "text": CUSTOM}
        assert (await catalog.execute(SET, payload)).payload == payload
        assert (await build_config_operation_catalog().execute(GET, {})).payload == payload
    rejected = await catalog.execute(SET, {"enabled": 1, "text": "must not replace anything"})
    assert rejected.status == "error"
    assert (await catalog.execute(GET, {})).payload == {"enabled": False, "text": CUSTOM}
