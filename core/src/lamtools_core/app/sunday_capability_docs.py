"""Shell-facing contracts for established product operations."""
from __future__ import annotations

# Required and optional JSON fields; question mark means optional.
_FIELDS = """
easynet.status|
easynet.settings.update|revision:int, settings:object
easynet.connections|filter?:string
easynet.interfaces|
easynet.lan|
easynet.diagnose|target:string, port?:int, kind?:string
easynet.dns.query|domain:string, type?:string, provider?:string
easynet.rules.save|revision:int, rules:array
easynet.rules.test|domain:string
easynet.proxy.start|
easynet.proxy.stop|
easynet.proxy.inspect|
easynet.proxy.select|group:string, name:string
easynet.proxy.delay|name:string, url?:string
easynet.proxy.optimize|group:string, limit?:int, select?:bool, url?:string
easynet.proxy.mode|mode:string
easynet.proxy.subscriptions|action:string, id?:string
easynet.accelerator.start|
easynet.accelerator.stop|
easynet.transfer.add|url:string, directory?:absolute_path, filename?:string, connections?:1..16, route?:auto/direct/proxy, proxy?:bool, bytes_per_second?:int, headers?:object, sha256?:string, source?:string
easynet.transfer.list|
easynet.transfer.action|gid:string, action:string, bytes_per_second?:int
easynet.transfer.verify|gid:string
easynet.transfer.recover|
easynet.system.inspect|kind:string
easynet.system.apply|kind:string, interface_index?:int, servers?:array, program?:path, name?:string, bits_per_second?:int
easynet.system.restore|id:string
easynet.automation.save|revision:int, automations:array
easynet.automation.run|index:int, dry_run?:bool
easynet.export|
libraryfs.status|refresh?:bool
libraryfs.start_engine|
libraryfs.setup|
libraryfs.roots|
libraryfs.browse|path:absolute_path, limit?:int, offset?:int, sort?:string, show_hidden?:bool
libraryfs.stat|path:absolute_path
libraryfs.search|query?:string, kinds?:string[], extensions?:string[], scope?:path, size_min?:int, size_max?:int, modified_within_days?:int, created_within_days?:int, sort?:string, descending?:bool, offset?:int, limit?:int, match_path?:bool, regex?:bool, case_sensitive?:bool, search_id?:string, only_assets?:bool, tags?:string[], rating_min?:int, favorite_only?:bool, resumable?:bool, cursor?:string
libraryfs.search.cancel|search_id:string
libraryfs.duplicates|path:absolute_path, method?:string
libraryfs.preview|path:absolute_path, view?:string
libraryfs.office.preview|path:absolute_path
libraryfs.thumbs|paths:absolute_path[], size?:int
libraryfs.asset.get|path:absolute_path
libraryfs.asset.link|path:absolute_path
libraryfs.asset.update|path:absolute_path, favorite?:bool, rating?:int, tags?:string[], add_tags?:string[], remove_tags?:string[], display_name?:string, note?:string
libraryfs.asset.list|query?:string, kinds?:string[], tags?:string[], rating_min?:int, favorite_only?:bool, sort?:string, descending?:bool, offset?:int, limit?:int, refresh?:bool, ordered_asset_page?:bool
libraryfs.asset.forget|asset_ids:string[]
libraryfs.asset.relink|asset_id:string, path:absolute_path
libraryfs.collection.list|
libraryfs.collection.create|name:string, kind?:string, query?:object
libraryfs.collection.update|collection_id:string, name?:string, query?:object
libraryfs.collection.delete|collection_id:string
libraryfs.collection.items|collection_id:string, limit?:int, offset?:int, resumable?:bool, cursor?:string, search_id?:string
libraryfs.collection.add|collection_id:string, paths:absolute_path[]
libraryfs.collection.remove|collection_id:string, asset_ids:string[]
libraryfs.file.operate|op:string, paths:absolute_path[], target_dir?:absolute_path, new_name?:string, conflict?:string, confirm?:bool
libraryfs.open|path:absolute_path, editor?:string
libraryfs.reveal|path:absolute_path
libraryfs.notes.list|root?:path, query?:string
libraryfs.notes.read|root:path, path:string
libraryfs.notes.save|root:path, path:string, content:string, revision:string
library.transfer.status|
library.transfer.pairing_ticket|renew?:bool
library.transfer.send|path:absolute_path, ticket?:string, expectedPeer?:string, name?:string
library.transfer.retry|id:string
library.transfer.cancel|id:string
models.status|
models.library_status|
models.library_import|paths:absolute_path[]
models.library_discover|path?:absolute_path
models.library_download|source:object, files:array, primary:string
models.library_transfer|ref:string, gid:string, operation:string
models.library_remove|ref:string, deleteFiles?:bool
models.library_move|ref:string, directory:absolute_path
models.library_connect|port:int, models:array
models.discover|port?:int
models.catalog_search|provider:string, query?:string, cursor?:string
models.catalog_detail|provider:string, repo:string, revision?:string
models.catalog_link|link:string
models.catalog_revisions|provider:string, repo:string
models.hub_status|model:string, mirror:bool
models.hub_refresh|backend:string
models.pause_transfer|ref:string
models.resume_transfer|ref:string
models.stop|
models.verify|
models.retry|
models.switch_saved|ref:string
models.library_configure|ref:string, backend:string, context:int
models.library_save_configuration|ticket:string, context:int
models.tide_vision_config|ticket:string, visionEnabled:bool
models.gguf_projector|ticket:string, path:absolute_path
models.tide_deploy|visionEnabled?:bool
models.tide_import|path:absolute_path
models.storage|path:absolute_path
models.deploy|backend:string, model?:string, ref?:string, ticket?:string, path?:absolute_path, context?:int, requestedContext?:int, configured?:bool, mirror?:bool
models.prepare|ref:string
models.start_saved|ref:string
models.import|backend:string, model?:string, ref?:string, path?:absolute_path, requestedContext?:int, configured?:bool
models.plan|model:string
direct.catalog|project_id?:string
direct.run|model_ref:string, prompts:string[], params?:object, project_id?:string
direct.list|limit?:int, offset?:int, output_type?:string, status?:string
direct.get|id:string
direct.cancel|id:string
direct.retry|id:string, index?:int, project_id?:string
direct.delete|id:string
direct.save|id:string, project_id:string
stt.status|
stt.install|pack:string
stt.install_turns|
stt.cancel_install|
stt.begin|id:string, pack:string, turns?:bool, boundarySource?:string
stt.feed|id:string, seq:int, rate:int, pcm:base64_string, chunks?:int[]
stt.finish|id:string, seq:int
stt.abort|id:string
tts.preferences_get|
tts.preferences_set|preferences:{voice?:string|null,style?:auto|natural|soft|bright|serious|curious,rate?:0.75|0.9|1|1.1|1.25|1.5}, if_empty?:bool
tts.status|
tts.install|pack?:string
tts.cancel_install|
tts.generate_wav|text:string, voice:string, path:absolute_wav_path, style?:string, rate?:0.7..1.5, paragraph_pause_ms?:0..3000
tts.export_status|id:string
tts.export_cancel|id:string
tts.export_list|
tts.start|id:string, voice:string, style:string, rate:number, text:string, offset:int
tts.export_start|id:string, voice:string, style:string, rate:number, text:string, offset:int, paragraph_pause_ms?:int
tts.next|id:string, seq:int
tts.stop|id:string
tts.stream_start|id:string, voice:string, style:string, rate:number
tts.stream_append|id:string, seq:int, text:string
tts.stream_finish|id:string, seq:int
tts.workshop_import_voice|paths:absolute_path[]
tts.workshop_download_status|
tts.workshop_voices|
tts.workshop_status|
tts.workshop_transcribe|path:absolute_audio_path
tts.workshop_transcript|transcriptJob:string
tts.workshop_prepare|
tts.workshop_download_prepare|
tts.workshop_import_assets|paths:absolute_path[], copyTemporary:bool
tts.workshop_start|name:string, examples:[{path:absolute_audio_path,text:string}]
tts.workshop_cancel|
tts.workshop_cancel_prepare|
tts.workshop_apply|voice:string
artifact.list|project_id?:string, all_projects?:bool, include_deleted?:bool, cursor?:string
artifact.read|project_id:string, artifact_id:string
artifact.show|project_id:string, artifact_id:string
artifact.text|project_id:string, artifact_id:string
artifact.remove|project_id:string, artifact_ids:string[]
artifact.delete|project_id:string, artifact_ids:string[]
artifact.restore|project_id:string, artifact_ids:string[]
artifact.open|project_id:string, artifact_id?:string, path?:string
artifact.favorite|project_id:string, artifact_id:string, favorite:bool
artifact.folder|project_id:string, artifact_id:string, folder:string
artifact.tags|project_id:string, artifact_id:string, tags:string[]
artifact.rating|project_id:string, artifact_id:string, rating:0..5
artifact.usage|project_id:string, artifact_id:string, usage:object
artifact.use|project_id:string, artifact_id:string, used_in:string
artifact.stats|project_id?:string, all_projects?:bool
artifact.upload|project_id:string, name:string, content:base64_string, mime_type?:string, folder?:string
config.preferences.get|namespace:string
config.preferences.update|namespace:string, value:object
config.providers.list|limit?:int
config.providers.status|
config.providers.probe|provider_ids?:string[], force?:bool
config.provider.create|name:string, api_type:string, base_url:string, api_key?:string, id?:string, preset_id?:string, model_id?:string, models?:object[], extra?:object, adapter_profile_id?:string, request_body?:object, reasoning?:object, adapter_profile_override?:object
config.provider.update|provider_id:string, name?:string, api_type?:string, base_url?:string, api_key?:string, extra?:object, request_body?:object, adapter_profile_override?:object, reasoning?:object, adapter_profile_id?:string, is_default?:bool
config.provider.delete|provider_id:string, scope?:string
config.models.list|
config.models.usage|range?:string
config.models.background|model_id?:string
config.model.create|provider_id:string, model_id:string, display_name?:string, scope?:string, context_window?:int, max_output_tokens?:int, temperature?:number, thinking?:object, reasoning_effort?:string, capability?:string, output_type?:string, enabled?:bool, is_default?:bool, pricing?:object, notes?:string, extra?:object
config.model.update|model_record_id:string, enabled?:bool, is_default?:bool, model_id?:string, provider_id?:string, display_name?:string, context_window?:int, max_output_tokens?:int, temperature?:number, thinking?:object, reasoning_effort?:string, capability?:string, output_type?:string, scope?:string, extra?:object, notes?:string, pricing?:object
config.model.create_with_provider|mode:string, provider?:object, provider_id?:string, model:object, group_id?:string, expected_revision?:int
config.model.delete|model_record_id:string, scope?:string
config.models.upsert|model_id:string, provider_id?:string, model_record_id?:string, enabled?:bool, is_default?:bool, scope?:string, work_root?:path
config.models.delete|model_record_id:string, scope?:string, work_root?:path
config.models.set_default|model_record_id:string, scope?:string, work_root?:path
config.model_groups.list|
config.model_group.create|name:string, model_ids?:string[], expected_revision?:int
config.model_group.update|group_id:string, name:string, expected_revision?:int
config.model_group.delete|group_id:string, expected_revision?:int
config.model_group.members.set|group_id:string, model_ids:string[], expected_revision?:int
config.model_groups.reorder|group_ids:string[], expected_revision?:int
config.resolved.get|model_id?:string, task_type?:string
project.roots.get|project_id:string
project.roots.set|project_id:string, roots:array
project.list|
project.create|name:string, work_root:absolute_path, icon_key?:string, color_key?:string
project.get|project_id:string
project.resolve|work_root:absolute_path
project.update|project_id:string, name?:string, icon_key?:string, color_key?:string, expected_revision?:int
project.delete|project_id:string, expected_revision?:int
project.sessions.create|project_id:string, title?:string
project.sessions.get|project_id:string, session_id:string
project.sessions.list|project_id:string
project.sessions.pin|project_id:string, session_id:string
project.sessions.unpin|project_id:string, session_id:string
project.sessions.pinned|project_id:string
project.sessions.insert_before|project_id:string, session_id:string, before_session_id:string
project.agents_md.get|project_id:string
project.agents_md.update|project_id:string, content:string
goal.create|thread_id:string, objective:string, completion_criteria?:array, metadata?:object, goal_id?:string
goal.get|goal_id:string
goal.list|thread_id?:string, status?:string
goal.update|goal_id:string, objective?:string, completion_criteria?:array, status?:string, status_reason?:string, metadata?:object
arrange.create|operation:string, thread_id?:string, work_root:absolute_path, session_strategy?:string, kind:string, payload:object, trigger:object, title?:string, model_id?:string, max_runs?:int, job_id?:string, observer?:object
arrange.get|job_id:string
arrange.list|thread_id?:string, work_root?:absolute_path, status?:string
arrange.update|job_id:string, title?:string, instruction?:string, trigger?:object, session_strategy?:string, model_id?:string
arrange.pause|job_id:string
arrange.resume|job_id:string
arrange.cancel|job_id:string
arrange.signal|event_type:string, event_id?:string, occurred_at?:string
arrange.occurrence.get|occurrence_id:string
arrange.occurrence.list|job_id?:string, include_result?:bool
arrange.health|
observer.status|job_id:string
observer.rearm|job_id:string
attachment.list|session_id:string
attachment.get|attachment_id:string
attachment.preview|attachment_id:string
attachment.open|attachment_id:string
direct.import_imagegen|
models.hub_deploy|model:string, ticket:string, mirror?:bool, context?:int
easynet.proxy.config|url?:string, content?:string
easynet.proxy.subscription_job|action:status/retry/cancel, id?:string
websearch.config.get|
websearch.config.update|content:string
profile.list|
profile.resolve|name:string
skill.list|
skill.usage|
skill.create|name:string, description:string, content:string
skill.delete|name:string
skill.enable|name:string
skill.disable|name:string
skill.group.create|name:string
skill.group.delete|name:string
skill.group.rename|from:string, to:string
skill.group.assign|name:string, group:string
workflow.list|work_root?:path
workflow.list_grouped|work_roots:path[]
workflow.get|name?:string, workflow_id?:string, work_root?:path
workflow.document.get|name?:string, workflow_id?:string, work_root?:path
workflow.document.save|document:object, work_root?:path, expected_revision?:int
workflow.create|workflow definition fields at top level
workflow.update|name:string, workflow definition fields, work_root?:path, expected_revision?:int
workflow.save|workflow:object, work_root?:path, expected_revision?:int
workflow.rename|name:string, new_name:string, work_root?:path
workflow.delete|name:string, work_root?:path
workflow.expose|name:string, work_root?:path
workflow.unexpose|name:string, work_root?:path
workflow.activation.list|name:string, work_root?:path
workflow.activate|name:string, work_root?:path, trigger_id?:string, replace?:bool
workflow.deactivate|name:string, work_root?:path, trigger_id?:string
workflow.cancel|thread_id:string, run_id?:string
workflow.object_info|node_type?:string
workflow.queue.get|queue_id?:string, run_id?:string
workflow.queue.cancel|queue_id?:string, run_id?:string
workflow.tools.list|
workflow.import.comfyui|workflow:object, name:string, work_root?:path, expected_revision?:int
workflow.export.comfyui|name:string, version?:string, work_root?:path
workflow.human_task.list|work_root?:path, all?:bool, status?:string, workflow_id?:string, workflow_name?:string, thread_id?:string, limit?:int, include_audit?:bool
workflow.human_task.get|task_id:string, work_root?:path, all?:bool
workflow.human_task.complete|task_id:string, decision?:string, payload?:object, work_root?:path, all?:bool
study.build|revision:int, operations:object[], request_id?:string
study.context|session_id?:string, study_scope?:string, node_id?:string, course_id?:string
study.current|node_id?:string, teaching_position?:object
study.get|node_id?:string, course_id?:string, limit?:1..50, offset?:int, cursor?:string, include_details?:bool, expected_structure_revision?:int
study.layout|scope?:string, value?:object
study.outbox|mark_delivered?:array, limit?:int
study.pin|action?:list/add/remove, entity_type?:string, entity_id?:string
study.search|query:string, limit?:1..50
study.session|scope?:map/notes/node, node_id?:string, replace_primary?:bool
study.sign|updates:object[], exam_id:string, grading_version:int
study.exam|action:create/list/get/reference/save_answers/submit/help/grade/review, exam_id?:string, questions?:object[], title?:string, question_id?:string, answers?:object, uncertain?:object, image_ids?:string[], level?:string, disclosure?:string, results?:object[], suggestions?:array, request_id?:string, expected_grading_version?:int, offset?:int, limit?:int
study.marks|action?:string, document_id?:string, id?:string, offset?:int
study.text|id:string, action:explain/translate/ask, question?:string, model_id?:string
study.notes|action?:string, raw_id?:string, origin_id?:string, resource_id?:string, note_id?:string, title?:string, content?:string, body_md?:string, raw_ids?:string[], resource_ids?:string[], parent_id?:string, path?:string, revision?:int, expected_revision?:int, query?:string, offset?:int, limit?:int
workflow.compile|document?:object, name?:string, workflow_id?:string, work_root?:path
workflow.semantic|name?:string, workflow_id?:string, work_root?:path, node_ids?:string[], limit?:int, offset?:int
workflow.node_types|name?:string, node_type?:string
workflow.signal|thread_id:string, run_id:string, resume_token:string, event_type:string, payload?:object
workflow.run|name:string, workflow_id?:string, workflow_revision?:int, work_root?:path, inputs?:object, thread_id?:string, run_id?:string, max_steps?:int, start_node?:string, single_node?:string, prior_values?:object, prior_node_states?:object
workflow.queue.enqueue|name?:string, workflow_id?:string, work_root?:path, inputs?:object, thread_id?:string, run_id?:string, max_steps?:int, start_node?:string, single_node?:string, metadata?:object
workflow.queue.list|work_root?:path, status?:string, limit?:int, workflow_id?:string, name?:string, include_history?:bool
workflow.queue.history|work_root?:path, status?:string, limit?:int, workflow_id?:string, name?:string, include_active?:bool
workflow.queue.clear|confirm:true, all:bool, work_root?:path
library.wiki.list|
library.wiki.read|slug:string
plugin.list|
plugin.install|source?:local/zip/url, path?:absolute_path, url?:string, fallback_url?:string, sha256?:string, expected_name?:string, expected_version?:string, no_downgrade?:bool
plugin.update|source?:local/zip/url, path?:absolute_path, url?:string, fallback_url?:string, sha256?:string, expected_name?:string, expected_version?:string, no_downgrade?:bool
plugin.uninstall|name:string, keep_data?:bool
plugin.enable|name:string
plugin.disable|name:string
plugin.reload|name:string
plugin.deps-status|name:string
plugin.config.get|name:string
plugin.config.update|name:string, config:object, expected_revision?:int
"""
CONTRACTS = {name: "{" + fields + "}" for name, fields in (row.split("|", 1) for row in _FIELDS.strip().splitlines())}

