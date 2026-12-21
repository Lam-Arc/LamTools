//! The one `TurnRunner` implementation.
//!
//! Before this file existed, `sunday-cli/src/serve.rs` and the Android host each
//! carried their own copy: event translation, approval handling, cancel tokens,
//! queue plumbing, history paging. They were about 90% identical, which is the
//! worst ratio: different enough to drift, similar enough that a fix in one would
//! look correct while the other stayed broken.
//!
//! A host's job is narrower than it looks. It should own:
//!
//!   * lifecycle and start/stop
//!   * paths, secrets and platform permissions
//!   * the transport (sockets, IPC, whatever the platform offers)
//!   * assembling the components below
//!
//! It should not own agent orchestration, event mapping, approvals or the queue.
//! That is what this module is: the part every host shares, built from a store, a
//! model and a grant policy.

use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use sunday_agent::{Approver, Env, TurnInput};
use sunday_protocol::{
    CancelToken, CommandReceipt, CommandStatus, EventKind, HostKind, Model, Permission, RunBudget, RunOutcome, SideEffect, Tool,
};
use sunday_store::{CommandAcceptance, Store};

use crate::app_server::{
    AdmittedTurn, BridgeEvent, EventSink, HistoryPage, PreparedTurn, QueueView, SteerOutcome, StopMode, TurnRunner,
};
use crate::policy::GrantPolicy;

/// Seconds since the epoch. Approvals store `expires_at` in seconds while event
/// timestamps are milliseconds; keeping the two named apart is the only thing that
/// stops one being compared against the other.
pub(crate) fn now_epoch() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|elapsed| elapsed.as_secs())
        .unwrap_or(0)
}

fn now_ms() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

/// Maps a journal event to the method a workbench dispatches on.
///
/// The payload is adapted too, not just renamed: the agent records `approval_id`
/// while the workbench reads `payload.request_id` and sends that value back. A
/// rename without the payload fix produces an approval card with no id, which the
/// user cannot answer.
pub fn translate(kind: &EventKind, payload: &serde_json::Value) -> (String, serde_json::Value) {
    let method = match kind {
        EventKind::CommandAccepted => "turn/accepted",
        EventKind::RunStarted => "turn/started",
        EventKind::ModelStarted => "turn/model_started",
        EventKind::ModelCompleted => "turn/model_completed",
        EventKind::ToolPrepared => "item/tool_prepared",
        EventKind::ApprovalRequested => "item/approval_request",
        EventKind::ApprovalResolved => "item/approval_resolved",
        EventKind::ToolDispatched => "item/tool_dispatched",
        EventKind::ToolSucceeded => "item/completed",
        EventKind::ToolFailed => "item/failed",
        EventKind::ToolOutcomeUnknown => "item/outcome_unknown",
        EventKind::ToolReplayed => "item/replayed",
        EventKind::GuidanceReceived => "item/guidance",
        EventKind::RunCancelled => "turn/cancelled",
        EventKind::RunCompleted | EventKind::RunFailed => "turn/completed",
        EventKind::RunWaitingForReconciliation => "turn/waiting_for_reconciliation",
        EventKind::ContextCompacted => "turn/context_compacted",
    };
    let mut payload = payload.clone();
    if matches!(
        kind,
        EventKind::ApprovalRequested | EventKind::ApprovalResolved
    ) {
        if let Some(object) = payload.as_object_mut() {
            if !object.contains_key("request_id") {
                if let Some(id) = object.get("approval_id").cloned() {
                    object.insert("request_id".into(), id);
                }
            }
        }
    }
    (method.to_owned(), payload)
}

fn queue_view(item: sunday_store::QueueItem) -> QueueView {
    QueueView {
        queue_item_id: item.queue_item_id,
        position: item.position,
        input: item.input,
        status: item.status,
    }
}

/// Everything a host must supply, and nothing it must implement.
pub struct CoreOptions {
    pub store: Store,
    pub model: Arc<dyn Model>,
    pub model_id: String,
    /// Absolute path the tools may touch. Resolved by the host, because only it
    /// knows what the platform's private storage is.
    pub workspace: String,
    pub host_kind: HostKind,
    pub policy: GrantPolicy,
    /// System prompt for a turn. Hosts differ: a headless server and an app may
    /// want different framing.
    pub system: Option<String>,
}

