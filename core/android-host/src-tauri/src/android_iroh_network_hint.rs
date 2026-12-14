use std::sync::Arc;

use jni::{JNIEnv, objects::JObject, sys::{jboolean, jint, jlong, JNI_FALSE, JNI_TRUE}};
use tauri::Manager;

use crate::p2p_bridge::P2pState;

const ENTER: jint = 1;
const CHANGED: jint = 2;
const LEAVE: jint = 3;

#[derive(Default)]
pub(crate) struct HintGate {
    newest: u64,
    active: bool,
    pending: bool,
    worker: bool,
}

impl HintGate {
    fn enter(&mut self, foreground: u64) -> bool {
        if foreground == 0 || foreground <= self.newest { return false; }
        self.newest = foreground;
        self.active = true;
        self.pending = false;
        true
    }

    fn is_active(&self, foreground: u64) -> bool {
        self.active && self.newest == foreground
    }

    fn leave(&mut self, foreground: u64) -> bool {
        if !self.is_active(foreground) { return false; }
        self.active = false;
        self.pending = false;
        true
    }

    // One in-flight worker and one trailing slot; no timer or unbounded queue.
    fn changed(&mut self, foreground: u64) -> Option<bool> {
        if !self.is_active(foreground) { return None; }
        self.pending = true;
        let spawn = !self.worker;
        self.worker = true;
        Some(spawn)
    }

    fn next(&mut self) -> Option<u64> {
        if self.pending && self.active {
            self.pending = false;
            Some(self.newest)
        } else {
            self.worker = false;
            None
        }
    }
}

async fn drain(state: Arc<P2pState>) {
    loop {
        let next = state.network_hint.lock().ok().and_then(|mut gate| gate.next());
        let Some(foreground) = next else { return; };
        // Missing endpoint is an intentional miss, not a dial or deferred
        // bootstrap. The only endpoint considered is the one already published
        // by the existing paired-transport path.
        let Some(endpoint) = state.existing_endpoint_for_network_hint().await else { continue; };
        if !state.network_hint.lock().is_ok_and(|gate| gate.is_active(foreground)) {
            continue;
        }
        // This cannot authorize a session, mark a transport ended, revive
        // stale input or choose a media path. It just wakes iroh discovery.
        endpoint.network_change().await;
    }
}

#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_AndroidIrohNetworkHint_nativeSignal(
    _env: JNIEnv,
    _origin: JObject,
    operation: jint,
    foreground: jlong,
) -> jboolean {
    let Ok(foreground) = u64::try_from(foreground) else { return JNI_FALSE; };
    let Some(state) = crate::APP.get().and_then(|app| app.try_state::<Arc<P2pState>>()) else {
        return JNI_FALSE;
    };
    let outcome = {
        let Ok(mut gate) = state.network_hint.lock() else { return JNI_FALSE; };
        match operation {
            ENTER => gate.enter(foreground).then_some(false),
            CHANGED => gate.changed(foreground),
            LEAVE => gate.leave(foreground).then_some(false),
            _ => None,
        }
    };
    match outcome {
        Some(spawn) => {
            if spawn { tauri::async_runtime::spawn(drain(Arc::clone(state.inner()))); }
            JNI_TRUE
        }
        None => JNI_FALSE,
    }
}
