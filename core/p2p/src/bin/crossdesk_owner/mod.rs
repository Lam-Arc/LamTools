//! Native-only adapter between an authenticated Iroh peer, the local Core
//! lease owner, and the one original signed-in CrossDesk host. No media here.
#[cfg(test)]
mod tests;
use anyhow::{ensure, Context, Result};
use serde_json::{json, Value};
use std::{
    collections::BTreeMap,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};
use sunday_p2p::{
    crossdesk_windows::{CrossDeskWindowsHost, SignalDeployment, OFFICIAL_SIGNAL_HOST, OFFICIAL_SIGNAL_PORT},
    link::{ControlRelayOwner, ControlWakeScope},
};

const UNAVAILABLE: &str = "Current native owner unavailable";
const INVALID: &str = "Invalid native request";
const WATCHDOG: Duration = Duration::from_secs(6);
const INPUT_PROOF_BUDGET: Duration = Duration::from_millis(300);
const MAX_REPLY: usize = 16 * 1024;

pub(super) struct SignalTunnel {
    pub(super) port: u16,
    pub(super) certificate: String,
}

pub(super) fn project_endpoint() -> Result<((String, u16), Option<SignalTunnel>, SignalDeployment)> {
    use std::io::Read;
    let path = std::env::var_os("SUNDAY_CROSSDESK_OWNER_CONFIG")
        .map(std::path::PathBuf::from)
        .context("Missing explicit CrossDesk Core owner configuration")?;
    ensure!(
        path.is_absolute(),
        "Owner config must be an absolute project file"
    );
    let mut raw = Vec::new();
    std::fs::File::open(&path)
        .map_err(|_| anyhow::anyhow!(UNAVAILABLE))?
        .take(8193)
        .read_to_end(&mut raw)
        .map_err(|_| anyhow::anyhow!(UNAVAILABLE))?;
    ensure!(raw.len() <= 8192, "Invalid owner configuration");
    let doc: Value = serde_json::from_slice(raw.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(&raw))?;
    if doc.get("mode").is_some() || doc.get("officialUseApproved").is_some() {
        ensure!(
            exact(&doc, &["mode", "officialUseApproved"])
            && doc["mode"] == "official-crossdesk" && doc["officialUseApproved"] == true,
            "Official CrossDesk requires an explicit approved local deployment"
        );
        return Ok(((OFFICIAL_SIGNAL_HOST.into(), OFFICIAL_SIGNAL_PORT), None, SignalDeployment::OfficialApproved));
    }
    let endpoint = local_endpoint(&raw)?;
    let tunnel = if doc.get("irohTunnel") == Some(&Value::Bool(true)) {
        let root = path.canonicalize()?.parent().context(UNAVAILABLE)?.to_path_buf();
        let directory = std::path::Path::new(field(&doc, "certsDir")?);
        ensure!(!directory.is_absolute() && doc.get("clientEndpoint").is_none(), "{INVALID}");
        let cert = root.join(directory).join("api.crossdesk.cn_bundle.crt").canonicalize()?;
        ensure!(cert.starts_with(&root), "{INVALID}");
        let mut raw = String::new();
        std::fs::File::open(cert)?.take(4097).read_to_string(&mut raw)?;
        let certificate = raw.trim().to_owned();
        ensure!(valid_loopback_certificate(&certificate), "{INVALID}");
        Some(SignalTunnel { port: endpoint.1, certificate })
    } else { None };
    Ok((endpoint, tunnel, SignalDeployment::Private))
}

fn valid_loopback_certificate(pem: &str) -> bool {
    let body = pem.strip_prefix("-----BEGIN CERTIFICATE-----")
        .and_then(|body| body.strip_suffix("-----END CERTIFICATE-----"));
    pem.len() <= 4096 && body.is_some_and(|body| {
        body.as_bytes().iter().all(|c| c.is_ascii_alphanumeric() || b"+/=\r\n".contains(c))
    })
}
fn local_endpoint(raw: &[u8]) -> Result<(String, u16)> {
    ensure!(raw.len() <= 8192, "Invalid owner configuration");
    let v: Value = serde_json::from_slice(raw.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(raw))
        .map_err(|_| anyhow::anyhow!("Invalid owner configuration"))?;
    let realm = v
        .get("realm")
        .and_then(Value::as_str)
        .context("No explicit original WSS realm")?;
    ensure!(
        matches!(realm, "127.0.0.1" | "localhost"),
        "This owner currently supports explicit loopback WSS only"
    );
    let port = v
        .get("port")
        .and_then(Value::as_u64)
        .filter(|p| (1024..=65535).contains(p))
        .context("Invalid original WSS port")?;
    let Some(advertised) = v.get("clientEndpoint") else {
        return Ok((realm.to_string(), port as u16));
    };
    ensure!(exact(advertised, &["realm", "port"]), "Invalid CrossDesk client endpoint");
    let host = field(advertised, "realm")?;
    let client_port = advertised["port"].as_u64().filter(|p| (1..=65535).contains(p))
        .context("Invalid CrossDesk client port")?;
    ensure!(valid_client_realm(host), "Invalid CrossDesk client realm");
    Ok((host.to_string(), client_port as u16))
}