#[derive(Clone)]
struct ActiveTurn {
    turn_id: String,
    cancel: CancelToken,
}
type LiveTurns = Arc<Mutex<HashMap<String, ActiveTurn>>>;

struct ActiveTurnGuard {
    map: LiveTurns,
    thread: String,
    entry: ActiveTurn,
}
impl Drop for ActiveTurnGuard {
    fn drop(&mut self) {
        let mut map = self.map.lock().unwrap();
        if map.get(&self.thread).is_some_and(|current| current.cancel == self.entry.cancel) {
            map.remove(&self.thread);
        }
    }
}
struct PreparedHostTurn {
    runner: Arc<CoreRunner>,
    input: TurnInput,
    receipt: CommandReceipt,
    slot: ActiveTurnGuard,
}
impl PreparedTurn for PreparedHostTurn {
    fn run(self: Box<Self>, sink: EventSink<'_>) -> Result<(), String> {
        let Self { runner, input, receipt, slot } = *self;
        runner.run_admitted(input, receipt, slot, sink)
    }
}

/// The shared runner. One instance per core process.
pub struct CoreRunner {
    store: Mutex<Store>,
    model: Arc<dyn Model>,
    model_id: String,
    workspace: String,
    host_kind: HostKind,
    /// Shared so the host can change grants while a turn is running.
    policy: std::sync::Arc<crate::policy::LivePolicy>,
    system: Option<String>,
    /// Only legacy submissions without a caller ID need a locally generated ID.
    turn_seq: AtomicU64,
    live: LiveTurns,
}

impl CoreRunner {
    pub fn new(options: CoreOptions) -> Self {
        Self {
            store: Mutex::new(options.store),
            model: options.model,
            model_id: options.model_id,
            workspace: options.workspace,
            host_kind: options.host_kind,
            policy: std::sync::Arc::new(crate::policy::LivePolicy::new(options.policy)),
            system: options.system,
            turn_seq: AtomicU64::new(0),
            live: Arc::new(Mutex::new(HashMap::new())),
        }
    }

    fn mark_cancel(&self, thread: &str) -> bool {
        let map = self.live.lock().unwrap();
        if let Some(active) = map.get(thread) {
            active.cancel.cancel();
            return true;
        }
        false
    }

    fn attach_active(&self, map: &mut HashMap<String, ActiveTurn>, thread: &str, turn_id: String) -> ActiveTurnGuard {
        let entry = ActiveTurn { turn_id, cancel: CancelToken::new() };
        map.insert(thread.to_owned(), entry.clone());
        ActiveTurnGuard { map: Arc::clone(&self.live), thread: thread.to_owned(), entry }
    }

    fn admit(
        &self, thread: &str, prompt: &str, client: &str,
    ) -> Result<(CommandReceipt, BridgeEvent, Option<(TurnInput, ActiveTurnGuard)>), String> {
        if thread.is_empty() || prompt.is_empty() || client.len() > 256 || client.chars().any(char::is_control) {
            return Err("invalid turn submission".into());
        }
        let mut live = self.live.lock().unwrap();
        let mut store = self.store.lock().unwrap();
        let request_id = if client.is_empty() {
            format!("local:{}:{}:{}", std::process::id(), now_ms(), self.turn_seq.fetch_add(1, Ordering::SeqCst))
        } else { client.to_owned() };
        let turn_id = format!("turn-command:{request_id}");
        let envelope = sunday_protocol::CommandEnvelope {
            protocol_version: sunday_protocol::PROTOCOL_VERSION.to_string(),
            request_id,
            thread_id: thread.to_owned(),
            expected_revision: None,
            payload: sunday_protocol::Command::TurnStart { text: prompt.to_owned() },
        };
        store.expire_stale_approvals(now_epoch()).map_err(|error| error.to_string())?;
        let allow_new = !live.contains_key(thread) && !store.has_pending_approval(thread).map_err(|error| error.to_string())?;
        let (receipt, replay) = match store.admit_command("local", &envelope, allow_new, Some(&turn_id))
            .map_err(|error| error.to_string())? {
            CommandAcceptance::New(receipt) => (receipt, false),
            CommandAcceptance::Replay(receipt) => (receipt, true),
        };
        let seq = receipt.seq.ok_or("accepted command has no journal position")?;
        let event = store.events_through(thread, seq.saturating_sub(1), seq).map_err(|error| error.to_string())?
            .into_iter().find(|event| event.seq == seq
                && event.kind == EventKind::CommandAccepted
                && event.event_id == format!("{}:accepted", receipt.request_id))
            .ok_or("accepted command has no matching journal event")?;
        let (method, payload) = translate(&event.kind, &event.payload);
        let accepted = BridgeEvent {
            method, seq, payload, created_at_ms: Some(event.created_at),
            client_message_id: (!client.is_empty()).then(|| client.to_owned()),
        };
        if replay { return Ok((receipt, accepted, None)); }
        let input = TurnInput {
            thread_id: thread.to_owned(), turn_id: turn_id.clone(), prompt: prompt.to_owned(),
            model_id: self.model_id.clone(), system: self.system.clone(),
        };
        let slot = self.attach_active(&mut live, thread, turn_id);
        Ok((receipt, accepted, Some((input, slot))))
    }