CONTRACTS.update({
    "conversation.protagonist": "{}",
    "conversation.status": "{thread_id:string}",
    "conversation.submit": "{thread_id:string, text:string, client_message_id:string, source_thread_id?:string}",
    "conversation.delegations": "{thread_id:string, before?:integer, limit?:integer}",
    "conversation.guide": "{thread_id:string, turn_id:string, text:string, client_message_id:string}",
    "conversation.pause": "{thread_id:string, turn_id:string}",
    "conversation.resume": "{thread_id:string, turn_id:string, text?:string, client_message_id:string}",
    "conversation.stop": "{thread_id:string, turn_id:string}",
    "conversation.mail": "{thread_id:string, sender_thread_id:string, text:string, client_message_id:string, delegation_id?:string}",
    "conversation.confirm_outcome": "{thread_id:string, delegation_id:string, kind:stage_completed|completed, summary:string, stage?:string, client_message_id:string}",
})

GROUP_GUIDES = {
    "conversation": "Use project operations to create project sessions. conversation.protagonist finds the fixed Sunday identity. Submit tasks through the existing live runtime; an accepted receipt is not completion. Sunday itself supplies its fixed ID as source_thread_id when delegating to a project; ordinary submissions omit it. conversation.delegations lists durable requests and their exact target turn/queue statuses, using the Sunday thread_id; next_before paginates; the first page additionally returns active_tasks including unfinished requests from older pages. Unconfirmed means no durable acceptance found, not failure or completion. Read conversation.status before steering, pausing, resuming or stopping; pass the exact active_turn_id or paused_turn_id from status. Reuse the same client_message_id on retry. For conversation.mail, use a new client_message_id for each distinct report; only an identical retry may reuse it (409 on conflict). Ordinary mail is durable and consumed on the next recipient turn. A project reporting its delegated task with delegation_id wakes Sunday via the existing mailbox. Only Sunday confirms verified outcomes with conversation.confirm_outcome; stage_completed records a milestone without closing the task; completed confirms the whole user goal. Supply stage only for milestones; reuse client_message_id on retry. Execution status is distinct from outcome_status. Do not submit tasks to the currently executing conversation from itself.",
    "configuration": "For ordinary user preferences, config.preferences.get/update reuse the UI settings owner. Supported namespaces and fields: core.language(locale:zh-CN/zh-TW/ja/en); core.sendBehavior(mode:guide/queue); core.assistantDisplay(name,bubblesEnabled,splitEnabled,avatarSize,avatarRoundness,bubbleShape,bubbleGlass,bubbleUserColor,bubbleAssistantColor); core.keepAwake(enabled,display_while_working); core.memoryResume(enabled,threshold_gb); core.realtime(subtitle_backdrop). Read before updating; send only requested fields. Permission controls, credentials and arbitrary namespaces are not exposed by these operations. A saved value is not proof that every currently open UI has refreshed.",
    "plugins": "Use the existing Plugin Manager and its source, version, dependency, and configuration contracts. Inspect status before changes and never install arbitrary third-party code without the user's authorization.",
    "network": "Use the single live Easy Net controller. Read status before settings changes and use its revision. Transfer.add accepts route auto/direct/proxy (default auto; explicit route overrides legacy proxy boolean). Returns gid, not completion; poll transfer.list for that gid and verify the destination file when required. Do not silently restart failed or paused transfers. Never create a parallel downloader or proxy. System apply/restore uses native transactions.",
    "library": "Browse roots, search, operate files, update favorites and collections independently. Preserve paths and revisions. Native library.transfer operations use the live paired device transport. library.transfer.pairing_ticket starts the existing transport if needed; renew omitted/false returns the current code, renew=true replaces it using the real host. Returns ticket, expiresAt (Unix seconds), persistentPairing, pairingCodeRevision and port (the owning Core port; continue using the manifest API endpoint). Send the returned ticket only to the intended device; do not log it. Poll library.transfer.status for pending requests (the existing device page handles confirmation/rejection), and poll actual transferId for file transfers. Asset.forget does not delete the original file.",
    "models": "Use /v1/models for enabled canonical model IDs and /v1/chat/completions for text and multimodal input. Use direct.run for non-text output tasks. For local deployments inspect models.library_status, import/connect/configure and start the exact ref; poll models.status and verify. Starting a managed runtime is separate from adding/enabling it in the model catalog, as in the desktop UI. If not yet registered, submit config.provider.create with the live engine, ref, model, context, capability, and port; use an openai-compatible provider with extra.local_runtime and extra.local_ref and models array. Keep the upstream API key empty for managed local endpoints; Sunday retains the runtime credential itself. Use config.models.list and /v1/models to verify that enabled canonical model. Do not substitute model or provider.",
    "stt": "Check status.ready for installed recognition packs; install only if requested and missing. Begin a session; feed mono signed little-endian 16-bit PCM at 8000..96000 Hz, at most 65536 bytes per chunk, with stable id and seq starting at 0, incrementing per accepted chunk. Finish with the next seq, check issue even on HTTP 200, read transcript; abort only that session.",
    "tts": "Discover voice IDs with workshop_voices and status. Status.ready describes Star studio, not all trained voices; inspect trainedVoices/sharedPlayback and retry briefly if checking. Legacy luna/iris/kai/river IDs are retired; never silently substitute another voice. Import/train on existing Voice Workshop (10..200 distinct training clips). WAV export is a background job: poll export_status until terminal; verify complete, completedClauses equals totalClauses, and the requested WAV exists. Export does not change the default voice. Default paragraph pause is 1000 ms. For PCM pulling, busy means poll the same seq.",
}
POWERSHELL = r"""$manifest = Get-Content -LiteralPath $env:SUNDAY_API_MANIFEST -Raw | ConvertFrom-Json
$key = (Get-Content -LiteralPath $manifest.key_file -Raw).Trim()
$header = @{ Authorization = "Bearer " + $key }
if ($manifest.requires_core_bearer) {
    if (-not $env:LAMTOOLS_CORE_API_TOKEN) { throw "Core LAN authentication requires a separately authorized Core token." }
    $header = @{ Authorization = "Bearer " + $env:LAMTOOLS_CORE_API_TOKEN; "X-Sunday-API-Key" = $key }
}
$base = $manifest.capability_base_url
function Invoke-Sunday([string]$Operation, [hashtable]$Body = @{}) {
    Invoke-RestMethod -Uri "$base/operations/$Operation" -Headers $header -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 30 -Compress)))
}
Invoke-RestMethod "$base/capabilities" -Headers $header
"""