fn valid_client_realm(host: &str) -> bool {
    let Some((prefix, suffix)) = host.rsplit_once('.') else { return false; };
    host.len() <= 253 && !prefix.is_empty() &&
        suffix.as_bytes().first().is_some_and(u8::is_ascii_alphabetic) &&
        host.split('.').all(|label| {
            let bytes = label.as_bytes();
            (1..=63).contains(&bytes.len()) &&
                bytes[0].is_ascii_alphanumeric() && bytes[bytes.len()-1].is_ascii_alphanumeric() &&
                bytes.iter().all(|byte| byte.is_ascii_alphanumeric() || *byte == b'-')
        })
}

fn hex(s: &str, n: usize) -> bool {
    s.len() == n
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
fn identifier(s: &str, n: usize) -> bool {
    !s.is_empty()
        && s.len() <= n
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-_".contains(&b))
}
fn controller(s: &str) -> bool {
    (3..=20).contains(&s.len()) && s.bytes().all(|b| b.is_ascii_digit())
}
fn field<'a>(v: &'a Value, key: &str) -> Result<&'a str> {
    v.get(key).and_then(Value::as_str).context(INVALID)
}
fn exact(v: &Value, keys: &[&str]) -> bool {
    v.as_object()
        .is_some_and(|m| m.len() == keys.len() && keys.iter().all(|k| m.contains_key(*k)))
}
fn ack(v: &Value) -> bool {
    exact(v, &["accepted"]) && v["accepted"] == true
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Route {
    Host,
    Enroll,
    Bind,
    Pairs,
    Bound,
    Intent,
    Join,
    InputScope,
    ManagedTarget,
    ManagedBind,
}
impl Route {
    fn path(self) -> &'static str {
        match self {
            Self::Host => "crossdesk-native-host",
            Self::Enroll => "crossdesk-native-enroll",
            Self::Bind => "crossdesk-native-bind",
            Self::Pairs => "crossdesk-native-pairs",
            Self::Bound => "crossdesk-native-bound",
            Self::Intent => "crossdesk-verified-intent",
            Self::Join => "crossdesk-paired-join",
            Self::InputScope => "crossdesk-native-input-scope",
            Self::ManagedTarget => "crossdesk-managed-target",
            Self::ManagedBind => "crossdesk-managed-bind",
        }
    }
    fn private(self) -> bool {
        matches!(self, Self::Host | Self::Pairs | Self::Bound)
    }
}
fn decode<'a>(method: &str, v: &'a Value) -> Result<(Route, &'a str, Value)> {
    let session = field(v, "sessionId")?;
    ensure!(session.len() == 22 && identifier(session, 22), "{INVALID}");
    let (route, body) = match method {
        "crossdesk/native-enroll"
            if exact(v, &["sessionId", "loginPublicKey"])
                && hex(field(v, "loginPublicKey")?, 64) =>
        {
            (Route::Enroll, json!({"loginPublicKey":v["loginPublicKey"]}))
        }
        "crossdesk/native-bind"
            if exact(v, &["sessionId", "nativeTrustPublicKey"])
                && hex(field(v, "nativeTrustPublicKey")?, 64) =>
        {
            (
                Route::Bind,
                json!({"nativeTrustPublicKey":v["nativeTrustPublicKey"]}),
            )
        }
        "crossdesk/verified-intent" if exact(v, &["sessionId"]) => (Route::Intent, json!({})),
        "crossdesk/input-state" if exact(v, &["sessionId"]) => (Route::InputScope, json!({})),
        "crossdesk/managed-target" if exact(v, &["sessionId"]) => (Route::ManagedTarget, json!({})),
        "crossdesk/managed-bind"
            if exact(v, &["sessionId", "controllerId", "nativeTrustPublicKey"])
                && controller(field(v, "controllerId")?)
                && hex(field(v, "nativeTrustPublicKey")?, 64) =>
        {
            (Route::ManagedBind, json!({"controllerId":v["controllerId"],
                "nativeTrustPublicKey":v["nativeTrustPublicKey"]}))
        }
        "crossdesk/paired-join"
            if exact(v, &["sessionId", "intentHandle"]) && hex(field(v, "intentHandle")?, 32) =>
        {
            (Route::Join, json!({"intentHandle":v["intentHandle"]}))
        }
        _ => anyhow::bail!("{INVALID}"),
    };
    Ok((route, session, body))
}