    fn run_admitted(&self, input: TurnInput, receipt: CommandReceipt, slot: ActiveTurnGuard, sink: EventSink<'_>) -> Result<(), String> {
        let thread = input.thread_id.clone();
        let request = receipt.request_id;
        self.store.lock().unwrap().transition_turn_receipt(&thread, &request, CommandStatus::Accepted, CommandStatus::Running)
            .map_err(|error| error.to_string())?;
        let run = (|| -> Result<RunOutcome, sunday_protocol::CoreError> {
            let owned = self.build_tools().map_err(sunday_protocol::CoreError::invalid)?;
            let tools: Vec<&dyn Tool> = owned.iter().map(|tool| tool.as_ref()).collect();
            let env = Env {
                store: &self.store, model: self.model.as_ref(), tools: &tools,
                approver: self.policy.as_ref() as &dyn Approver, cancel: &slot.entry.cancel,
                workspace: "local".into(), host: self.host_kind, context: None,
            };
            let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()
                .map_err(sunday_protocol::CoreError::storage)?;
            runtime.block_on(sunday_agent::run_turn(&env, input, RunBudget::default()))
        })();
        self.finalize_turn(&thread, &request, &run)?;
        self.emit_journal(&thread, sink, receipt.seq.unwrap_or(0))?;
        Self::run_result(run)
    }

    fn finalize_turn(
        &self, thread: &str, request: &str,
        run: &Result<RunOutcome, sunday_protocol::CoreError>,
    ) -> Result<(), String> {
        let status = match run {
            Ok(RunOutcome::Completed { .. }) => CommandStatus::Completed,
            Ok(RunOutcome::Cancelled) => CommandStatus::Cancelled,
            Ok(RunOutcome::NeedsApproval { .. }) => CommandStatus::AwaitingApproval,
            Ok(RunOutcome::WaitingForReconciliation { .. })
                | Err(sunday_protocol::CoreError::Storage { .. } | sunday_protocol::CoreError::OutcomeUnknown { .. }) => CommandStatus::OutcomeUnknown,
            _ => CommandStatus::Failed,
        };
        let mut store = self.store.lock().unwrap();
        let turn_id = format!("turn-command:{request}");
        let terminal = match status {
            CommandStatus::Failed => Some((EventKind::RunFailed, "failed")),
            CommandStatus::OutcomeUnknown if !matches!(run, Ok(RunOutcome::WaitingForReconciliation { .. })) =>
                Some((EventKind::RunWaitingForReconciliation, "outcome_unknown")),
            _ => None,
        };
        if let Some((kind, state)) = terminal {
            store.append_event("local", thread, &format!("{thread}:{turn_id}:{state}"), kind,
                serde_json::json!({"turn_id": turn_id, "status": state}))
                .map_err(|error| error.to_string())?;
        }
        store.transition_turn_receipt(thread, request, CommandStatus::Running, status)
            .map_err(|error| error.to_string())
    }

    fn run_result(run: Result<RunOutcome, sunday_protocol::CoreError>) -> Result<(), String> {
        match run {
            Ok(RunOutcome::Completed { .. } | RunOutcome::Cancelled | RunOutcome::NeedsApproval { .. }) => Ok(()),
            Ok(RunOutcome::WaitingForReconciliation { tool_call_id, hint }) => Err(format!("outcome unknown for {tool_call_id}: {hint}")),
            Ok(RunOutcome::BudgetExhausted { reason }) => Err(format!("budget exhausted: {reason:?}")),
            Err(error) => Err(error.to_string()),
        }
    }

