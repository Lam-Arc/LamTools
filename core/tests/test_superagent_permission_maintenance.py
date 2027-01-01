"""Exercise the goal form's three independent permissions at the surviving CLI/RPC boundary."""

import argparse
from itertools import product
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.app.superagent_operations import register_superagent_operations
from lamtools_core.cli_commands import connection
from lamtools_core.cli_commands.parse_superagent import register_superagent
from lamtools_core.superagent import (
    InMemorySuperagentStore,
    PolicyConfig,
    PolicyGate,
    SuperagentService,
)


# user:“优化现有的，但是不加新功能”+(原面板移除后，从实际命令入口验证审批、推送及创建 PR 的每种组合。)
@pytest.mark.asyncio
@pytest.mark.parametrize("approval,push,pr", tuple(product((False, True), repeat=3)))
async def test_goal_permissions_are_independent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, approval: bool, push: bool, pr: bool
) -> None:
    parser = argparse.ArgumentParser()
    register_superagent(parser.add_subparsers())
    argv = ["superagent", "goal", "实现目标", "--repo", str(tmp_path)]
    if approval:
        argv.append("--require-approval")
    if push:
        argv.append("--allow-push")
    if pr:
        argv.append("--allow-pr")

    # Only replace the live transport and the scheduler. The catalog, service and
    # ticket storage exercise the same request and persisted mandate as the host.
    scheduler = AsyncMock(return_value="local-job")
    service = SuperagentService(
        store=InMemorySuperagentStore(), policy=PolicyGate(PolicyConfig()), scheduler=scheduler
    )
    catalog = OperationCatalog()
    register_superagent_operations(catalog, service=service)

    async def dispatch(name: str, params: dict[str, Any]) -> dict[str, Any]:
        assert name == "superagent.goal.submit"
        assert params["goal"] == "实现目标"
        assert params["require_approval"] is approval
        assert params["can_push"] is push
        assert params["can_create_pr"] is pr
        response = await catalog.execute(name, params)
        assert response.status == "ok"
        assert response.payload["result"]["status"] == ("ask_human" if approval else "accepted")
        return response.payload

    client = AsyncMock()
    client.request.side_effect = dispatch
    monkeypatch.setattr(connection, "CoreAppServerClient", lambda *args, **kwargs: client)
    args = parser.parse_args(argv)
    assert await args.func(args) == 0
    client.request.assert_awaited_once()
    (ticket,) = await service.list_tickets()
    assert ticket.instructions == "实现目标"
    assert ticket.mandate.repo_root == str(tmp_path)
    assert ticket.mandate.can_push is push
    assert ticket.mandate.can_create_pr is pr
    if approval:
        scheduler.assert_not_awaited()
        assert ticket.stage == "blocked"
        assert ticket.decision_reason == "awaiting-user-approval"
    else:
        scheduler.assert_awaited_once()
        assert ticket.stage == "running"
        assert ticket.job_id == "local-job"