type Pairs = BTreeMap<String, String>;
fn pairs(v: &Value) -> Result<Pairs> {
    ensure!(exact(v, &["pairs"]), "{UNAVAILABLE}");
    let rows = v["pairs"].as_array().context(UNAVAILABLE)?;
    ensure!(rows.len() <= 64, "{UNAVAILABLE}");
    let mut pairs = Pairs::new();
    for row in rows {
        ensure!(
            exact(row, &["registeredControllerId", "nativeTrustPublicKey"]),
            "{UNAVAILABLE}"
        );
        let (id, key) = (
            field(row, "registeredControllerId")?,
            field(row, "nativeTrustPublicKey")?,
        );
        ensure!(controller(id) && hex(key, 64), "{UNAVAILABLE}");
        // The same live native identity may own several current parent leases.
        // Collapse identical grants; contradictory keys for a wire are denied.
        let known = pairs
            .entry(format!("C-{id}"))
            .or_insert_with(|| key.to_owned());
        ensure!(known == key, "{UNAVAILABLE}");
    }
    Ok(pairs)
}

#[derive(Clone, PartialEq, Eq)]
struct HostId {
    generation: u64,
    alias: String,
    login_key: String,
}
trait Native: Send + Sync {
    fn current(&self) -> Result<HostId>;
    fn replace(&self, pairs: &Pairs) -> Result<()>;
    fn input_granted(&self, host: &HostId, wire: &str, native_key: &str) -> bool;

}
impl Native for CrossDeskWindowsHost {
    fn current(&self) -> Result<HostId> {
        let i = self.verified_original_identity()?.context(UNAVAILABLE)?;
        Ok(HostId {
            generation: i.wss_generation,
            alias: i.signal_device_id,
            login_key: i.signal_login_public_key,
        })
    }
    fn replace(&self, rows: &Pairs) -> Result<()> {
        let v = rows
            .iter()
            .map(|(k, v)| (k.as_str(), v.as_str()))
            .collect::<Vec<_>>();
        self.replace_current_native_pairs(&v)
    }
    fn input_granted(&self, host: &HostId, wire: &str, native_key: &str) -> bool {
        self.current_input_granted(host.generation, wire, native_key)
    }

}

trait Bridge: Send + Sync {
    fn post(
        &self,
        path: Route,
        scope: Option<(&str, &str)>,
        data: Value,
    ) -> impl std::future::Future<Output = Result<Value>> + Send;
}
struct Loopback {
    client: reqwest::Client,
    port: u16,
    bearer: String,
    proof: String,
}
fn loopback_client() -> Result<reqwest::Client> {
    // Iroh compiles reqwest without process-global crypto provider selection.
    // This never trusts an external root or follows a redirect off loopback.
    let tls = rustls::ClientConfig::builder_with_provider(Arc::new(
        rustls::crypto::ring::default_provider(),
    ))
    .with_safe_default_protocol_versions()?
    .with_root_certificates(rustls::RootCertStore::empty())
    .with_no_client_auth();
    reqwest::Client::builder()
        .tls_backend_preconfigured(tls)
        .http1_only()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(Duration::from_secs(2))
        .build()
        .map_err(|_| anyhow::anyhow!(UNAVAILABLE))
}
impl Bridge for Loopback {
    async fn post(&self, route: Route, scope: Option<(&str, &str)>, body: Value) -> Result<Value> {
        ensure!(route.private() == scope.is_none(), "{UNAVAILABLE}");
        let mut req = self
            .client
            .post(format!(
                "http://127.0.0.1:{}/api/core/native-remote-desktop/{}",
                self.port,
                route.path()
            ))
            .header("Content-Type", "application/json")
            .header("X-Sunday-Remote-Bridge", &self.proof);
        if !self.bearer.is_empty() {
            req = req.bearer_auth(&self.bearer);
        }
        if let Some((peer, session)) = scope {
            req = req
                .header("X-Sunday-Remote-Peer", peer)
                .header("X-Sunday-Remote-Session", session);
        }
        let mut res = req
            .body(serde_json::to_vec(&body)?)
            .send()
            .await
            .map_err(|_| anyhow::anyhow!(UNAVAILABLE))?;
        ensure!(
            res.status() == 200 && res.content_length().unwrap_or(0) <= MAX_REPLY as u64,
            "{UNAVAILABLE}"
        );
        let mut bytes = Vec::new();
        while let Some(part) = res
            .chunk()
            .await
            .map_err(|_| anyhow::anyhow!(UNAVAILABLE))?
        {
            ensure!(part.len() <= MAX_REPLY - bytes.len(), "{UNAVAILABLE}");
            bytes.extend_from_slice(&part);
        }
        serde_json::from_slice(&bytes).map_err(|_| anyhow::anyhow!(UNAVAILABLE))
    }
}