    /// Replays the journal from `from_seq` to the sink.
    fn emit_journal(&self, thread: &str, sink: EventSink<'_>, from_seq: u64) -> Result<(), String> {
        for event in self.events(thread, from_seq)? {
            sink(event);
        }
        Ok(())
    }
}

impl CoreRunner {
    /// What the journal says about work that was interrupted.
    ///
    /// This is the fact a resume reports on. The lifecycle marker only records what
    /// a process believed when it lost visibility; this knows which tool calls were
    /// dispatched and never answered.
    pub fn recovery(&self) -> Result<sunday_store::RecoveryPlan, sunday_protocol::CoreError> {
        self.store.lock().expect("store lock").recover()
    }
}

/// One tool, as a settings screen needs to describe it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ToolDescriptor {
    pub id: String,
    pub description: String,
    pub side_effect: SideEffect,
    pub permission: Permission,
}

impl CoreRunner {
    /// The tools a turn may use.
    ///
    /// This is the single list. `tool_catalog` reads it, so a grant can only be offered
    /// for a tool that actually exists, and adding a tool cannot leave the settings
    /// screen behind.
    fn build_tools(&self) -> Result<Vec<Arc<dyn Tool>>, String> {
        let files = Arc::new(
            sunday_platform::LocalFiles::new(&self.workspace).map_err(|error| error.to_string())?,
        );
        Ok(vec![
            Arc::new(sunday_tools::file_read::ReadFile::new(files.clone())),
            Arc::new(sunday_tools::file_write::WriteFile::new(files)),
        ])
    }

    /// What the settings screen may show, and what it may grant.
    pub fn tool_catalog(&self) -> Vec<ToolDescriptor> {
        let Ok(tools) = self.build_tools() else {
            // A workspace that cannot be resolved means no tool can run, so an empty
            // catalogue is the truth rather than an error the screen cannot act on.
            return Vec::new();
        };
        tools
            .iter()
            .map(|tool| {
                let spec = tool.spec();
                ToolDescriptor {
                    id: spec.id.clone(),
                    description: spec.description.clone(),
                    side_effect: spec.side_effect,
                    permission: spec.permission,
                }
            })
            .collect()
    }

    /// Replaces the grant policy for every future tool call.
    ///
    /// A call already decided keeps its decision: re-asking halfway through a turn would
    /// mean a tool could be approved after it had started.
    pub fn set_policy(&self, policy: GrantPolicy) {
        self.policy.replace(policy);
    }

    /// The policy in force, for a screen that must show the truth.
    pub fn policy_snapshot(&self) -> GrantPolicy {
        self.policy.snapshot()
    }
}

impl TurnRunner for CoreRunner {
    fn admit_turn(self: Arc<Self>, thread: &str, prompt: &str, message: &str) -> Result<Option<AdmittedTurn>, String> {
        let (receipt, accepted, pending) = self.admit(thread, prompt, message)?;
        let worker = pending.map(|(input, slot)| Box::new(PreparedHostTurn {
            runner: Arc::clone(&self), input, slot, receipt: receipt.clone(),
        }) as Box<dyn PreparedTurn>);
        Ok(Some(AdmittedTurn { receipt, accepted, worker }))
    }

    fn start_turn(&self, thread: &str, prompt: &str, message: &str, sink: EventSink<'_>) -> Result<(), String> {
        let (receipt, accepted, pending) = self.admit(thread, prompt, message)?;
        sink(accepted);
        if let Some((input, slot)) = pending {
            self.run_admitted(input, receipt, slot, sink)?;
        }
        Ok(())
    }

    fn check_approval(&self, request_id: &str) -> Result<(), String> {
        let store = self.store.lock().unwrap();
        // `pending_call` answers "which call is this", not "may it still run", so the
        // gate has to ask for the lifecycle explicitly. Without this an approval an
        // hour past its deadline still looked answerable and the click was accepted.
        match store.approval_gate(request_id, now_epoch()) {
            Ok(Some(sunday_store::ApprovalStatus::Pending)) => Ok(()),
            Ok(Some(sunday_store::ApprovalStatus::Expired)) => {
                Err(format!("该审批已过期，不能再授权执行：{request_id}"))
            }
            Ok(Some(sunday_store::ApprovalStatus::Answered)) => {
                Err(format!("该审批已被处理过：{request_id}"))
            }
            Ok(None) => Err(format!("找不到这个审批：{request_id}")),
            Err(error) => Err(error.to_string()),
        }
    }

