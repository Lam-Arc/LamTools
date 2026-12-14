//! MiniRTC's metadata-only Core grant, not another media transport.
//! Activated by the single media entrance only after the native bridge is
//! verified. Existing encoded requests share the exact same slot and trust.

use super::{ActiveGuard, ActiveViewer, CoreMedia, MediaOpening, MediaSlots, SyncMutex, OPEN};
use anyhow::{anyhow, ensure, Result};
use reqwest::{header::CONTENT_TYPE, Method};
use serde::{de::DeserializeOwned, Deserialize};
use std::{sync::Arc, time::{Duration, Instant}};
use sunday_p2p::{
    iroh::endpoint::Connection,
    minirtc_control::{selected_lan, DirectPath, RtcTransport},
    minirtc_presentation::{LivePresentationScope, PresentationApproval, PresentationMode, PresentationNonce},
    native_media_wire::MediaId,
    trust::TrustStore,
};
use tokio::time::timeout;

const JSON_LIMIT: usize = 512;
const MANAGED_WITNESS_AGE: Duration = Duration::from_millis(500);
const MANAGED_FIRST_WITNESS: Duration = Duration::from_millis(1200);

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
#[allow(dead_code)] // exposed to the single product backend after native link verification
pub(super) struct NativeCaptureSelection {
    generation: String,
    pub monitor: Option<i32>,
    pub preset: String,
    pub fps: u32,
    pub target_bitrate_bps: Option<u32>,
    pub capture_monitor: Option<NativeMonitor>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub(super) struct NativeMonitor {
    pub device: String, pub left: i32, pub top: i32,
    pub width: u32, pub height: u32, pub video_width: u32, pub video_height: u32,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Current {
    current: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Retired {
    retired: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RtcChallenge {
    challenge: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct RtcReady {
    ready: bool,
    input_generation: Option<String>,
    #[serde(default)]
    view_generation: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RtcRenewed {
    renewed: bool,
}

impl CoreMedia {
    async fn native_json<B: DeserializeOwned>(
        &self,
        verb: &str,
        peer: &str,
        session: &MediaId,
        generation: Option<&MediaId>,
    ) -> Result<B> {
        self.native_body(verb, peer, session, generation.map(|generation| {
            serde_json::json!({"generation": generation.as_str()})
        })).await
    }

    async fn native_body<B: DeserializeOwned>(
        &self,
        verb: &str,
        peer: &str,
        session: &MediaId,
        body: Option<serde_json::Value>,
    ) -> Result<B> {
        timeout(OPEN, async {
            let mut call = self.request(Method::POST, verb, peer, session);
            if let Some(body) = body {
                call = call
                    .header(CONTENT_TYPE, "application/json")
                    .body(serde_json::to_vec(&body)?);
            }
            let mut reply = call.send().await?;
            ensure!(
                reply.status().as_u16() == 200,
                "Core declined MiniRTC reservation"
            );
            ensure!(
                reply
                    .headers()
                    .get(CONTENT_TYPE)
                    .and_then(|it| it.to_str().ok())
                    == Some("application/json"),
                "invalid native reservation media type",
            );
            let mut body = Vec::new();
            while let Some(chunk) = reply.chunk().await? {
                ensure!(
                    body.len() + chunk.len() <= JSON_LIMIT,
                    "oversized MiniRTC reservation response"
                );
                body.extend_from_slice(&chunk);
            }
            Ok(serde_json::from_slice(&body)?)
        })
        .await?
    }

    async fn retire_native(
        &self,
        peer: &str,
        session: &MediaId,
        generation: &MediaId,
    ) -> Result<bool> {
        Ok(self
            .native_json::<Retired>("rtc-retire", peer, session, Some(generation))
            .await?
            .retired)
    }
}

/// Kept with the installed SDK backend, holding the existing Iroh media slot.
/// Close consumes the authority; delayed Drop cleanup only retires its own
/// generation. It never mints a paint receipt or extends the underlying grant.
#[allow(dead_code)]
pub(super) struct NativeReservation {
    active: ActiveGuard,
    trust: Arc<SyncMutex<TrustStore>>,
    core: CoreMedia,
    generation: MediaId,
    pub selection: NativeCaptureSelection,
    retired: bool,
}

#[allow(dead_code)]
impl MediaSlots {
    /// Protocol handlers must authenticate the request on the pinned Iroh
    /// connection first and acquire open_as(). No endpoint or UI is added here.
    pub(super) async fn bind_native(
        mut opening: MediaOpening<'_>,
        core: CoreMedia,
        link: &Connection,
    ) -> Result<NativeReservation> {
        ensure!(
            opening.matches_transport(link),
            "media connection differs from opening"
        );
        ensure!(
            opening.still_authorized()?,
            "MiniRTC media grant was revoked"
        );
        let selection: NativeCaptureSelection = core
            .native_json("rtc-reserve", &opening.peer, &opening.session, None)
            .await?;
        let generation = MediaId::parse(&selection.generation)?;
        let result: Result<ActiveGuard> = (|| {
            ensure!(
                opening.still_authorized()?,
                "MiniRTC media grant was revoked"
            );
            ensure!(
                matches!(selection.fps, 15 | 30 | 60),
                "invalid host media frame rate"
            );
            opening.install(link)
        })();
        let active = match result {
            Ok(active) => active,
            Err(error) => {
                let _ = core
                    .retire_native(&opening.peer, &opening.session, &generation)
                    .await;
                return Err(error);
            }
        };
        Ok(NativeReservation {
            active,
            trust: Arc::new(SyncMutex::new(opening.finish())),
            core,
            generation,
            selection,
            retired: false,
        })
    }
}

#[allow(dead_code)]
impl NativeReservation {
    pub(super) fn generation(&self) -> &MediaId {
        &self.generation
    }

    fn is_installed(&self) -> bool {
        self.active.state.lock().ok().is_some_and(|guard| {
            guard
                .as_ref()
                .is_some_and(|active| Arc::ptr_eq(active, &self.active.viewer))
        }) && self.active.viewer.link.close_reason().is_none()
    }

    pub(super) async fn still_current(&mut self) -> Result<bool> {
        let viewer = &self.active.viewer;
        if self.retired || !self.is_installed() || !current_trust(&self.trust, &viewer.peer)? {
            return Ok(false);
        }
        let status: Current = self
            .core
            .native_json(
                "rtc-current",
                &viewer.peer,
                &viewer.session,
                Some(&self.generation),
            )
            .await?;
        Ok(status.current && self.is_installed() && current_trust(&self.trust, &viewer.peer)?)
    }

    pub(super) fn bind_presentation(
        &self,
        accepted_link: &Connection,
        transport: &RtcTransport,
    ) -> Result<(LivePresentationScope, NativePresentationAuthority, Option<ManagedPresentationObservation>)> {
        let viewer = &self.active.viewer;
        ensure!(
            !self.retired && self.is_installed()
                && viewer.link.stable_id() == accepted_link.stable_id()
                && viewer.peer == accepted_link.remote_id().to_string()
                && transport.owns_connection(accepted_link),
            "RTC presentation is outside the installed media lease"
        );
        let (path, managed) = if transport.is_managed() {
            let verified = ManagedPresentationObservation {
                connection: accepted_link.clone(),
                observed: Arc::new(SyncMutex::new(None)),
            };
            verified.observe(transport);
            (PresentationRoute::Managed(verified.clone()), Some(verified))
        } else {
            (PresentationRoute::HostOnly(selected_lan(accepted_link)
                .ok_or_else(|| anyhow!("RTC presentation route unavailable"))?), None)
        };
        let scope = LivePresentationScope::from_selected(
            accepted_link.clone(), accepted_link.remote_id(), viewer.session.clone(),
            self.generation.clone(),
        )?;
        Ok((scope, NativePresentationAuthority {
            active: Arc::clone(&self.active.state),
            viewer: Arc::clone(viewer),
            trust: Arc::clone(&self.trust),
            core: self.core.clone(),
            generation: self.generation.clone(),
            path,
        }, managed))
    }

    pub(super) async fn retire(mut self) -> Result<bool> {
        let viewer = &self.active.viewer;
        let ended = self
            .core
            .retire_native(&viewer.peer, &viewer.session, &self.generation)
            .await?;
        self.retired = true;
        Ok(ended)
    }
}

fn current_trust(trust: &SyncMutex<TrustStore>, peer: &str) -> Result<bool> {
    let mut trust = trust.lock().map_err(|_| anyhow!("RTC pairing state unavailable"))?;
    trust.reload_if_stale()?;
    Ok(trust.allows_remote_control(peer))
}

/// Short-lived view of the same installed ActiveGuard, not another owner.
/// This cannot keep/reinstall an old lease. Core independently checks the
/// exact broker, peer, session, generation, desktop and nonce under its lock.
#[derive(Clone)]
pub(super) struct NativePresentationAuthority {
    active: Arc<SyncMutex<Option<Arc<ActiveViewer>>>>,
    viewer: Arc<ActiveViewer>,
    trust: Arc<SyncMutex<TrustStore>>,
    core: CoreMedia,
    generation: MediaId,
    path: PresentationRoute,
}

#[derive(Clone)]
enum PresentationRoute {
    HostOnly(DirectPath),
    Managed(ManagedPresentationObservation),
}

/// A short-lived host-local snapshot ONLY updated by the owning SDK
/// transport. CLI/profile/remote address declarations cannot make it valid.
#[derive(Clone)]
pub(super) struct ManagedPresentationObservation {
    connection: Connection,
    observed: Arc<SyncMutex<Option<Instant>>>,
}

impl ManagedPresentationObservation {
    pub(super) fn observe(&self, transport: &RtcTransport) -> bool {
        let secure = transport.is_managed()
            && transport.owns_connection(&self.connection)
            && transport.managed_secure_media().is_some();
        let Ok(mut current) = self.observed.lock() else { return false; };
        *current = secure.then(Instant::now);
        secure
    }

    fn live(&self) -> bool {
        self.connection.close_reason().is_none()
            && self.observed.lock().is_ok_and(|current| {
                current.is_some_and(|observed| observed.elapsed() <= MANAGED_WITNESS_AGE)
            })
    }
}

impl NativePresentationAuthority {
    fn ensure_lease(&self) -> Result<()> {
        let installed = self.active.lock().ok().is_some_and(|active| {
            active.as_ref().is_some_and(|current| Arc::ptr_eq(current, &self.viewer))
        });
        ensure!(
            installed && self.viewer.link.close_reason().is_none()
                && current_trust(&self.trust, &self.viewer.peer)?,
            "RTC presentation grant is not current"
        );
        Ok(())
    }

    fn current_path(&self) -> bool {
        match &self.path {
            PresentationRoute::HostOnly(path) => selected_lan(&self.viewer.link) == Some(*path),
            PresentationRoute::Managed(observation) => observation.live(),
        }
    }

    fn ensure_current(&self) -> Result<()> {
        self.ensure_lease()?;
        ensure!(self.current_path(), "RTC presentation media security is not current");
        Ok(())
    }

    async fn await_current_for_first_challenge(&self) -> Result<()> {
        let start = Instant::now();
        loop {
            self.ensure_lease()?;
            if self.current_path() { return Ok(()); }
            ensure!(matches!(&self.path, PresentationRoute::Managed(_))
                && start.elapsed() < MANAGED_FIRST_WITNESS,
                "RTC presentation media security unavailable");
            tokio::time::sleep(Duration::from_millis(25)).await;
        }
    }

    pub(super) async fn mint(&self, mode: Option<PresentationMode>) -> Result<PresentationNonce> {
        self.await_current_for_first_challenge().await?;
        let mut body = serde_json::json!({"generation": self.generation.as_str()});
        if let Some(mode) = mode { body["presentationMode"] = mode.as_str().into(); }
        let reply: RtcChallenge = self.core.native_body(
            "rtc-present-challenge", &self.viewer.peer, &self.viewer.session, Some(body),
        ).await?;
        self.ensure_current()?;
        read_nonce(&reply.challenge)
    }

    pub(super) async fn presented(
        &self, mode: Option<PresentationMode>, nonce: PresentationNonce,
    ) -> Result<PresentationApproval> {
        self.ensure_current()?;
        let mut output = String::with_capacity(32);
        use std::fmt::Write as _;
        for byte in nonce.bytes() { write!(&mut output, "{byte:02x}")?; }
        let mut body = serde_json::json!({"generation": self.generation.as_str(), "challenge": output});
        if let Some(mode) = mode { body["presentationMode"] = mode.as_str().into(); }
        let reply: RtcReady = self.core.native_body(
            "rtc-present", &self.viewer.peer, &self.viewer.session, Some(body),
        ).await?;
        self.ensure_current()?;
        let input = reply.input_generation.as_deref().map(MediaId::parse).transpose()?;
        let view = reply.view_generation.as_deref().map(MediaId::parse).transpose()?;
        ensure!(
            reply.ready && (mode.is_some() == view.is_some())
                && ((mode != Some(PresentationMode::View)) == input.is_some())
                && input.as_ref() != Some(&self.generation) && view.as_ref() != Some(&self.generation)
                && (input.is_none() || input != view),
            "RTC Core presentation approval changed scope"
        );
        Ok(PresentationApproval { view, input })
    }

    pub(super) async fn renew_presented(&self, view: MediaId, sequence: u64) -> Result<()> {
        self.ensure_current()?;
        let body = serde_json::json!({
            "generation": self.generation.as_str(), "viewGeneration": view.as_str(),
            "presentSeq": sequence,
        });
        let reply: RtcRenewed = self.core.native_body(
            "rtc-heartbeat", &self.viewer.peer, &self.viewer.session, Some(body),
        ).await?;
        self.ensure_current()?;
        ensure!(reply.renewed, "RTC viewing grant did not renew");
        Ok(())
    }
}

fn read_nonce(value: &str) -> Result<PresentationNonce> {
    ensure!(
        value.len() == 32
            && value.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)),
        "invalid RTC Core presentation challenge"
    );
    let mut raw = [0u8; 16];
    for (n, pair) in value.as_bytes().chunks_exact(2).enumerate() {
        raw[n] = u8::from_str_radix(std::str::from_utf8(pair)?, 16)?;
    }
    PresentationNonce::new(raw).ok_or_else(|| anyhow!("invalid RTC Core presentation challenge"))
}

#[cfg(test)]
mod presentation_tests {
    use super::*;

    #[test]
    fn core_nonce_must_be_nonzero_exact_hex() {
        assert_eq!(read_nonce(&"1a".repeat(16)).unwrap().bytes(), [0x1a; 16]);
        for invalid in ["00".repeat(16), "GG".repeat(16), "AA".repeat(16), "1".repeat(31), "é".repeat(16)] {
            assert!(read_nonce(&invalid).is_err());
        }
    }
}

impl Drop for NativeReservation {
    fn drop(&mut self) {
        if self.retired {
            return;
        }
        let Ok(runtime) = tokio::runtime::Handle::try_current() else {
            return;
        };
        let core = self.core.clone();
        let viewer = Arc::clone(&self.active.viewer);
        let generation = self.generation.clone();
        // Timeout in native_json bounds cleanup; no retry or separate endpoint.
        runtime.spawn(async move {
            let _ = core
                .retire_native(&viewer.peer, &viewer.session, &generation)
                .await;
        });
    }
}