struct BoundScope {
    lease: String,
    wire: String,
    native_key: String,
    // Same already-committed scope; internal serve_peer link provenance
    // makes a parallel connection for the same paired peer ineligible.
    recovery_link: Option<(u64, ControlWakeScope)>,
}

#[derive(Default)]
struct State {
    closed: bool,
    deadline: Option<Instant>,
    current: Option<HostId>,
    rows: Pairs,
    // One current Sunday session per authenticated peer. These are local
    // bindings from successful DLL+Core commits, not imported from stdin.
    scopes: BTreeMap<String, BoundScope>,
}
struct Broker<N, B> {
    native: N,
    core: B,
    state: Mutex<State>,
    serial: tokio::sync::Mutex<()>,
}
impl<N: Native, B: Bridge> Broker<N, B> {
    fn clear(&self, s: &mut State) {
        let _ = self.native.replace(&Pairs::new());
        s.rows.clear();
        s.scopes.clear();
        s.deadline = None;
    }
    fn close(&self) {
        let mut s = self.state.lock().unwrap_or_else(|e| e.into_inner());
        s.closed = true;
        self.clear(&mut s);
    }
    fn expire(&self, now: Instant) {
        let mut s = self.state.lock().unwrap_or_else(|e| e.into_inner());
        if s.deadline.is_some_and(|d| d <= now) {
            self.clear(&mut s);
        }
    }
    fn identify(&self) -> Result<HostId> {
        let mut s = self.state.lock().unwrap_or_else(|e| e.into_inner());
        ensure!(!s.closed, "{UNAVAILABLE}");
        let actual = self.native.current();
        if actual.as_ref().ok() != s.current.as_ref() {
            self.clear(&mut s);
            s.current = actual.as_ref().ok().cloned();
        }
        actual.map_err(|_| anyhow::anyhow!(UNAVAILABLE))
    }
    fn apply(
        &self,
        host: &HostId,
        mut rows: Pairs,
        at: Instant,
        required: Option<(&str, &str)>,
    ) -> Result<()> {
        let mut s = self.state.lock().unwrap_or_else(|e| e.into_inner());
        let now = Instant::now();
        if s.closed || self.native.current().as_ref().ok() != Some(host) || at + WATCHDOG <= now {
            self.clear(&mut s);
            anyhow::bail!("{UNAVAILABLE}");
        }
        if s.deadline.is_some_and(|d| d <= now) {
            self.clear(&mut s);
        }
        // A global Core snapshot is not itself sufficient to *create* a
        // binding: restrict it to locally observed same-generation bind RPCs.
        let required = required.map(|(id, key)| (format!("C-{id}"), key));
        rows.retain(|wire, key| {
            required
                .as_ref()
                .is_some_and(|(w, k)| w == wire && *k == key)
                || s.scopes.values().any(|scope| &scope.wire == wire && &scope.native_key == key)
        });
        s.scopes
            .retain(|_, scope| rows.get(&scope.wire) == Some(&scope.native_key));
        if s.rows != rows {
            if self.native.replace(&rows).is_err() {
                self.clear(&mut s);
                anyhow::bail!("{UNAVAILABLE}");
            }
            s.rows = rows;
        }
        s.deadline = (!s.rows.is_empty()).then_some(at + WATCHDOG);
        Ok(())
    }
    async fn snapshot(&self, host: &HostId, required: Option<(&str, &str)>) -> Result<()> {
        let at = Instant::now();
        let result = self
            .core
            .post(Route::Pairs, None, json!({}))
            .await
            .and_then(|v| pairs(&v));
        let rows = match result {
            Ok(v) => v,
            Err(_) => {
                self.clear(&mut self.state.lock().unwrap_or_else(|e| e.into_inner()));
                anyhow::bail!("{UNAVAILABLE}");
            }
        };
        let present =
            required.is_none_or(|(id, key)| rows.get(&format!("C-{id}")).is_some_and(|v| v == key));
        self.apply(host, rows, at, required)?;
        ensure!(present, "{UNAVAILABLE}");
        Ok(())
    }
    async fn tick(&self) {
        let _serial = self.serial.lock().await;
        if !self
            .state
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .rows
            .is_empty()
        {
            if let Ok(id) = self.identify() {
                let _ = self.snapshot(&id, None).await;
            }
        }
    }
    fn local_input_binding(
        &self, host: &HostId, peer: &str, session: &str, exact_link: Option<u64>,
    ) -> Option<(String, String)> {
        let state = self.state.lock().ok()?;
        if state.closed || state.current.as_ref() != Some(host) ||
            !state.deadline.is_some_and(|d| d > Instant::now()) {
            return None;
        }
        let scope = state.scopes.get(peer)?;
        if scope.lease != session || state.rows.get(&scope.wire) != Some(&scope.native_key)
            || exact_link.is_some_and(|link| scope.recovery_link.as_ref().map(|(orig, _)| *orig) != Some(link))
        {
            return None;
        }
        Some((scope.wire.clone(), scope.native_key.clone()))
    }
    async fn read_original_input_proof(
        &self, peer: &str, session: &str, exact_link: Option<u64>,
    ) -> Result<bool> {
        let host = self.identify()?;
        let Some((wire, key)) = self.local_input_binding(&host, peer, session, exact_link) else {
            return Ok(false);
        };
        let scope = Some((peer, session));
        let before = self.core.post(Route::InputScope, scope, json!({})).await?;
        let id = field(&before, "controllerId")?;
        ensure!(
            exact(&before, &["generation", "controllerId", "nativeTrustPublicKey"])
                && hex(field(&before, "generation")?, 32)
                && controller(id) && wire == format!("C-{id}")
                && field(&before, "nativeTrustPublicKey")? == key,
            "{UNAVAILABLE}"
        );
        if !self.native.input_granted(&host, &wire, &key) {
            return Ok(false);
        }
        // Catch Core stop or replacement while crossing the native ABI. A
        // read never touches, renews or widens either original permission.
        let after = self.core.post(Route::InputScope, scope, json!({})).await?;
        Ok(before == after && self.identify()? == host &&
            self.local_input_binding(&host, peer, session, exact_link).is_some_and(|(a, b)| a == wire && b == key) &&
            self.native.input_granted(&host, &wire, &key))
    }
    // Read-only: do not call identify(), refresh the owner or create any
    // command. Native current is the same in-memory original identity read
    // used by the broker. A contended state lock is an optional-probe miss.
    fn current_control_recovery_scope(&self, peer: &str, link_id: u64) -> Option<ControlWakeScope> {
        let s = self.state.try_lock().ok()?;
        self.control_recovery_in_state(&s, peer, link_id).cloned()
    }