    fn has_pending_approval(&self, thread_id: &str) -> Result<bool, String> {
        let store = self.store.lock().unwrap();
        store
            .has_pending_approval(thread_id)
            .map_err(|error| error.to_string())
    }

    fn settled_approvals(
        &self,
        thread_id: &str,
        now_epoch: u64,
    ) -> Result<Vec<(String, String)>, String> {
        let mut store = self.store.lock().unwrap();
        // Close what just aged out, then report everything that is already settled so
        // a card from an earlier run cannot come back as answerable.
        store
            .expire_stale_approvals(now_epoch)
            .map_err(|error| error.to_string())?;
        store
            .settled_approvals(thread_id)
            .map_err(|error| error.to_string())
    }

    fn respond(
        &self, thread_id: &str, request_id: &str, decision: &str, guidance: &str, sink: EventSink<'_>,
    ) -> Result<(), String> {
        let (slot, from, turn, call, digest) = {
            let mut live = self.live.lock().unwrap();
            if live.contains_key(thread_id) { return Err("conversation already has an active turn".into()); }
            let store = self.store.lock().unwrap();
            if store.approval_owner(request_id).map_err(|error| error.to_string())?.as_deref() != Some(thread_id)
                || store.approval_gate(request_id, now_epoch()).map_err(|error| error.to_string())? != Some(sunday_store::ApprovalStatus::Pending) {
                return Err("approval is no longer pending in this conversation".into());
            }
            let (call, digest) = store.pending_call(request_id).map_err(|error| error.to_string())?
                .ok_or("approval has no pending call")?;
            let continuation = store.load_continuation(thread_id).map_err(|error| error.to_string())?;
            let turn = continuation.filter(|row| row.pending_call_id.as_deref() == Some(call.id.as_str()))
                .map(|row| row.turn_id).ok_or("approval no longer matches the saved turn")?;
            let from = store.projection(thread_id).map_err(|error| error.to_string())?.last_seq;
            (self.attach_active(&mut live, thread_id, turn.clone()), from, turn, call, digest)
        };
        let receipt = turn.strip_prefix("turn-command:");
        match decision {
            "deny" | "skip" => {
                let mut store = self.store.lock().unwrap();
                store.respond_approval(request_id, &digest, now_epoch(), false).map_err(|e| e.to_string())?;
                store.append_event(
                    "local", thread_id, &format!("{thread_id}:{request_id}:resolved"), EventKind::ApprovalResolved,
                    serde_json::json!({"approval_id": request_id, "turn_id": turn, "tool_call_id": call.id, "decision": "deny"}),
                ).map_err(|e| e.to_string())?;
                store.append_event(
                    "local", thread_id, &format!("{thread_id}:{request_id}:closed"), EventKind::RunCompleted,
                    serde_json::json!({"turn_id": turn, "text": "", "denied": true}),
                ).map_err(|e| e.to_string())?;
                store.clear_continuation(thread_id).map_err(|error| error.to_string())?;
                if let Some(request) = receipt {
                    store.transition_turn_receipt(thread_id, request, CommandStatus::AwaitingApproval, CommandStatus::Completed)
                        .map_err(|e| e.to_string())?;
                }
                drop(store);
                return self.emit_journal(thread_id, sink, from);
            }
            "guide" => {
                let guidance_id = format!("{thread_id}:guide:{}", now_ms());
                self.store.lock().unwrap().append_guidance(thread_id, &guidance_id, guidance)
                    .map_err(|e| e.to_string())?;
                return self.emit_journal(thread_id, sink, from);
            }
            "approve" | "trust" => {}
            other => return Err(format!("unsupported decision {other}")),
        }

        // Preparation failures must not consume the approval or change its durable state.
        let owned = self.build_tools()?;
        let tools: Vec<&dyn Tool> = owned.iter().map(|tool| tool.as_ref()).collect();
        let env = Env {
            store: &self.store, model: self.model.as_ref(), tools: &tools,
            approver: self.policy.as_ref() as &dyn Approver, cancel: &slot.entry.cancel,
            workspace: "local".into(), host: self.host_kind, context: None,
        };
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()
            .map_err(|error| format!("runtime: {error}"))?;
        if slot.entry.cancel.is_cancelled() { return Err("approval was stopped before dispatch".into()); }
        if let Some(request) = receipt {
            self.store.lock().unwrap().transition_turn_receipt(thread_id, request, CommandStatus::AwaitingApproval, CommandStatus::Running)
                .map_err(|error| error.to_string())?;
        }
        let run = runtime.block_on(sunday_agent::resume_turn(&env, thread_id, request_id, &digest, RunBudget::default()));
        let consumed = {
            let mut store = self.store.lock().unwrap();
            let consumed = store.approval_status(request_id).map_err(|error| error.to_string())?.as_deref() == Some("allowed");
            if consumed {
                store.append_event("local", thread_id, &format!("{thread_id}:{request_id}:resolved"), EventKind::ApprovalResolved,
                    serde_json::json!({"approval_id": request_id, "turn_id": turn, "decision": "approve"}),
                ).map_err(|error| error.to_string())?;
            }
            consumed
        };
        if let Some(request) = receipt {
            if consumed {
                self.finalize_turn(thread_id, request, &run)?;
            } else {
                self.store.lock().unwrap().transition_turn_receipt(thread_id, request, CommandStatus::Running, CommandStatus::AwaitingApproval)
                    .map_err(|error| error.to_string())?;
            }
        }
        self.emit_journal(thread_id, sink, from)?;
        Self::run_result(run)
    }

