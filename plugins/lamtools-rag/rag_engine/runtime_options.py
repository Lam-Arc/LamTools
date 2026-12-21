"""Resolve one plugin-owned index and embedding configuration for all entry points."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .embedder import Embedder, _shared_instance


@dataclass(frozen=True)
class RagRuntime:
    work_root: Path
    db_path: Path
    auto_roots: tuple[str, ...]
    embedder: Embedder
    embedding_source: str


def load_runtime(work_root: Path | str, data_dir: Path | str | None = None) -> RagRuntime:
    from lamtools_core.plugin_system.config_store import read_config_snapshot
    from lamtools_core.plugin_system.manifest import load_manifest

    root = Path(work_root).resolve()
    manifest = load_manifest(Path(__file__).resolve().parent.parent / "plugin.json")
    effective_data_dir = data_dir or os.environ.get("LAMTOOLS_CORE_DATA_DIR") or None
    snapshot = read_config_snapshot(manifest, data_dir=effective_data_dir)
    if not snapshot.validation.valid:
        raise ValueError("RAG 插件配置无效，请检查索引目录和向量设置")
    values = snapshot.values
    configured_dir = str(values.get("indexDir") or "").strip()
    index_dir = (root / (configured_dir or ".lamtools/rag-index")).resolve()
    db_path = (index_dir / "rag.db").resolve()
    if not index_dir.is_relative_to(root) or not db_path.is_relative_to(index_dir):
        raise ValueError("RAG 索引只能保存到当前工作区")

    property_specs = snapshot.schema.get("properties") or {}
    default_roots = (property_specs.get("autoRoots") or {}).get("default", [".lam/docs"])
    default_source = (property_specs.get("embeddingSource") or {}).get("default", "local")
    auto_roots = tuple(values.get("autoRoots", default_roots))
    embedding_source = str(values.get("embeddingSource", default_source))
    return RagRuntime(root, db_path, auto_roots, _shared_instance(embedding_source), embedding_source)
