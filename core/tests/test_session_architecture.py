import asyncio
import pytest
from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.app.project_store import ActiveProjectSessionsError
from lamtools_core.app.session_architecture import session_role, protagonist_ids
from lamtools_core.session import SessionRecord

@pytest.mark.asyncio
async def test_unique_home_restart_and_existing_project_preserved(tmp_path):
    path = tmp_path / "core.db"
    db = await open_core_app_db(path)
    try:
        ordinary, old, _ = await db.project_store.create_with_initial_session(tmp_path / "existing", name="Sunday")
        homes = await asyncio.gather(*[db.project_store.ensure_protagonist(tmp_path / "home") for _ in range(5)])
        home, session = homes[0]
        assert all(p.id == home.id and s.id == session.id for p, s in homes)
        assert session_role(old.id) == "project"
        assert session_role(session.id) == "protagonist"
        assert len(await db.project_store.list()) == 2
        assert [s.id for s in await db.project_store.list_sessions(home.id)] == [session.id]
        store = CoreDbSessionStore(lambda: db)
        assert await store.delete(session.id) is False
        with pytest.raises(LookupError):
            await db.project_store.create_session(home.id)
        with pytest.raises(ActiveProjectSessionsError):
            await db.project_store.delete(home.id)
        assert (await store.get(old.id)).id == old.id
    finally:
        await db.close()
    db = await open_core_app_db(path)
    try:
        home2, session2 = await db.project_store.ensure_protagonist(tmp_path / "home")
        assert home2.id == home.id
        assert session2.id == session.id
        assert [s.id for s in await db.project_store.list_sessions(ordinary.id)] == [old.id]
    finally:
        await db.close()
def test_quick_tool_stream_only_and_no_tools():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from lamtools_core.app.quick_tools import quick_tool_router
    from lamtools_core.llm import LLMStreamEvent
    seen = []
    class Model:
        async def stream(self, request):
            seen.append(request)
            yield LLMStreamEvent(kind="content_delta", content="hello")
            yield LLMStreamEvent(kind="done")
    app = FastAPI()
    app.include_router(quick_tool_router(Model(), lambda: [
        {"model_record_id":"default", "model_id":"model", "output_type":"text", "capability":"multimodal","has_api_key":True}
    ], lambda: "default"))
    with TestClient(app) as c:
        r = c.post("/quick/ask", json={"text":"explain", "image_url":"data:image/png;base64,AA=="})
        assert r.status_code == 200 and '"done": true' in r.text and "hello" in r.text
        assert seen[0].metadata["_runtime_session_id"].startswith("sunday-quick:")
        assert not seen[0].tools
        assert seen[0].messages[-1].content[1]["image_url"]["url"] == "data:image/png;base64,AA=="
        assert c.post("/quick/ask", json={"text":"bad", "image_url":"file:///secret"}).status_code == 422