    fn cancel(&self, thread_id: &str) -> Result<Vec<BridgeEvent>, String> {
        self.mark_cancel(thread_id);
        Ok(Vec::new())
    }

    fn events(&self, thread_id: &str, after: u64) -> Result<Vec<BridgeEvent>, String> {
        let stored = self.store.lock().unwrap().events(thread_id, after).map_err(|error| error.to_string())?;
        Ok(stored.into_iter().map(|event| {
            let (method, payload) = translate(&event.kind, &event.payload);
            let client_message_id = if event.kind == EventKind::CommandAccepted {
                event.event_id.strip_suffix(":accepted").and_then(|id| (!id.starts_with("local:")).then(|| id.to_owned()))
            } else { None };
            BridgeEvent { method, seq: event.seq, payload, client_message_id, created_at_ms: Some(event.created_at) }
        }).collect())
    }

    fn open_thread(&self, thread_id: &str) -> Result<Vec<BridgeEvent>, String> {
        self.events(thread_id, 0)
    }

    fn history(
        &self,
        thread_id: &str,
        before_seq: Option<u64>,
        limit: usize,
    ) -> Result<HistoryPage, String> {
        let store = self.store.lock().unwrap();
        let (events, has_more) = store
            .history_page(thread_id, before_seq, limit)
            .map_err(|e| e.to_string())?;
        let total = store.event_count(thread_id).map_err(|e| e.to_string())?;
        Ok(HistoryPage {
            events: events
                .into_iter()
                .map(|event| {
                    let (method, payload) = translate(&event.kind, &event.payload);
                    BridgeEvent {
                        method,
                        seq: event.seq,
                        payload,
                        client_message_id: None,
                        created_at_ms: Some(event.created_at),
                    }
                })
                .collect(),
            has_more,
            total_items: total,
        })
    }

    fn queue(&self, thread_id: &str) -> Result<Vec<QueueView>, String> {
        let store = self.store.lock().unwrap();
        Ok(store
            .queue(thread_id)
            .map_err(|e| e.to_string())?
            .into_iter()
            .map(queue_view)
            .collect())
    }

    fn queue_create(
        &self,
        thread_id: &str,
        queue_item_id: &str,
        text: &str,
    ) -> Result<Vec<QueueView>, String> {
        let mut store = self.store.lock().unwrap();
        store
            .enqueue(thread_id, queue_item_id, text)
            .map_err(|e| e.to_string())?;
        Ok(store
            .queue(thread_id)
            .map_err(|e| e.to_string())?
            .into_iter()
            .map(queue_view)
            .collect())
    }

    fn queue_update(
        &self,
        thread_id: &str,
        queue_item_id: &str,
        text: &str,
    ) -> Result<Vec<QueueView>, String> {
        let mut store = self.store.lock().unwrap();
        if !store
            .update_queue_item(thread_id, queue_item_id, text)
            .map_err(|e| e.to_string())?
        {
            return Err(format!("no queue item {queue_item_id} in {thread_id}"));
        }
        Ok(store
            .queue(thread_id)
            .map_err(|e| e.to_string())?
            .into_iter()
            .map(queue_view)
            .collect())
    }

