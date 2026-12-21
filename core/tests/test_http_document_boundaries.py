from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.app.factory import add_spa_fallback
from lamtools_core.plugin_system import PluginHost
from lamtools_core.plugin_system.assets import headers_for_plugin_asset, resolve_plugin_asset


def test_unknown_api_is_not_a_successful_spa_document(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>workspace</title>", encoding="utf-8")
    app = FastAPI()

    @app.get("/api/core/example")
    def example():
        return {"status": "ready"}

    add_spa_fallback(app, tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/core/example").json() == {"status": "ready"}
        assert client.get("/api/core/not-registered").status_code == 404
        assert client.get("/api").headers["content-type"].startswith("application/json")
        assert client.get("/workspace/active").status_code == 200
        assert "<title>workspace</title>" in client.get("/workspace/active").text


def test_only_declared_native_window_keeps_its_existing_html_policy(tmp_path):
    plugin = tmp_path / "demo"
    plugin.mkdir()
    for name in ("tab.html", "window.html", "other.html", "style.css"):
        (plugin / name).write_text("fixture", encoding="utf-8")
    (plugin / "plugin.json").write_text(json.dumps({
        "name": "demo",
        "version": "1.0.0",
        "ui": {
            "pages": [{"id": "tab", "title": "Page", "entry": "./tab.html"}],
            "windows": [{"id": "window", "title": "Window", "entry": "./window.html"}],
        },
    }), encoding="utf-8")
    host = PluginHost(roots=[tmp_path], state_path=tmp_path / "state.json")
    origin = "http://127.0.0.1:8787"

    def policy(name, document=False):
        path = resolve_plugin_asset(host, "demo", name)
        assert path is not None
        return headers_for_plugin_asset(host, "demo", path, origin, document=document)

    for name in ("tab.html", "other.html"):
        assert policy(name)["Content-Security-Policy"].startswith("sandbox allow-scripts")
        assert policy(name)["Content-Security-Policy"] == policy(name, True)["Content-Security-Policy"]
    assert "Content-Security-Policy" not in policy("window.html")
    assert "Content-Security-Policy" in policy("window.html", True)
    assert "Content-Security-Policy" not in policy("style.css")