def skill_text(group: str, rows: list[dict]) -> str:
    fence = chr(96) * 3
    lines = [
        "---", f"name: sunday-{group}", f"description: Use Sunday {group} capabilities through the running local API with the existing shell.", "---",
        "", f"# Sunday {group}", "",
        "Do not register any new Agent Tool. Use the existing shell and the manifest next to the Sunday API key.",
        "Sunday’s internal shell already receives SUNDAY_API_MANIFEST from its running Core. Only an external Agent needs to copy the actual path from Settings > General > Sunday API. In WSL use the Windows host PowerShell; do not guess another host or port.",
        "Never print or embed either credential. In LAN mode an already authorized Core client uses its Core token in Authorization and the separate installation key in X-Sunday-API-Key. Never distribute the Core token merely to grant Sunday capability access. The manifest contains no token. Retain original product authorization and parameter validation.",
        GROUP_GUIDES.get(group, "Use the currently advertised operation catalog. Read current state before mutations; use returned IDs and actual statuses."),
        "", "## PowerShell", "", fence + "powershell", POWERSHELL, fence, "",
        "## Operations", "", "POST JSON objects. Question mark denotes an optional field. Paths belong to the Sunday host.",
    ]
    if group == "models":
        lines += [
            "", "## Unified model gateway", "",
            "GET the enabled model list from the same manifest and use its canonical id. "
            "For text-output models POST /v1/chat/completions. The same API key and model routing are used for local and remote models. "
            "Support text/image content parts according to the model, tools, streamed SSE and nonstream results. For SSE, require a final finish_reason and [DONE]; a stream_incomplete error or missing completion is not success. Never execute incomplete tool arguments or silently repeat a partially delivered request. "
            "Use a stable session_id when the configured provider requires session affinity. For a project-scoped model, supply project_id in the model-list query and in the request body. "
            "For non-text output, call the advertised direct.run operation and poll direct.get.",
            "", fence+"powershell",
            '$models = Invoke-RestMethod "$($manifest.model_base_url)/models" -Headers $header',
            '$models.data | Select-Object id, display_name, capability, output_type',
            '# Choose the canonical id from that result; do not assume a model name.',
            '$body = @{ model = $chosenId; messages = @(@{ role = "user"; content = $prompt }); stream = $false }',
            'Invoke-RestMethod "$($manifest.model_base_url)/chat/completions" -Headers $header -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes(($body | ConvertTo-Json -Depth 30 -Compress)))',
            fence, "",
        ]
    lines += ["", "## Operations", "", "POST JSON objects. Question mark denotes an optional field. Paths belong to the Sunday host."]
    for row in rows:
        name = row["name"]
        lines.append(f"- {name}: {CONTRACTS.get(name) or 'Arguments are not yet documented in this reference; consult the product contract.'}")
    return "\n".join(lines) + "\n"


def skill_bundle(rows: list[dict]) -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for group in sorted({row["group"] for row in rows}):
            archive.writestr("sunday-" + group + "/SKILL.md",
                             skill_text(group, [row for row in rows if row["group"] == group]))
        archive.writestr("README.md", "Sunday API skills\n\nInstall each skill directory into your Agent's supported skill folder. Copy the Shell setup from Sunday Settings, set SUNDAY_API_MANIFEST to the actual host manifest, and use the existing shell. The archive contains no credentials. Query the live capabilities before using these versioned references.\n")
    return buf.getvalue()