    fn queue_delete(&self, thread_id: &str, queue_item_id: &str) -> Result<Vec<QueueView>, String> {
        let mut store = self.store.lock().unwrap();
        // Deleting something already gone is the state the caller wanted, so a
        // double click must not surface as a failure.
        store
            .delete_queue_item(thread_id, queue_item_id)
            .map_err(|e| e.to_string())?;
        Ok(store
            .queue(thread_id)
            .map_err(|e| e.to_string())?
            .into_iter()
            .map(queue_view)
            .collect())
    }

    fn queue_reorder(&self, thread_id: &str, order: &[String]) -> Result<Vec<QueueView>, String> {
        let mut store = self.store.lock().unwrap();
        store
            .reorder_queue(thread_id, order)
            .map_err(|e| e.to_string())?;
        Ok(store
            .queue(thread_id)
            .map_err(|e| e.to_string())?
            .into_iter()
            .map(queue_view)
            .collect())
    }

    fn steer(&self, thread_id: &str, turn_id: &str, text: &str) -> Result<SteerOutcome, String> {
        let active = self.live.lock().unwrap();
        if !active.get(thread_id).is_some_and(|entry| !entry.cancel.is_cancelled()
            && (turn_id.is_empty() || turn_id == entry.turn_id)) {
            // Answering "applied" with nothing running would make the UI show the
            // text as delivered while the user never sees it again.
            return Ok(SteerOutcome {
                applied: false,
                queued: false,
                reason: if turn_id.is_empty() {
                    "run_not_active".into()
                } else {
                    "active_turn_mismatch".into()
                },
            });
        }
        let mut store = self.store.lock().unwrap();
        let guidance_id = format!("{thread_id}:steer:{}", now_ms());
        store
            .append_guidance(thread_id, &guidance_id, text)
            .map_err(|e| e.to_string())?;
        Ok(SteerOutcome {
            applied: true,
            queued: false,
            reason: String::new(),
        })
    }

    fn stop_turn(
        &self,
        thread_id: &str,
        mode: StopMode,
        _sink: EventSink<'_>,
    ) -> Result<(), String> {
        // The worker, not an optimistic transport acknowledgement, owns the terminal journal event.
        if self.mark_cancel(thread_id) { return Ok(()); }
        if matches!(mode, StopMode::Terminate | StopMode::ForceReset) {
            let active = self.live.lock().unwrap();
            if let Some(entry) = active.get(thread_id) {
                entry.cancel.cancel();
            } else {
                self.store.lock().unwrap().clear_continuation(thread_id).map_err(|error| error.to_string())?;
            }
        }
        Ok(())
    }

    fn command_catalog(&self) -> Vec<serde_json::Value> {
        // Only what the core can actually do. A longer list would be a lie the
        // palette tells the user.
        let mut commands = vec![
            serde_json::json!({
                "name": "clear",
                "title": "Clear the conversation",
                "description": "Start a fresh conversation in this thread.",
                "source": "core",
                "action": "run_action",
                "kind": "action",
                "accepts_args": false,
            }),
            serde_json::json!({
                "name": "tools",
                "title": "List available tools",
                "description": "Ask the model which tools it can use here.",
                "source": "core",
                "action": "expand_on_send",
                "kind": "action",
                "accepts_args": false,
            }),
        ];
        // The tools themselves are also commands, so a user can ask for one by
        // name instead of hoping the model picks it.
        for spec in offered_tools() {
            commands.push(serde_json::json!({
                "name": spec.id,
                "title": spec.id,
                "description": spec.description,
                "source": "core",
                "action": "expand_on_send",
                "kind": "tool",
                "accepts_args": true,
            }));
        }
        commands
    }

    fn expand_command(&self, name: &str, arguments: &str) -> Result<String, String> {
        match name {
            "clear" => Ok("The user asked to clear this conversation. Acknowledge briefly; the                            UI handles the reset."
                .to_owned()),
            "tools" => {
                let names: Vec<String> = offered_tools().into_iter().map(|t| t.id).collect();
                Ok(format!(
                    "List these tools and what each is for, in one line each: {}",
                    names.join(", ")
                ))
            }
            other => {
                if offered_tools().iter().any(|spec| spec.id == other) {
                    if arguments.trim().is_empty() {
                        return Err(format!("{other} needs arguments"));
                    }
                    Ok(format!("Use the {other} tool. {arguments}"))
                } else {
                    Err(format!("unknown command: {other}"))
                }
            }
        }
    }

