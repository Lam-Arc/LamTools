from __future__ import annotations

from collections.abc import Mapping, Sequence

from .operation_catalog import OperationCatalog, OperationHandler


CORE_WORKBENCH_OPERATION_NAMES: tuple[str, ...] = (
    "thread.read",
    "session.sunday.reset",
    "session.sunday.archives",
    "session.sunday.archive.read",
    "session.sunday.archive.summary",
    "session.sunday.archive.delete",
    "session.sunday.archive.restore",
    "thread.delegations",
    "thread.writeReceipts",  # user:“全修”+(开放断线重连回执核对)。
    "thread.resume",
    "thread.history",
    "thread.outline",
    "thread.pageAround",
    "sync.start",
    "thread.start",
    "turn.start",
    "turn.replace",  # user:“全做”+(开放安全的历史消息替换操作)。
    "turn.resume",
    "turn.steer",
    "turn.pause",
    "turn.cancel",
    "turn.terminate",
    "turn.force_reset",
    "approval.respond",
    "interaction.list",
    "interaction.respond",
    "session.permissions.set",
    "session.composer.set",
    "queue.create",
    "queue.update",
    "queue.delete",
    "queue.guide",
    "queue.reorder",
    "artifact.read",
    "artifact.open",
    "artifact.list",
    "artifact.delete",
    "artifact.favorite",
    "artifact.folder",
    "artifact.tags",
    "artifact.text",
    "artifact.rating",
    "artifact.usage",
    "artifact.use",
    "artifact.stats",
    "artifact.upload",
    # user:“先记到方案，再完成这个PRD”+(Library 的本机文件、资产与集合也走同一个
    # live RPC；不登记就会被实时通道当成未知方法)。
    "libraryfs.status",
    "libraryfs.start_engine",
    "libraryfs.setup",
    "libraryfs.roots",
    "libraryfs.search",
    "libraryfs.search.cancel",
    "libraryfs.browse",
    "libraryfs.stat",
    "libraryfs.preview",
    "libraryfs.thumbs",
    "libraryfs.asset.get",
    "libraryfs.asset.update",
    "libraryfs.asset.list",
    "libraryfs.asset.forget",
    "libraryfs.asset.relink",
    "libraryfs.collection.list",
    "libraryfs.collection.create",
    "libraryfs.collection.update",
    "libraryfs.collection.delete",
    "libraryfs.collection.items",
    "libraryfs.collection.add",
    "libraryfs.collection.remove",
    "libraryfs.file.operate",
    "libraryfs.open",
    "libraryfs.reveal",
    # user:“吃掉Obsidian 和 everything 以及文件资源管理器它们的能力”+(原目录笔记通过同一实时入口访问)。
    "libraryfs.notes.list",
    "libraryfs.notes.read",
    "libraryfs.notes.save",
    "libraryfs.asset.link",
    "libraryfs.duplicates",
    # user:“实现，先读现在的模型配置与管理的代码，尽可能复用，如果代码与需求不匹配，咋考虑新增功能”
    # +(调用台走同一个 live RPC；不登记就会在实时通道里被当成未知方法。)
    "direct.catalog",
    "direct.run",
    "direct.get",
    "direct.list",
    "direct.cancel",
    "direct.delete",
    "direct.save",
    "direct.retry",
    "direct.import_imagegen",
    "command.catalog",
    "command.execute",
    "attachment.list",
    "attachment.get",
    "attachment.preview",
    "attachment.open",
    "settings.get",
    "settings.update",
    "config.providers.list",
    "config.providers.status",
    "config.providers.probe",
    "config.provider.create",
    "config.provider.update",
    "config.provider.delete",
    "config.models.list",
    # user:“改，然后再搞一套兜底逻辑，兜到当前/最新聊天模型，能做到吗？”+(设置页可通过桌面实时连接保存后台模型。)
    "config.models.background",
    "config.models.usage",
    "config.model.create",
    "config.model.create_with_provider",
    "config.model.update",
    "config.model.delete",
    "config.model_groups.list",
    "config.model_group.create",
    "config.model_group.update",
    "config.model_group.delete",
    "config.model_group.members.set",
    "config.model_groups.reorder",
    "config.import_env",
    "config.resolved.get",
    "config.adapter_profiles.list",
    "config.runtime_capabilities.get",
    "config.subagent.guide.get",
    "config.subagent.guide.set",
    "config.subagent.settings.get",
    "config.subagent.settings.set",
    "config.agents_md.get",
    "config.agents_md.set",
    "plugin.list",
    "plugin.enable",
    "plugin.disable",
    "profile.list",
    "profile.resolve",
    "hook.list",
    "hook.trust",
    "hook.trust_all",
    "hook.untrust",
    "hook.delete",
    "hook.config.get",
    "hook.config.update",
    "websearch.config.get",
    "websearch.config.update",
    "skill.list",
    "skill.usage",
    "skill.enable",
    "skill.disable",
    "skill.group.create",
    "skill.group.rename",
    "skill.group.delete",
    "skill.group.assign",
    "project.list",
    "project.create",
    "project.get",
    "project.update",
    "project.delete",
    "project.sessions.create",
    "project.sessions.list",
    "project.agents_md.get",
    "project.agents_md.update",
    "session.rollback",
    "process.list",
    "process.kill",
    "process.forget",
    "process.log",
)


CORE_DURABLE_OPERATION_NAMES: tuple[str, ...] = (
    "goal.create",
    "goal.get",
    "goal.list",
    "goal.update",
    "arrange.create",
    "arrange.get",
    "arrange.list",
    "arrange.update",
    "arrange.pause",
    "arrange.resume",
    "arrange.cancel",
    "arrange.signal",
    "arrange.occurrence.get",
    "arrange.occurrence.list",
    "arrange.health",
    "observer.status",
    "observer.rearm",
)

def register_operation_handlers(
    catalog: OperationCatalog,
    names: Sequence[str],
    handlers: Mapping[str, OperationHandler],
) -> None:
    missing = [name for name in names if name not in handlers]
    if missing:
        raise KeyError(f"Missing operation handlers: {', '.join(missing)}")
    for name in names:
        catalog.register(name, handlers[name])


def build_member_operation_catalog(
    *,
    core_handlers: Mapping[str, OperationHandler],
    overlay_names: Sequence[str] = (),
    overlay_handlers: Mapping[str, OperationHandler] | None = None,
) -> OperationCatalog:
    core_names = set(CORE_WORKBENCH_OPERATION_NAMES)
    shadowed = [name for name in overlay_names if name in core_names]
    if shadowed:
        raise ValueError(f"Member overlay shadows core operations: {', '.join(shadowed)}")
    catalog = OperationCatalog()
    register_operation_handlers(catalog, CORE_WORKBENCH_OPERATION_NAMES, core_handlers)
    if overlay_names:
        register_operation_handlers(catalog, overlay_names, overlay_handlers or {})
    return catalog


__all__ = [
    "CORE_DURABLE_OPERATION_NAMES",
    "CORE_WORKBENCH_OPERATION_NAMES",
    "build_member_operation_catalog",
    "register_operation_handlers",
]