    fn control_recovery_in_state<'a>(&self, s: &'a State, peer: &str, link_id: u64) -> Option<&'a ControlWakeScope> {
        if s.closed || !s.deadline.is_some_and(|d| d > Instant::now()) {
            return None;
        }
        let scope = s.scopes.get(peer)?;
        let (original_link, epoch) = scope.recovery_link.as_ref()?;
        if *original_link != link_id || s.rows.get(&scope.wire) != Some(&scope.native_key) {
            return None;
        }
        let current = s.current.as_ref()?;
        if self.native.current().ok().as_ref() != Some(current)
            || !s.deadline.is_some_and(|d| d > Instant::now())
        {
            return None;
        }
        Some(epoch)
    }

    fn with_control_recovery_scope(
        &self, peer: &str, link_id: u64, epoch: &ControlWakeScope, apply: &mut dyn FnMut(),
    ) {
        let Ok(state) = self.state.try_lock() else { return };
        if self.control_recovery_in_state(&state, peer, link_id) == Some(epoch) {
            // Pin the original bound owner state for this immediate, no-await
            // transport hint. This callback does not enter any owner RPC.
            apply();
        }
    }

    #[cfg(test)]
    async fn rpc(&self, trusted: bool, peer: &str, method: &str, v: &Value) -> Result<Value> {
        self.rpc_on_link(trusted, None, peer, method, v).await
    }

    #[cfg(test)]
    async fn rpc_on_link(
        &self, trusted: bool, source_link: Option<u64>, peer: &str, method: &str, v: &Value,
    ) -> Result<Value> {
        self.rpc_with_deployment(trusted, source_link, peer, method, v, SignalDeployment::Private).await
    }

    async fn rpc_with_deployment(
        &self,
        trusted: bool,
        source_link: Option<u64>,
        peer: &str,
        method: &str,
        v: &Value,
        deployment: SignalDeployment,
    ) -> Result<Value> {
        ensure!(
            trusted && hex(peer, 64),
            "Current paired controller required"
        );
        let (op, session, body) = decode(method, v)?;
        let official = deployment == SignalDeployment::OfficialApproved;
        ensure!(
            op == Route::InputScope || official == matches!(op, Route::ManagedTarget | Route::ManagedBind),
            "{UNAVAILABLE}"
        );
        let exact_link = if official { Some(source_link.context(UNAVAILABLE)?) } else { None };
        if op == Route::InputScope {
            // Finish inside the Android 400 ms call, even while other owner
            // operations hold the serialized Core channel. A late reply is
            // never retained to authorize a later holder.
            let proof = tokio::time::timeout(INPUT_PROOF_BUDGET, async {
                let _serial = self.serial.lock().await;
                self.read_original_input_proof(peer, session, exact_link).await
            }).await;
            return Ok(json!({"granted": matches!(proof, Ok(Ok(true)))}));
        }
        let _serial = self.serial.lock().await;
        let host = self.identify()?;
        let scope = Some((peer, session));
        if matches!(op, Route::Intent | Route::Join) {
            self.snapshot(&host, None).await?;
            ensure!(
                self.state
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .scopes
                    .get(peer)
                    .is_some_and(|scope| scope.lease == session),
                "{UNAVAILABLE}"
            );
        }
        if matches!(op, Route::Enroll | Route::ManagedTarget) {
            // Native C ABI only returns this identity in verified original-WSS state.
            ensure!(!official || controller(&host.alias), "{UNAVAILABLE}");
            let reply = self
                .core
                .post(
                    Route::Host,
                    None,
                    json!({"hostAlias":host.alias,"hostLoginPublicKey":host.login_key}),
                )
                .await?;
            ensure!(ack(&reply), "{UNAVAILABLE}");
        }
        let answer = self.core.post(op, scope, body).await?;
        ensure!(self.identify()? == host, "{UNAVAILABLE}");
        match op {
            Route::Enroll => {
                ensure!(
                    exact(
                        &answer,
                        &[
                            "realm",
                            "port",
                            "registeredControllerId",
                            "registeredWssPublicKey",
                            "transmissionId"
                        ]
                    ) && controller(field(&answer, "registeredControllerId")?)
                        && answer["registeredWssPublicKey"] == v["loginPublicKey"]
                        && answer["transmissionId"] == host.alias
                        && answer["port"]
                            .as_u64()
                            .is_some_and(|p| (1..=65535).contains(&p))
                        && field(&answer, "realm")?.len() <= 253
                        && !field(&answer, "realm")?.is_empty()
                        && field(&answer, "realm")?
                            .bytes()
                            .all(|b| b.is_ascii_alphanumeric() || b".-:".contains(&b)),
                    "{UNAVAILABLE}"
                );
                Ok(answer)
            }
            Route::ManagedTarget => {
                ensure!(
                    exact(&answer, &["realm", "port", "transmissionId"])
                        && answer["realm"] == OFFICIAL_SIGNAL_HOST
                        && answer["port"] == OFFICIAL_SIGNAL_PORT
                        && answer["transmissionId"] == host.alias,
                    "{UNAVAILABLE}"
                );
                Ok(answer)
            }
            Route::Bind | Route::ManagedBind => {
                ensure!(
                    exact(
                        &answer,
                        &["accepted", "controllerId", "nativeTrustPublicKey"]
                    ) && answer["accepted"] == true
                        && answer["nativeTrustPublicKey"] == v["nativeTrustPublicKey"],
                    "{UNAVAILABLE}"
                );
                let id = field(&answer, "controllerId")?;
                let key = field(v, "nativeTrustPublicKey")?;
                ensure!(
                    controller(id) && (!official || v["controllerId"] == id),
                    "{UNAVAILABLE}"
                );
                self.snapshot(&host, Some((id, key))).await?;
                let reply = self
                    .core
                    .post(
                        Route::Bound,
                        None,
                        json!({"peer":peer,"sessionId":session,
                                          "controllerId":id,"nativeTrustPublicKey":key}),
                    )
                    .await;
                if !reply.as_ref().is_ok_and(ack) || self.identify()? != host {
                    let _ = self.snapshot(&host, None).await;
                    anyhow::bail!("{UNAVAILABLE}");
                }
                let mut state = self.state.lock().unwrap_or_else(|e| e.into_inner());
                let wire = format!("C-{id}");
                ensure!(
                    !state.closed
                        && state.rows.get(&wire).is_some_and(|k| k == key)
                        && state.deadline.is_some_and(|d| d > Instant::now()),
                    "{UNAVAILABLE}"
                );
                let recovery_link = source_link.map(|id| {
                    let current = state.scopes.get(peer).and_then(|scope| {
                        let (existing_id, epoch) = scope.recovery_link.as_ref()?;
                        (scope.lease == session
                            && scope.wire == wire
                            && scope.native_key == key
                            && *existing_id == id)
                            .then(|| epoch.clone())
                    });
                    (id, current.unwrap_or_else(ControlWakeScope::new))
                });
                state.scopes.insert(peer.to_owned(), BoundScope {
                    lease: session.to_owned(), wire, native_key: key.to_owned(), recovery_link,
                });
                Ok(json!({"accepted":true}))
            }
            Route::InputScope => unreachable!("scope read handled above"),
            Route::Intent => {
                ensure!(
                    exact(&answer, &["intentHandle"]) && hex(field(&answer, "intentHandle")?, 32),
                    "{UNAVAILABLE}"
                );
                Ok(answer)
            }
            Route::Join => {
                ensure!(ack(&answer), "{UNAVAILABLE}");
                Ok(json!({"accepted":true}))
            }
            _ => anyhow::bail!("{INVALID}"),
        }
    }
}