    /// Not part of the protocol: the host uses this to answer "is anything
    /// running" for lifecycle decisions such as pausing on background.
    fn recovery(&self) -> Result<sunday_store::RecoveryPlan, String> {
        CoreRunner::recovery(self).map_err(|error| error.to_string())
    }

    fn running_threads(&self) -> Vec<String> {
        self.live.lock().unwrap().keys().cloned().collect()
    }
}

/// Tool specs the core offers, so a host can describe them without duplicating
/// the list. Used by `command.catalog` and by any UI that wants to explain what
/// it is about to do.
pub fn offered_tools() -> Vec<sunday_protocol::ToolSpec> {
    let Ok(files) = sunday_platform::LocalFiles::new(std::env::temp_dir()) else {
        return Vec::new();
    };
    let files = Arc::new(files);
    let read = sunday_tools::file_read::ReadFile::new(files.clone());
    let write = sunday_tools::file_write::WriteFile::new(files);
    vec![
        sunday_protocol::Tool::spec(&read).clone(),
        sunday_protocol::Tool::spec(&write).clone(),
    ]
}

/// A model that replays a fixed script, for hosts that must start without a
/// provider and for tests.
///
/// Lives here rather than in the CLI so the Android host can start in the same
/// way; previously each host had its own copy.
pub fn scripted_model(script: &str) -> Result<ScriptedModel, sunday_protocol::CoreError> {
    ScriptedModel::from_json(script)
}

pub struct ScriptedModel {
    turns: std::sync::Mutex<Vec<sunday_protocol::ModelTurn>>,
}

impl ScriptedModel {
    /// A script is a JSON array of turns. `{"text": "..."}` or
    /// `{"tool_calls": [{"id": "...", "name": "...", "args": {...}}]}`.
    pub fn from_json(text: &str) -> Result<Self, sunday_protocol::CoreError> {
        let raw: serde_json::Value = serde_json::from_str(text)
            .map_err(|e| sunday_protocol::CoreError::invalid(format!("script is not json: {e}")))?;
        let array = raw
            .as_array()
            .ok_or_else(|| sunday_protocol::CoreError::invalid("script must be a JSON array"))?;
        let mut turns = Vec::new();
        for (index, entry) in array.iter().enumerate() {
            let text = entry
                .get("text")
                .and_then(|v| v.as_str())
                .map(str::to_owned);
            let mut tool_calls = Vec::new();
            if let Some(calls) = entry.get("tool_calls").and_then(|v| v.as_array()) {
                for call in calls {
                    let id = call.get("id").and_then(|v| v.as_str()).ok_or_else(|| {
                        sunday_protocol::CoreError::invalid(format!("turn {index} call has no id"))
                    })?;
                    let name = call.get("name").and_then(|v| v.as_str()).ok_or_else(|| {
                        sunday_protocol::CoreError::invalid(format!(
                            "turn {index} call has no name"
                        ))
                    })?;
                    tool_calls.push(sunday_protocol::ToolCall {
                        id: id.to_owned(),
                        name: name.to_owned(),
                        args: call.get("args").cloned().unwrap_or(serde_json::json!({})),
                    });
                }
            }
            turns.push(sunday_protocol::ModelTurn {
                text,
                reasoning: None,
                tool_calls,
                usage: None,
                provider_state: None,
            });
        }
        if turns.is_empty() {
            return Err(sunday_protocol::CoreError::invalid("script has no turns"));
        }
        Ok(Self {
            turns: std::sync::Mutex::new(turns),
        })
    }
}

#[async_trait::async_trait]
impl Model for ScriptedModel {
    async fn stream(
        &self,
        _request: sunday_protocol::ModelRequest,
        sink: &mut (dyn FnMut(sunday_protocol::ModelDelta) + Send),
    ) -> Result<sunday_protocol::ModelTurn, sunday_protocol::CoreError> {
        let mut turns = self.turns.lock().unwrap();
        if turns.is_empty() {
            return Err(sunday_protocol::CoreError::model(
                "the script ran out of turns, which means the loop asked for more than expected",
            ));
        }
        let turn = turns.remove(0);
        if let Some(text) = &turn.text {
            sink(sunday_protocol::ModelDelta::Text(text.clone()));
        }
        Ok(turn)
    }
}