pub(super) struct WindowsBroker(
    Broker<CrossDeskWindowsHost, Loopback>, Option<SignalTunnel>, SignalDeployment,
);
impl WindowsBroker {
    pub(super) fn start(
        native: CrossDeskWindowsHost,
        port: u16,
        bearer: &str,
        proof: String,
        tunnel: Option<SignalTunnel>,
        deployment: SignalDeployment,
    ) -> Result<Arc<Self>> {
        ensure!(port != 0 && !proof.is_empty()
            && (deployment != SignalDeployment::OfficialApproved || tunnel.is_none()), "{UNAVAILABLE}");
        let core = Loopback {
            client: loopback_client()?,
            port,
            bearer: bearer.into(),
            proof,
        };
        let this = Arc::new(Self(Broker {
            native,
            core,
            state: Mutex::default(),
            serial: tokio::sync::Mutex::new(()),
        }, tunnel, deployment));
        let polling = Arc::downgrade(&this);
        tokio::spawn(async move {
            let mut timer = tokio::time::interval(Duration::from_secs(1));
            timer.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
            loop {
                timer.tick().await;
                let Some(owner) = polling.upgrade() else {
                    break;
                };
                owner.0.tick().await;
            }
        });
        let watching = Arc::downgrade(&this);
        tokio::spawn(async move {
            let mut timer = tokio::time::interval(Duration::from_millis(250));
            timer.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
            loop {
                timer.tick().await;
                let Some(owner) = watching.upgrade() else {
                    break;
                };
                owner.0.expire(Instant::now());
            }
        });
        Ok(this)
    }
    pub(super) fn close(&self) {
        self.0.close();
    }
    // Only the private desktop-child stdin reader may call this; never pass
    // any wire identifiers into password setup or route it through RPC.
    pub(super) fn reply_to_local_password_setup(&self, request: u64, action: super::LocalPasswordAction) {
        use super::LocalPasswordAction as A;
        use sunday_p2p::crossdesk_windows::LocalPasswordViewRequest as V;
        use std::io::Write as _;
        use sunday_p2p::crossdesk_windows::LocalPasswordSetupState as S;
        let native = &self.0.native;
        let official = self.2 == SignalDeployment::OfficialApproved;
        let view_supported = official && native.supports_local_password_view();
        if action == A::View {
            // Serialize admission against owner shutdown; dialog runs on the original native owner.
            // There is deliberately no getter for password bytes in this IPC.
            let owner = self.0.state.lock().ok();
            let status = if !view_supported || owner.as_ref().is_none_or(|s| s.closed) { "unavailable" }
            else {
                match native.request_local_password_view() {
                    V::Queued => "waiting", V::Busy => "busy", V::Unavailable => "unavailable",
                }
            };
            drop(owner);
            let mut out = std::io::stdout().lock();
            let _ = writeln!(out, "CROSSDESK-PASSWORD-V1 {request} {view_supported} {status}");
            let _ = out.flush();
            return;
        }
        let supported = official && native.supports_local_password_setup();
        let status = if !supported {
            "unavailable"
        } else {
            let native = &self.0.native;
            let state = self.0.state.lock().ok();
            if state.as_ref().is_none_or(|state| state.closed) {
                "unavailable"
            } else if action == A::Open {
                match native.local_password_setup_state() {
                    Ok(S::Waiting) => "busy",
                    Ok(S::Unavailable) | Err(_) => "unavailable",
                    Ok(_) => if native.request_local_password_setup().is_ok() { "waiting" } else { "busy" },
                }
            } else {
                match native.local_password_setup_state() {
                    Ok(S::Idle) => "idle",
                    Ok(S::Waiting) => "waiting",
                    Ok(S::Confirmed) => "confirmed",
                    Ok(S::Rejected) => "rejected",
                    Ok(S::Unknown) => "unknown",
                    Ok(S::NotSubmitted) => "not-submitted",
                    Ok(S::Unavailable) | Err(_) => "unavailable",
                }
            }
        };
        // Fixed fields only, on the same inherited pipe. Hold the standard
        // output lock so no other status line can split this reply.
        let view_presence = if action == A::Read && view_supported {
            let owner = self.0.state.lock().ok();
            if owner.as_ref().is_some_and(|s| !s.closed) { native.local_password_available() } else { None }
        } else { None };
        let mut out = std::io::stdout().lock();
        if action == A::Read {
            // New parents take this first; old parents ignore extended replies and accept the original below.
            let presence = match view_presence { Some(true) => "true", Some(false) => "false", None => "unknown" };
            let _ = writeln!(out, "CROSSDESK-PASSWORD-V1 {request} {supported} {status} {view_supported} {presence}");
        }
        let _ = writeln!(out, "CROSSDESK-PASSWORD-V1 {request} {supported} {status}");
        let _ = out.flush();
    }
    pub(super) fn signal_port(&self) -> Option<u16> { self.1.as_ref().map(|t| t.port) }
    pub(super) fn permits_signal(&self, peer: &str, session: &str) -> bool {
        let state = self.0.state.lock().unwrap_or_else(|e| e.into_inner());
        !state.closed && state.deadline.is_some_and(|d| d > Instant::now()) &&
            state.scopes.get(peer).is_some_and(|scope| scope.lease == session)
    }
    pub(super) fn control_relay_owner(self: &Arc<Self>, peer: String, link_id: u64) -> Arc<dyn ControlRelayOwner> {
        Arc::new(WindowsControlRelayOwner { owner: Arc::clone(self), peer, link_id })
    }
    pub(super) async fn rpc(
        &self,
        trusted: bool,
        link_id: u64,
        peer: &str,
        method: &str,
        v: &Value,
    ) -> Result<Value> {
        let mut answer = self.0
            .rpc_with_deployment(trusted, Some(link_id), peer, method, v, self.2)
            .await
            .map_err(|_| anyhow::anyhow!(UNAVAILABLE))?;
        if method == "crossdesk/native-enroll" {
            if let Some(tunnel) = &self.1 {
                // user:“其余依旧使用 sunday 本身”+(证书只通过本次原生配对授权回给手机)。
                answer["localSignalCertificate"] = json!(tunnel.certificate);
            }
        }
        Ok(answer)
    }
}


struct WindowsControlRelayOwner {
    owner: Arc<WindowsBroker>,
    peer: String,
    link_id: u64,
}

impl ControlRelayOwner for WindowsControlRelayOwner {
    fn capture_current_scope(&self) -> Option<ControlWakeScope> {
        self.owner.0.current_control_recovery_scope(&self.peer, self.link_id)
    }
    fn with_same_scope(&self, expected: &ControlWakeScope, schedule: &mut dyn FnMut()) {
        self.owner.0.with_control_recovery_scope(&self.peer, self.link_id, expected, schedule);
    }
}
