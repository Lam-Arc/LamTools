//! Windows composition of the existing paired-media opening, Core grant and
//! one verified MiniRTC SDK/capture owner. The staged delivery profile
//! uses managed ICE only when the paired hosts and provisioner are admitted.
use super::{native_reservation::NativeReservation, rtc_capture as capture, CoreMedia, MediaOpening, MediaSlots};
use anyhow::{anyhow, ensure, Result};
use std::{
    ffi::c_void,
    sync::{atomic::{AtomicBool, Ordering}, Arc},
    time::Duration,
};
use sunday_p2p::{
    iroh::{endpoint::Connection, EndpointId},
    minirtc_control::{selected_lan, RtcControl, RtcSignalTarget},
    minirtc_loader::ExactModule,
    minirtc_managed::{HostManagedIce, current_unix_s},
    minirtc_session::{DirectEvent, DirectOptions, SessionApi},
    native_media_wire::MediaRequest,
};
use tokio::{sync::OwnedSemaphorePermit, time::{interval, Instant, MissedTickBehavior}};

pub(crate) struct WindowsRtc {
    local: EndpointId,
    sdk: Arc<ExactModule>,
    session_api: Arc<SessionApi>,
    // Never in the ordinary candidate, and never selected from an RPC,
    // environment value, UI input or feature on the production binary.
    #[cfg(test)]
    owned_synthetic: Option<OwnedSynthetic>,
}

impl WindowsRtc {
    pub(super) fn load(local: EndpointId) -> Result<Self> {
        let sdk = ExactModule::beside_broker()?;
        let session_api = sdk.bind_session()?;
        Ok(Self {
            local, sdk, session_api,
            #[cfg(test)]
            owned_synthetic: None,
        })
    }
}

/// Explicit host deployment input, beside the trusted process image. Never
/// accepts a pathname from a request, reads remote URLs, or searches other
/// accounts/app settings. Deployment owns trust in this directory.
fn provision_locally() -> Result<Option<HostManagedIce>> {
    use std::io::Read;
    use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
    use std::path::{Component, Prefix};
    let exe = std::env::current_exe()?.canonicalize()?;
    ensure!(matches!(exe.components().next(), Some(Component::Prefix(p))
        if matches!(p.kind(), Prefix::Disk(_) | Prefix::VerbatimDisk(_))),
        "managed configuration requires a local deployment directory");
    let path = exe.parent().ok_or_else(|| anyhow!("native broker has no install directory"))?
        .join("sunday-managed-ice.local.json");
    const FILE_FLAG_OPEN_REPARSE_POINT: u32 = 0x0020_0000;
    const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
    let file = match std::fs::OpenOptions::new().read(true)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT).open(&path) {
        Ok(file) => file,
        Err(ref error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(error.into()),
    };
    let metadata = file.metadata()?;
    ensure!(metadata.is_file() && metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT == 0,
        "managed configuration is not a regular local deployment file");
    let mut bytes = Vec::new();
    file.take(66_001).read_to_end(&mut bytes)?;
    let result = current_unix_s()
        .and_then(|now| unsafe { HostManagedIce::from_deployment_config(&bytes, now) })
        .map(Some).map_err(|_| anyhow!("managed provision unavailable or expired"));
    bytes.fill(0);
    result
}

pub(super) async fn serve(
    rtc: Arc<WindowsRtc>, link: Connection, request: MediaRequest,
    opening: MediaOpening<'_>, core: CoreMedia, admission: Option<OwnedSemaphorePermit>,
) -> Result<()> {
    let managed = request.wants_managed_rtc();
    // One routing policy for this candidate generation. A managed launch
    // never falls back to the old HostOnly or H.264/SCV2 relay after rejection.
    if managed != rtc.session_api.managed_supported() {
        let _ = request.reject().await;
        return Err(anyhow!("approved managed RTC provisioning and selected profile do not match"));
    }
    // Fresh deployment material is read only for this admitted peer. No
    // background lookup or caching short-lived credentials after the session.
    let provisioner = if managed {
        match tokio::task::spawn_blocking(provision_locally).await {
            Ok(Ok(Some(value))) => Some(value),
            _ => {
                let _ = request.reject().await;
                return Err(anyhow!("approved managed RTC provisioning unavailable"));
            }
        }
    } else { None };
    if !managed {
        let until = Instant::now() + Duration::from_millis(900);
        while selected_lan(&link).is_none() {
            if Instant::now() >= until || link.close_reason().is_some() {
                let _ = request.reject().await;
                return Err(anyhow!("paired LAN route unavailable"));
            }
            tokio::time::sleep(Duration::from_millis(40)).await;
        }
    }
    let mut grant = match MediaSlots::bind_native(opening, core, &link).await {
        Ok(grant) => grant,
        Err(error) => {
            let _ = request.reject().await;
            return Err(error);
        }
    };
    let Some(bounds) = grant.selection.capture_monitor.as_ref() else {
        let _ = request.reject().await;
        let _ = grant.retire().await;
        return Err(anyhow!("current RTC capture monitor not verified"));
    };
    let monitor = capture::SelectedMonitor::new(&bounds.device, bounds.left, bounds.top, bounds.width, bounds.height);
    let monitor = match monitor {
        Ok(monitor) => monitor,
        Err(_) => {
            let _ = request.reject().await;
            let _ = grant.retire().await;
            return Err(anyhow!("current RTC capture geometry invalid"));
        }
    };
    let fps = grant.selection.fps;
    let (quality, degradation) = match grant.selection.preset.as_str() {
        "data" => (0, 0), "balanced" => (1, 2), "detail" => (2, 1),
        _ => {
            let _ = request.reject().await;
            let _ = grant.retire().await;
            return Err(anyhow!("current RTC media selection invalid"));
        }
    };
    let bitrate = grant.selection.target_bitrate_bps.unwrap_or(0);
    let options = DirectOptions {
        offerer: true, hardware: true, native_video: true,
        // The pinned SDK normalizes 15 to 60. Request 30 and explicitly pace
        // raw submission at the authorized 15 FPS when selected.
        frame_rate: fps.max(30), quality, degradation, desktop_mode: 0,
        direct_start_bitrate_bps: i32::try_from(bitrate).unwrap_or(0),
        disable_receiver_padding_probing: false,
    };
    let (out_w, out_h) = (bounds.video_width, bounds.video_height);
    let peer = link.remote_id().to_string();
    #[cfg(test)]
    if let Some(source) = rtc.owned_synthetic.as_ref() {
        if !source.owns_path(&link) || source.session != request.session ||
            (source.width, source.height, 30) != (out_w, out_h, fps)
        {
            let _ = request.reject().await;
            let _ = grant.retire().await;
            return Err(anyhow!("owned synthetic scope does not match approved Core video selection"));
        }
    }
    let runtime = tokio::runtime::Handle::current();
    tokio::task::spawn_blocking(move || runtime.block_on(async move {
        // All native capture and converter state, including its drop, is
        // confined to this single worker. The grant is still checked in Core.
        let result = async {
            let prepared = unsafe { capture::bind_packaged(rtc.sdk.clone(), false, out_w, out_h, fps) };
            let (cap_api, converter) = match prepared {
                Ok(value) => value,
                Err(_) => {
                    let _ = request.reject().await;
                    return Err(anyhow!("native capture components unavailable"));
                }
            };
            if !grant.still_current().await.unwrap_or(false) || link.close_reason().is_some()
                || (!managed && selected_lan(&link).is_none()) {
                let _ = request.reject().await;
                return Err(anyhow!("RTC grant changed before admission"));
            }
            // Authoritative Core lease and installed Iroh peer were just checked together.
            let control = if let Some(provisioner) = provisioner {
                let (signals, snapshot, turn) = request.begin_managed_rtc(
                    grant.generation(), rtc.local, &provisioner).await?;
                unsafe { RtcControl::start_managed_granted(
                    rtc.session_api.clone(), rtc.local, signals, options, snapshot, turn) }?
            } else {
                let signals = request.begin_rtc(grant.generation()).await?;
                unsafe { RtcControl::start_granted(rtc.session_api.clone(), rtc.local, signals, options) }?
            };
            drop(admission);
            run_sender(
                &mut grant, control, link, monitor, peer, cap_api, converter, fps,
                #[cfg(test)]
                rtc.owned_synthetic.clone(),
            ).await
        }.await;
        let _ = grant.retire().await;
        result
    })).await?
}

fn begin_presentation(
    grant: &NativeReservation,
    link: &Connection,
    transport: &sunday_p2p::minirtc_control::RtcTransport,
) -> Option<SenderPresentation> {
    let (scope, authority, managed) = grant.bind_presentation(link, transport).ok()?;
    let minted = authority.clone();
    let renewal = authority.clone();
    let connection = link.clone();
    let acknowledged = Arc::new(AtomicBool::new(false));
    let commit = Arc::clone(&acknowledged);
    let armed = Arc::clone(&acknowledged);
    let task = tokio::spawn(async move {
        let result = scope.accept_receipts(
            move |binding| async move { minted.mint(binding.mode).await },
            move |binding, nonce| async move {
                let control = authority.presented(binding.mode, nonce).await?;
                commit.store(true, Ordering::Release);
                Ok(control)
            },
            move |view, sequence| {
                let renewal = renewal.clone();
                async move { renewal.renew_presented(view, sequence).await }
            },
        ).await;
        // No/native-incompatible proof means view only, not a media restart.
        // If Core committed but sending Ready failed, retire THIS connection
        // through the ordinary owner's close path instead of leaving it armed.
        if result.is_err() && armed.load(Ordering::Acquire) {
            connection.close(0u8.into(), b"RTC presentation reply ended");
        }
        // SRP1 intentionally ends its short bidi after Ready; Android must
        // close that media on detachment. An SRP2 proof lane stays until
        // a cold Surface, rejection or close returns Err and retires this media.
    });
    Some(SenderPresentation { managed, acknowledged, task })
}

struct SenderPresentation {
    managed: Option<super::native_reservation::ManagedPresentationObservation>,
    acknowledged: Arc<AtomicBool>,
    task: tokio::task::JoinHandle<()>,
}

impl SenderPresentation {
    fn update(proof: Option<&Self>, transport: &sunday_p2p::minirtc_control::RtcTransport) -> Result<()> {
        if let Some(proof) = proof {
            if let Some(managed) = &proof.managed {
                let secure = managed.observe(transport);
                ensure!(secure || !proof.acknowledged.load(Ordering::Acquire),
                    "managed RTC media security ended after presentation");
            }
        }
        Ok(())
    }
}

impl Drop for SenderPresentation {
    fn drop(&mut self) { self.task.abort(); }
}

impl RtcSignalTarget for capture::WindowsCapture {
    fn signal(&mut self, data: &[u8]) -> Result<()> {
        self.signal(data).map_err(|_| anyhow!("capture owner rejected native signal"))
    }
    fn event(&mut self) -> Option<DirectEvent> { self.try_event() }
    fn signal_failed(&self) -> bool { self.signal_failed() }
}

async fn run_sender(
    grant: &mut NativeReservation, rtc: RtcControl, link: Connection, monitor: capture::SelectedMonitor,
    peer: String, cap_api: Arc<capture::CaptureApi>, converter: capture::NativeConverter, fps: u32,
    #[cfg(test)] owned_synthetic: Option<OwnedSynthetic>,
) -> Result<()> {
    let (mut transport, mut session) = rtc.into_parts();
    let proof = begin_presentation(grant, &link, &transport);
    let established = Instant::now() + Duration::from_secs(7);
    let wake = transport.wakeup();
    while !session.sender_ready() {
        transport.react(&mut session).await?;
        SenderPresentation::update(proof.as_ref(), &transport)?;
        ensure!(Instant::now() < established, "native RTC handshake timed out");
        ensure!(grant.still_current().await?, "RTC capture grant ended");
        tokio::select! { _ = wake.notified() => (), _ = tokio::time::sleep(Duration::from_millis(80)) => () }
    }
    #[cfg(test)]
    if let Some(source) = owned_synthetic {
        return source.run(grant, &mut transport, &mut session, &link, fps, proof.as_ref()).await;
    }
    let frame_gate = Arc::new(AtomicBool::new(false));
    let live = frame_gate.clone();
    let active = link.clone();
    let callback = Arc::new(move || {
        live.load(Ordering::Acquire) && active.close_reason().is_none() && default_input_desktop()
    });
    let approved = unsafe { capture::ApprovedCapture::from_live_grant(monitor, &peer, callback) }
        .map_err(|_| anyhow!("native capture authorization invalid"))?;
    ensure!(grant.still_current().await?, "RTC capture grant ended");
    frame_gate.store(true, Ordering::Release);
    let candidate = capture::WindowsCapture::open(cap_api, session, approved, Box::new(converter));
    frame_gate.store(false, Ordering::Release);
    let mut capture = candidate.map_err(|_| anyhow!("native capture cannot open selected display"))?;
    let wake = capture.event_wakeup();
    let mut pace = interval(Duration::from_micros(1_000_000 / u64::from(fps)));
    pace.set_missed_tick_behavior(MissedTickBehavior::Skip);
    loop {
        transport.react(&mut capture).await?;
        SenderPresentation::update(proof.as_ref(), &transport)?;
        tokio::select! {
            _ = wake.notified() => (),
            _ = link.closed() => break,
            _ = pace.tick() => {
                ensure!(grant.still_current().await?, "RTC capture grant ended");
                transport.check_current_route()?;
                // No queued permission: enable only across this one synchronous
                // nonblocking read/submit and recheck the OS at C boundaries.
                frame_gate.store(true, Ordering::Release);
                let step = capture.step(0);
                frame_gate.store(false, Ordering::Release);
                step.map_err(|_| anyhow!("native capture stopped"))?;
            }
        }
    }
    capture.close();
    transport.revoke();
    Ok(())
}

#[cfg(test)]
#[derive(Clone)]
struct OwnedSynthetic {
    peer: EndpointId,
    session: sunday_p2p::native_media_wire::MediaId,
    local_ip: std::net::IpAddr,
    peer_ip: std::net::IpAddr,
    width: u32,
    height: u32,
    seconds: u64,
}

#[cfg(test)]
impl OwnedSynthetic {
    fn owns_path(&self, link: &Connection) -> bool {
        use sunday_p2p::iroh::{endpoint::LocalTransportAddr, TransportAddr};
        if link.remote_id() != self.peer || selected_lan(link).is_none() {
            return false;
        }
        let snapshot = link.paths();
        let mut selected = snapshot.iter().filter(|path| path.is_selected());
        let Some(path) = selected.next() else { return false; };
        selected.next().is_none()
            && matches!(path.local_addr(), LocalTransportAddr::Ip(Some(ip)) if *ip == self.local_ip)
            && matches!(path.remote_addr(), TransportAddr::Ip(socket) if socket.ip() == self.peer_ip)
    }

    async fn run(
        self, grant: &mut NativeReservation,
        transport: &mut sunday_p2p::minirtc_control::RtcTransport,
        session: &mut sunday_p2p::minirtc_session::DirectSession,
        link: &Connection, fps: u32, proof: Option<&SenderPresentation>,
    ) -> Result<()> {
        // Check the original OS desktop metadata, as in the real sender.
        // This never reads display pixels, creates an HWND, or sends any input.
        ensure!(default_input_desktop(), "owned fixture desktop metadata denied");
        ensure!(self.owns_path(link) && grant.still_current().await?, "owned fixture grant not current");

        let (width, height) = (self.width as usize, self.height as usize);
        let mut pixels = vec![128u8; width * height * 3 / 2];
        let mut pace = interval(Duration::from_micros(1_000_000 / u64::from(fps)));
        pace.set_missed_tick_behavior(MissedTickBehavior::Skip);
        let runtime = Duration::from_secs(self.seconds);
        let start = Instant::now();
        let mut frames = 0usize;
        let mut phases = [0usize; 3];
        let wake = transport.wakeup();
        owned_fixture_event(serde_json::json!({
            "event":"source_ready","coreGeneration":grant.generation().as_str(),
            "width":width,"height":height,"fps":fps,"mode":"minirtc",
            "source":"owned-synthetic-nv12","windowsMetadataGuard":true,
            "windowsScreenPixelsRead":false,"realInputSent":false,
        }));
        let result = async {
            loop {
                if start.elapsed() >= runtime || link.close_reason().is_some() {
                    break;
                }
                transport.react(session).await?;
                SenderPresentation::update(proof, transport)?;
                tokio::select! {
                    _ = wake.notified() => (),
                    _ = link.closed() => break,
                    _ = pace.tick() => {
                        let elapsed = start.elapsed();
                        if elapsed >= runtime { break; }
                        let phase = if elapsed < runtime / 4 { 0 }
                            else if elapsed < runtime * 3 / 4 { 1 } else { 2 };
                        fill_owned_nv12(&mut pixels, width, height, phase, frames);
                        // Preserve the original Core/pairing/route gates at
                        // this boundary, never use a fixture-valid time guess.
                        ensure!(grant.still_current().await?, "owned fixture grant expired");
                        transport.check_current_route()?;
                        ensure!(self.owns_path(link) && default_input_desktop(), "owned fixture frame gate denied");
                        if start.elapsed() >= runtime { break; }
                        let pts = session.clock_us().map_err(|_| anyhow!("owned fixture SDK clock unavailable"))?;
                        session.send_nv12(&pixels, self.width, self.height, pts)
                            .map_err(|_| anyhow!("owned synthetic picture rejected by SDK"))?;
                        frames += 1;
                        phases[phase] += 1;
                        if frames == 1 {
                            owned_fixture_event(serde_json::json!({"event":"first_synthetic_submit","locallyAccepted":true}));
                        }
                    }
                }
            }
            Ok::<(),anyhow::Error>(())
        }.await;
        session.close();
        transport.revoke();
        owned_fixture_event(serde_json::json!({
            "event":"source_ended","accepted":frames,"phaseAccepted":phases,
            "elapsedMs":start.elapsed().as_millis() as u64,
            "terminalError":result.is_err(),"windowsScreenPixelsRead":false,
        }));
        result
    }
}

#[cfg(test)]
fn fill_owned_nv12(pixels: &mut [u8], width: usize, height: usize, phase: usize, frame: usize) {
    for (y, row) in pixels[..width * height].chunks_exact_mut(width).enumerate() {
        row[..width / 2].fill(42);
        row[width / 2..].fill(202);
        if phase == 1 && (height / 5..height * 4 / 5).contains(&y) {
            for (tile, band) in row[width / 8..width * 7 / 8].chunks_mut(32).enumerate() {
                band.fill([46, 177, 90, 214][(tile + y / 32 + frame / 2) % 4]);
            }
        }
        if (height / 32..height / 12).contains(&y) {
            row[width / 24..width / 8].fill([65, 128, 191][phase]);
            for n in 0..5 {
                let o = width / 6 + n * width / 32;
                row[o..o + width / 48].fill(if (frame >> n) & 1 == 1 { 196 } else { 48 });
            }
        }
    }
}

#[cfg(test)]
fn owned_fixture_event(json: serde_json::Value) {
    println!("SUNDAY_RTC_FIXTURE={json}");
}

#[cfg(test)]
mod owned_composition {
    use super::*;
    use serde::Deserialize;
    use std::{net::{IpAddr, SocketAddr}, path::{Path, PathBuf}};
    use sunday_p2p::{
        iroh::{endpoint::presets::Minimal, Endpoint, RelayMode},
        native_media_wire::{MediaId, MEDIA_ALPN},
        Identity, TrustStore,
    };

    #[derive(Deserialize)]
    #[serde(deny_unknown_fields, rename_all = "camelCase")]
    struct Manifest {
        kind: String,
        listen_socket: SocketAddr,
        peer_ip: IpAddr,
        host_id: String,
        viewer_id: String,
        session: String,
        core_port: u16,
        core_token: String,
        core_bridge: String,
        width: u32,
        height: u32,
        duration_sec: u64,
    }

    fn approved_ip(ip: IpAddr) -> bool {
        matches!(ip, IpAddr::V4(v4) if v4.is_private())
    }

    fn owned_path(root: &Path, relative: &str) -> Result<PathBuf> {
        let candidate = root.join(relative).canonicalize()?;
        ensure!(candidate.parent() == Some(root), "fixture asset escaped its owned private stage");
        Ok(candidate)
    }

    fn read_manifest(root: &Path) -> Result<Manifest> {
        let file = owned_path(root, "owned-rtc-composition.json")?;
        ensure!(std::fs::metadata(&file)?.len() <= 16 * 1024, "fixture manifest oversized");
        let setup: Manifest = serde_json::from_slice(&std::fs::read(file)?)
            .map_err(|_| anyhow!("fixture manifest does not match its private schema"))?;
        ensure!(setup.kind == "sunday-owned-minirtc-composition-v1", "fixture kind not recognized");
        ensure!(approved_ip(setup.listen_socket.ip()) && approved_ip(setup.peer_ip),
            "explicit private IPv4 endpoints required");
        ensure!(setup.core_port != 0 && !setup.core_bridge.is_empty()
            && setup.core_bridge.len() <= 4096 && setup.core_token.len() <= 4096,
            "invalid isolated Core binding");
        ensure!(matches!((setup.width, setup.height), (1280, 720) | (1920, 1080))
            && (3..=60).contains(&setup.duration_sec), "unsupported owned fixture scene");
        Ok(setup)
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    #[ignore = "isolated actual Core/AVD composition harness; never run default tests"]
    async fn rtc_product_composition_owned_synthetic() -> Result<()> {
        let exe = std::env::current_exe()?.canonicalize()?;
        let root = exe.parent().ok_or_else(|| anyhow!("fixture stage not available"))?;
        let config = read_manifest(root)?;
        let profile = owned_path(root, "profile")?;
        let identity_key = owned_path(&profile, "p2p-identity.key")?;
        ensure!((64..=66).contains(&std::fs::metadata(identity_key)?.len()),
            "no existing isolated host identity");
        let _proof = owned_path(&profile, "p2p-trust.json")?;
        let host_id: EndpointId = config.host_id.parse()
            .map_err(|_| anyhow!("invalid fixture host identity"))?;
        let peer: EndpointId = config.viewer_id.parse()
            .map_err(|_| anyhow!("invalid fixture viewer identity"))?;
        let session = MediaId::parse(&config.session)?;
        let identity = Identity::load_or_create(&profile)?;
        ensure!(identity.secret().public() == host_id && host_id != peer,
            "fixture identity does not match the existing lab pairing");
        ensure!(TrustStore::load(&profile)?.allows_remote_control(&peer.to_string()),
            "fixture requires existing paired authorization; it cannot enroll peers");
        let mut rtc = WindowsRtc::load(host_id)?;
        let source = OwnedSynthetic {
            peer, session, local_ip: config.listen_socket.ip(), peer_ip: config.peer_ip,
            width: config.width, height: config.height, seconds: config.duration_sec,
        };
        rtc.owned_synthetic = Some(source.clone());
        // One exact bind address/ALPN, no relay, no default discovery or
        // second public listener. Existing Android control is not spoofed.
        let host = Endpoint::builder(Minimal).relay_mode(RelayMode::Disabled)
            .clear_ip_transports().bind_addr(config.listen_socket)?
            .secret_key(identity.secret().clone()).alpns(vec![MEDIA_ALPN.to_vec()]).bind().await?;
        let actual = host.bound_sockets();
        ensure!(actual.len() == 1 && actual[0].ip() == config.listen_socket.ip(),
            "fixture did not bind exactly its owned local address");
        owned_fixture_event(serde_json::json!({
            "event":"listening","address":actual[0].to_string(),"hostId":host_id.to_string(),
            "mediaOnly":true,"relay":false,"scope":"owned-private-composition",
        }));
        let admitted = tokio::time::timeout(Duration::from_secs(40), async {
            loop {
                let connection = host.accept().await
                    .ok_or_else(|| anyhow!("fixture media listener ended"))?.await?;
                if connection.remote_id() != peer {
                    connection.close(0u8.into(), b"isolated fixture scope");
                    continue;
                }
                let until = Instant::now() + Duration::from_secs(2);
                while !source.owns_path(&connection) && Instant::now() < until
                    && connection.close_reason().is_none()
                {
                    tokio::time::sleep(Duration::from_millis(25)).await;
                }
                if source.owns_path(&connection) { return Ok::<_, anyhow::Error>(connection); }
                connection.close(0u8.into(), b"isolated fixture path mismatch");
            }
        }).await??;
        let close_guard = admitted.clone();
        let slots = MediaSlots::default();
        let profile_mode = super::super::MediaProfile::Native(Some(Arc::new(rtc)));
        let admission = Arc::new(tokio::sync::Semaphore::new(1)).try_acquire_owned()?;
        let res = tokio::time::timeout(Duration::from_secs(config.duration_sec + 14),
            super::super::serve_profile(
                admitted,&profile,config.core_port,&config.core_token,&config.core_bridge,
                &slots,Some(admission),profile_mode,
            ),
        ).await;
        if res.is_err() { close_guard.close(0u8.into(), b"owned fixture ended"); }
        host.close().await;
        res??;
        Ok(())
    }
}

#[link(name = "user32")]
extern "system" {
    fn OpenInputDesktop(flags: u32, inherit: i32, access: u32) -> *mut c_void;
    fn GetUserObjectInformationW(object: *mut c_void, index: i32, info: *mut c_void,
                                 bytes: u32, bytes_needed: *mut u32) -> i32;
    fn CloseDesktop(object: *mut c_void) -> i32;
}

fn default_input_desktop() -> bool {
    // Same ordinary-desktop check used by Core. Only the real active desktop
    // name is queried, never contents; an inaccessible or secure desktop fails.
    let desktop = unsafe { OpenInputDesktop(0, 0, 1) };
    if desktop.is_null() { return false; }
    let mut name = [0u16; 32];
    let mut needed = 0;
    let ok = unsafe { GetUserObjectInformationW(
        desktop, 2, name.as_mut_ptr().cast(), (name.len() * 2) as u32, &mut needed
    ) != 0 };
    unsafe { CloseDesktop(desktop) };
    let end = name.iter().position(|unit| *unit == 0).unwrap_or(name.len());
    ok && needed <= (name.len() as u32 * 2) && String::from_utf16(&name[..end])
        .is_ok_and(|name| name.eq_ignore_ascii_case("default"))
}


// Runs only by explicit appointment in a copied test executable. Uses two
// disposable Iroh peers bound to the same locally owned private address and
// a synthetic NV12 pattern. No screen, Core database, browser, or device.
#[cfg(test)]
mod sdk_fixture {
    use super::*;
    use std::net::{IpAddr, SocketAddr};
    use sunday_p2p::{
        iroh::{endpoint::presets::Minimal, Endpoint, EndpointAddr, RelayMode},
        minirtc_signal::RtcSignals,
        native_media_wire::{MediaId, MediaMode, MEDIA_ALPN},
        trust::TrustStore,
    };

    #[tokio::test]
    #[ignore = "explicit exact-DLL same-machine fixture"]
    async fn minirtc_exact_sdk_paired_synthetic_pixels() -> Result<()> {
        let ip: IpAddr = std::env::var("SUNDAY_SDK_FIXTURE_LAN_ADDRESS")?.parse()?;
        let IpAddr::V4(ip) = ip else { return Err(anyhow!("expected own local IPv4")) };
        ensure!(ip.is_private(), "expected own locally assigned private address");
        // Binding requires this precise address to be on this machine.
        let bind = || Endpoint::builder(Minimal).relay_mode(RelayMode::Disabled)
            .clear_ip_transports().bind_addr(SocketAddr::new(IpAddr::V4(ip), 0));
        let host = bind()?.alpns(vec![MEDIA_ALPN.to_vec()]).bind().await?;
        let viewer = bind()?.bind().await?;
        let unpaired = bind()?.bind().await?;
        let host_address = EndpointAddr::new(host.id()).with_ip_addr(host.bound_sockets()[0]);
        let loader = ExactModule::beside_broker()?;
        let sdk = loader.bind_session()?;
        let ss = MediaId::parse("1111111111111111111111")?;
        let g = MediaId::parse("2222222222222222222222")?;
        let dir = std::env::temp_dir().join(format!("sunday-minirtc-sdk-fixture-{}", host.id()));
        std::fs::create_dir(&dir)?;
        struct Cleanup(std::path::PathBuf);
        impl Drop for Cleanup {
            fn drop(&mut self) {
                let _ = std::fs::remove_file(self.0.join("p2p-trust.json"));
                let _ = std::fs::remove_dir(&self.0);
            }
        }
        let _dir = Cleanup(dir.clone());
        let mut trust = TrustStore::load(&dir)?;
        let pinned = viewer.id().to_string();
        trust.trust(&pinned, "synthetic exact MiniRTC");
        ensure!(trust.set_remote_control(&pinned, true));
        trust.save()?;
        let local_id = host.id();
        let mut host_task = tokio::spawn({
            let sdk = sdk.clone();
            let ss = ss.clone();
            let g = g.clone();
            async move {
                let slots = MediaSlots::default();
                let denied = host.accept().await.ok_or_else(|| anyhow!("no synthetic denied peer"))?.await?;
                let refused = MediaRequest::read(&denied).await?;
                ensure!(slots.open_as(&dir, &denied, &refused.session).await?.is_none(),
                    "unpaired local peer obtained a grant");
                refused.reject().await?;
                eprintln!("sdk-fixture: unpaired open denied by host");
                let link = host.accept().await.ok_or_else(|| anyhow!("no synthetic RTC peer"))?.await?;
                let request = MediaRequest::read(&link).await?;
                ensure!(request.mode() == MediaMode::MiniRtc && request.session == ss);
                let mut opening = slots.open_as(&dir, &link, &ss).await?
                    .ok_or_else(|| anyhow!("test peer is not paired"))?;
                ensure!(opening.still_authorized()?);
                let _active = opening.install(&link)?;
                // This isolated fixture reserves a known artificial generation;
                // Core checkout, real capture and input proof have separate tests.
                let sig = request.begin_rtc(&g).await?;
                eprintln!("sdk-fixture: paired grant accepted by host");
                await_lan(&link).await?;
                eprintln!("sdk-fixture: host authenticated LAN route selected");
                let mut rtc = unsafe { RtcControl::start_granted(sdk, local_id, sig, opts(true)) }?;
                let wake = rtc.wakeup();
                let mut tick = interval(Duration::from_millis(45));
                tick.set_missed_tick_behavior(MissedTickBehavior::Skip);
                let mut frames = 0u64;
                loop {
                    rtc.react().await?;
                    tokio::select! {
                        _ = wake.notified() => (),
                        _ = link.closed() => break,
                        _ = tick.tick() => {
                            if rtc.session().sender_ready() {
                                let stamp = rtc.session().clock_us().map_err(|_| anyhow!("no SDK clock"))?;
                                let mut pixels = vec![128u8; 320 * 180 * 3 / 2];
                                for y in 0..180 {
                                    for x in 0..320 { pixels[y*320+x] = if x < 160 { 40 } else { 200 }; }
                                }
                                rtc.session().send_nv12(&pixels, 320, 180, stamp)
                                    .map_err(|_| anyhow!("SDK rejected the synthetic pattern"))?;
                                frames += 1;
                            }
                        }
                    }
                    if frames >= 160 { break; }
                }
                Ok::<u64, anyhow::Error>(frames)
            }
        });
        let verdict = tokio::time::timeout(Duration::from_secs(14), async {
            let denied = RtcSignals::open(&unpaired, host_address.clone(), host_address.id, ss.clone()).await;
            let error = denied.err().ok_or_else(|| anyhow!("unpaired local peer received an RTC grant"))?;
            ensure!(error.chain().any(|source| source.to_string() == "RTC media unavailable"),
                "unpaired probe did not meet the explicit host denial: {error:#}");
            let signals = RtcSignals::open(&viewer, host_address.clone(), host_address.id, ss).await?;
            ensure!(signals.generation == g);
            await_lan(signals.connection()).await?;
            eprintln!("sdk-fixture: viewer authenticated LAN route selected");
            let mut rtc = unsafe { RtcControl::start_granted(sdk, viewer.id(), signals, opts(false)) }?;
            let wake = rtc.wakeup();
            loop {
                rtc.react().await?;
                if let Some(picture) = rtc.take_picture() {
                    ensure!(picture.width == 320 && picture.height == 180);
                    let mut pixels = vec![0u8; 320 * 180 * 3 / 2];
                    ensure!(picture.copy_nv12(&mut pixels), "SDK did not yield actual decoded NV12");
                    let dark = pixels[90*320+60];
                    let light = pixels[90*320+260];
                    ensure!(dark < 90 && light > 145 && light - dark > 65, "decoded test picture differs");
                    rtc.revoke();
                    return Ok::<(), anyhow::Error>(());
                }
                tokio::select! { _ = wake.notified() => (), _ = tokio::time::sleep(Duration::from_millis(80)) => () }
            }
        }).await;
        // If the viewer saw and checked the decoded frame we already proved the
        // send; on either outcome stop only the fixture's own server task.
        if host_task.is_finished() {
            match (&mut host_task).await {
                Ok(Err(error)) => eprintln!("sdk-fixture: sender stopped: {error:#}"),
                Ok(Ok(frames)) => eprintln!("sdk-fixture: sender closed after {frames} frames"),
                Err(_) => eprintln!("sdk-fixture: sender task stopped"),
            }
        } else {
            host_task.abort();
            let _ = (&mut host_task).await;
        }
        verdict??;
        Ok(())
    }

    const STRESS_W: usize = 1280;
    const STRESS_H: usize = 720;
    const STEP_MARKS: usize = 32;
    const PHASE_LUMA: [u8; 3] = [65, 128, 191];

    fn scene_move_luma(x: usize, y: usize, frame: usize) -> u8 {
        [48, 171, 94, 209][((x - 192 + frame * 11) / 32 + (y - 128) / 24 * 3) % 4]
    }

    fn scene(phase: usize, frame: usize) -> Vec<u8> {
        let mut nv12 = vec![128; STRESS_W * STRESS_H * 3 / 2];
        for y in 0..STRESS_H {
            let row = &mut nv12[y * STRESS_W..(y + 1) * STRESS_W];
            row[..STRESS_W / 2].fill(40);
            row[STRESS_W / 2..].fill(200);
            if phase == 1 && (128..608).contains(&y) {
                let mut x = 192;
                while x < 1088 {
                    let count = 32 - ((x - 192 + frame * 11) % 32);
                    let end = (x + count).min(1088);
                    row[x..end].fill(scene_move_luma(x, y, frame));
                    x = end;
                }
            }
            if (28..68).contains(&y) {
                row[32..112].fill(PHASE_LUMA[phase]);
                for bit in 0..5 {
                    let left = 128 + bit * 48;
                    row[left..left + 36].fill(if (frame >> bit) & 1 == 1 { 196 } else { 48 });
                }
            }
        }
        nv12
    }

    fn inspect_scene(nv12: &[u8]) -> (usize, usize, bool) {
        let average = |x: usize, y: usize| -> u16 {
            let total: u16 = (y - 3..=y + 3).flat_map(|row| {
                (x - 3..=x + 3).map(move |col| u16::from(nv12[row * STRESS_W + col]))
            }).sum();
            total / 49
        };
        let phase_luma = average(72, 48);
        let phase = if phase_luma < 96 { 0 } else if phase_luma < 160 { 1 } else { 2 };
        let marked = (0..5).fold(0, |n, bit| n | (usize::from(average(145 + bit * 48, 48) > 122) << bit));
        let stable = (average(90, 360) < 95) && (average(1190, 360) > 145)
            && phase_luma.abs_diff(u16::from(PHASE_LUMA[phase])) < 35;
        // Sample the centers of moving tiles, not their lossy boundaries.
        let mut moving_samples = 0;
        let mut matching = 0;
        if phase == 1 {
            for y in [219, 321, 423, 525] {
                for x in [357, 511, 666, 821] {
                    if !(8..=23).contains(&((x - 192 + marked * 11) % 32)) { continue; }
                    moving_samples += 1;
                    matching += usize::from(average(x,y).abs_diff(u16::from(scene_move_luma(x,y,marked))) <= 48);
                }
            }
        }
        let motion_ok = phase != 1 || (moving_samples > 0 && matching * 4 >= moving_samples * 3);
        (phase, marked, stable && motion_ok)
    }

    fn net_sample(net: Option<sunday_p2p::minirtc_session::DirectNet>) -> serde_json::Value {
        let Some(net) = net else { return serde_json::Value::Null; };
        // SDK values only. Null is unavailable; Iroh is not the video link.
        serde_json::json!({
            "source": "MiniRTC Direct callback",
            "srtp_native_status": net.srtp,
            "traversal_native_status": net.traversal,
            "rtt_ms": (net.rtt_ms.is_finite() && net.rtt_ms >= 0.0).then_some(net.rtt_ms),
            "loss_fraction": (net.loss_fraction.is_finite() && (0.0..=1.0).contains(&net.loss_fraction)).then_some(net.loss_fraction),
            "sent_packets": net.sent_packets,
            "received_packets": net.received_packets,
            "sent_bps": net.sent_bps,
            "received_bps": net.received_bps,
        })
    }

    #[test]
    fn stress_scene_has_independently_checkable_motion_and_phases() {
        for phase in 0..3 {
            for marker in [0, 1, 15, 16, 31] {
                let picture = scene(phase, marker);
                assert_eq!(inspect_scene(&picture), (phase, marker, true));
                assert_eq!(picture[STRESS_W * STRESS_H], 128);
            }
        }
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    #[ignore = "explicit sustained private synthetic exact SDK stress"]
    async fn minirtc_exact_sdk_sustained_720p30_synthetic() -> Result<()> {
        let ip: IpAddr = std::env::var("SUNDAY_SDK_FIXTURE_LAN_ADDRESS")?.parse()?;
        ensure!(matches!(ip, IpAddr::V4(v4) if v4.is_private()), "expected own private IPv4");
        let seconds = std::env::var("SUNDAY_SDK_STRESS_SECONDS").ok()
            .map(|v| v.parse::<u64>()).transpose()?.unwrap_or(60);
        ensure!((30..=120).contains(&seconds), "invalid synthetic test duration");
        let runtime = Duration::from_secs(seconds);
        let begin = Arc::new(std::sync::OnceLock::new());
        let (intro, motion, outro) = (scene(0, 0), (0..STEP_MARKS).map(|i| scene(1,i)).collect::<Vec<_>>(), scene(2, 0));
        let bind = || Endpoint::builder(Minimal).relay_mode(RelayMode::Disabled)
            .clear_ip_transports().bind_addr(SocketAddr::new(ip, 0));
        let host = bind()?.alpns(vec![MEDIA_ALPN.to_vec()]).bind().await?;
        let viewer = bind()?.bind().await?;
        let host_id = host.id();
        let address = EndpointAddr::new(host_id).with_ip_addr(host.bound_sockets()[0]);
        let sdk = ExactModule::beside_broker()?.bind_session()?;
        let ss = MediaId::parse("3333333333333333333333")?;
        let generation = MediaId::parse("4444444444444444444444")?;
        let directory = std::env::temp_dir().join(format!("sunday-minirtc-720p-stress-{}", host_id));
        std::fs::create_dir(&directory)?;
        struct Cleanup(std::path::PathBuf);
        impl Drop for Cleanup {
            fn drop(&mut self) {
                let _ = std::fs::remove_file(self.0.join("p2p-trust.json"));
                let _ = std::fs::remove_dir(&self.0);
            }
        }
        let _cleanup = Cleanup(directory.clone());
        let mut trust = TrustStore::load(&directory)?;
        let approved = viewer.id().to_string();
        trust.trust(&approved, "owned synthetic stress viewer");
        ensure!(trust.set_remote_control(&approved, true));
        trust.save()?;
        let (host_tx, host_rx) = tokio::sync::oneshot::channel();
        let host_task = tokio::spawn({
            let (begin, sdk, ss, generation) = (begin.clone(), sdk.clone(), ss.clone(), generation.clone());
            async move {
                let slots = MediaSlots::default();
                let link = host.accept().await.ok_or_else(|| anyhow!("synthetic host accept ended"))?.await?;
                let request = MediaRequest::read(&link).await?;
                ensure!(request.mode() == MediaMode::MiniRtc && request.session == ss);
                let mut opening = slots.open_as(&directory, &link, &ss).await?
                    .ok_or_else(|| anyhow!("synthetic grant rejected"))?;
                ensure!(opening.still_authorized()?);
                let _grant = opening.install(&link)?;
                let signal = request.begin_rtc(&generation).await?;
                await_lan(&link).await?;
                let mut rtc = unsafe { RtcControl::start_granted(sdk,host_id,signal,opts(true)) }?;
                let wake = rtc.wakeup();
                let mut pace = interval(Duration::from_nanos(1_000_000_000 / 30));
                pace.set_missed_tick_behavior(MissedTickBehavior::Skip);
                let ready_until = Instant::now() + Duration::from_secs(8);
                let (mut attempts, mut send_errors, mut clock_errors) = (0usize,0usize,0usize);
                let mut phases = [0usize;3];
                loop {
                    rtc.react().await?;
                    tokio::select! {
                        _ = wake.notified() => (),
                        _ = link.closed() => return Err(anyhow!("synthetic link stopped during sending")),
                        _ = pace.tick() => {
                            let now = Instant::now();
                            if let Some(start) = begin.get() {
                                if now.duration_since(*start) >= runtime { break; }
                            } else if !rtc.session().sender_ready() {
                                ensure!(now < ready_until,"synthetic native sender never connected");
                                continue;
                            }
                            let elapsed = now.duration_since(*begin.get_or_init(|| now));
                            let phase = if elapsed < runtime / 4 {0}
                                else if elapsed < runtime * 3 / 4 {1} else {2};
                            let buffer = match phase {0 => &intro,1 => &motion[attempts % STEP_MARKS],_ => &outro};
                            attempts += 1;
                            match rtc.session().clock_us() {
                                Ok(stamp) => {
                                    if rtc.session().send_nv12(buffer,STRESS_W as u32,STRESS_H as u32,stamp).is_err() {
                                        send_errors += 1;
                                    } else { phases[phase] += 1; }
                                }
                                Err(_) => clock_errors += 1,
                            }
                        }
                    }
                }
                let _ = host_tx.send(serde_json::json!({
                    "attempted": attempts, "accepted_by_sdk": phases.iter().sum::<usize>(),
                    "accepted_per_phase": phases, "send_errors": send_errors,
                    "clock_errors": clock_errors, "network": net_sample(rtc.native_net()),
                }));
                let _ = tokio::time::timeout(Duration::from_secs(3),link.closed()).await;
                rtc.revoke();
                Ok::<(),anyhow::Error>(())
            }
        });
        let measured = tokio::time::timeout(runtime + Duration::from_secs(18), async {
            let signals = RtcSignals::open(&viewer,address,host_id,ss).await?;
            ensure!(signals.generation == generation);
            await_lan(signals.connection()).await?;
            let mut rtc = unsafe { RtcControl::start_granted(sdk,viewer.id(),signals,opts(false)) }?;
            let wake = rtc.wakeup();
            let mut sample = vec![0u8; STRESS_W * STRESS_H * 3 / 2];
            let mut times = Vec::new();
            let mut phases = [0usize;3];
            let (mut size_mismatch,mut copy_fail,mut pixel_fail,mut drain) = (0usize,0usize,0usize,0usize);
            let mut witnessed_motion = [false;STEP_MARKS];
            loop {
                rtc.react().await?;
                if let Some(picture) = rtc.take_picture() {
                    if let Some(start) = begin.get() {
                        let offset = start.elapsed();
                        if offset <= runtime {
                            times.push(offset.as_micros() as u64);
                            if (picture.width,picture.height) != (STRESS_W as u32,STRESS_H as u32) {
                                size_mismatch += 1;
                            } else if !picture.copy_nv12(&mut sample) {
                                copy_fail += 1;
                            } else {
                                let (phase,marker,correct) = inspect_scene(&sample);
                                if correct {
                                    phases[phase] += 1;
                                    if phase == 1 { witnessed_motion[marker] = true; }
                                } else { pixel_fail += 1; }
                            }
                        } else { drain += 1; }
                    }
                }
                if begin.get().is_some_and(|time| time.elapsed() >= runtime + Duration::from_millis(500)) {
                    break;
                }
                tokio::select! {
                    _ = wake.notified() => (),
                    _ = tokio::time::sleep(Duration::from_millis(15)) => (),
                }
            }
            let native_net = net_sample(rtc.native_net());
            rtc.revoke();
            let host = host_rx.await?;
            let mut gaps: Vec<u64> = times.windows(2).map(|pair| pair[1] - pair[0]).collect();
            gaps.sort_unstable();
            let p95_gap = gaps.get((gaps.len() * 95).div_ceil(100).saturating_sub(1)).copied();
            let last_gap = gaps.last().copied();
            let compared = phases.iter().sum::<usize>() + pixel_fail;
            let moved = witnessed_motion.iter().filter(|&&seen| seen).count();
            let report = serde_json::json!({
                "scope": "exact MiniRTC software codec; same-machine authenticated private IPv4; synthetic NV12; no real capture/display or mobile/WAN",
                "width": STRESS_W, "height": STRESS_H, "target_fps":30, "measurement_seconds":seconds,
                "phases": ["still_start","moving_stripes","still_end"], "host": host,
                "receiver": {
                    "delivered": times.len(), "fps": times.len() as f64 / runtime.as_secs_f64(),
                    "first_picture_us": times.first().copied(), "tail_without_frame_us": times.last().map(|&last| runtime.as_micros() as u64 - last),
                    "p95_frame_interval_us": p95_gap, "max_frame_interval_us": last_gap,
                    "frame_gaps_over_100ms": gaps.iter().filter(|&&gap| gap > 100_000).count(),
                    "frame_gaps_over_250ms": gaps.iter().filter(|&&gap| gap > 250_000).count(),
                    "size_mismatch": size_mismatch, "copy_fail": copy_fail, "pixel_marker_fail": pixel_fail,
                    "late_drain": drain, "checked_pixel_frames": compared,
                    "verified_pixel_frames_per_phase": phases, "unique_verified_motion_markers": moved,
                    "network": native_net,
                }
            });
            println!("SDK_STRESS_JSON={report}");
            ensure!(phases.iter().all(|&valid| valid > 0) && moved >= 8,
                "synthetic picture evidence incomplete; see metrics");
            Ok::<(),anyhow::Error>(())
        }).await;
        if matches!(measured, Ok(Ok(()))) {
            host_task.await??;
        } else {
            if !host_task.is_finished() { host_task.abort(); }
            if let Ok(Err(error)) = host_task.await { eprintln!("synthetic stress sender: {error:#}"); }
        }
        measured??;
        Ok(())
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    #[ignore = "explicit exact SDK same-pair media reconnect fixture"]
    async fn minirtc_exact_sdk_same_pair_reconnect_new_generation() -> Result<()> {
        use sunday_p2p::minirtc_session::DirectError;

        let ip: IpAddr = std::env::var("SUNDAY_SDK_FIXTURE_LAN_ADDRESS")?.parse()?;
        ensure!(matches!(ip, IpAddr::V4(v4) if v4.is_private()), "expected own private IPv4");
        let bind = || Endpoint::builder(Minimal).relay_mode(RelayMode::Disabled)
            .clear_ip_transports().bind_addr(SocketAddr::new(ip, 0));
        let host = bind()?.alpns(vec![MEDIA_ALPN.to_vec()]).bind().await?;
        let viewer = bind()?.bind().await?;
        let (host_id, viewer_id) = (host.id(), viewer.id());
        let address = EndpointAddr::new(host_id).with_ip_addr(host.bound_sockets()[0]);
        let sdk = ExactModule::beside_broker()?.bind_session()?;
        let session = MediaId::parse("5555555555555555555555")?;
        let generations = [
            MediaId::parse("6666666666666666666666")?,
            MediaId::parse("7777777777777777777777")?,
        ];
        let directory = std::env::temp_dir().join(format!("sunday-minirtc-same-pair-{}", host_id));
        std::fs::create_dir(&directory)?;
        struct Cleanup(std::path::PathBuf);
        impl Drop for Cleanup {
            fn drop(&mut self) {
                let _ = std::fs::remove_file(self.0.join("p2p-trust.json"));
                let _ = std::fs::remove_dir(&self.0);
            }
        }
        let _cleanup = Cleanup(directory.clone());
        let mut trust = TrustStore::load(&directory)?;
        trust.trust(&viewer_id.to_string(), "owned same-pair reconnect viewer");
        ensure!(trust.set_remote_control(&viewer_id.to_string(), true));
        trust.save()?;
        let (retired_tx, mut retired_rx) = tokio::sync::mpsc::channel(2);
        let host_task = tokio::spawn({
            let (sdk, session, generations) = (sdk.clone(), session.clone(), generations.clone());
            async move {
                let slots = MediaSlots::default();
                let mut previous = None;
                for (n, generation) in generations.iter().enumerate() {
                    let link = host.accept().await.ok_or_else(|| anyhow!("synthetic media accept ended"))?.await?;
                    ensure!(previous != Some(link.stable_id()), "old transport reused");
                    ensure!(link.remote_id() == viewer_id, "a different peer reconnected");
                    let request = MediaRequest::read(&link).await?;
                    ensure!(request.mode() == MediaMode::MiniRtc && request.session == session);
                    let mut opening = slots.open_as(&directory, &link, &session).await?
                        .ok_or_else(|| anyhow!("current paired SDK opening denied"))?;
                    ensure!(opening.still_authorized()?);
                    let active = opening.install(&link)?;
                    drop(opening);
                    let signals = request.begin_rtc(generation).await?;
                    await_lan(&link).await?;
                    let mut rtc = unsafe { RtcControl::start_granted(sdk.clone(),host_id,signals,opts(true)) }?;
                    let wake = rtc.wakeup();
                    let mut tick = interval(Duration::from_millis(45));
                    tick.set_missed_tick_behavior(MissedTickBehavior::Skip);
                    let mut canvas = vec![128u8; 320 * 180 * 3 / 2];
                    for row in canvas[..320 * 180].chunks_exact_mut(320) {
                        row[..160].fill(if n == 0 { 40 } else { 200 });
                        row[160..].fill(if n == 0 { 200 } else { 40 });
                    }
                    let mut sent = 0usize;
                    loop {
                        if link.close_reason().is_some() { break; }
                        if let Err(error) = rtc.react().await {
                            // An authenticated close may race wakeup processing.
                            // No other terminal error counts as a deliberate disconnect.
                            if link.close_reason().is_some() { break; }
                            return Err(error);
                        }
                        tokio::select! {
                            _ = wake.notified() => (),
                            _ = link.closed() => break,
                            _ = tick.tick() => {
                                if rtc.session().sender_ready() {
                                    let pts = rtc.session().clock_us().map_err(|_| anyhow!("synthetic SDK clock unavailable"))?;
                                    rtc.session().send_nv12(&canvas,320,180,pts)
                                        .map_err(|_| anyhow!("synthetic generation frame rejected"))?;
                                    sent += 1;
                                }
                            }
                        }
                    }
                    ensure!(sent > 0 && link.close_reason().is_some(), "previous generation neither sent nor closed");
                    rtc.revoke();
                    ensure!(rtc.session().signal(b"retired-generation") == Err(DirectError::NotAuthorized));
                    drop(active);
                    ensure!(slots.active.lock().map_err(|_| anyhow!("synthetic media slot poisoned"))?.is_none());
                    previous = Some(link.stable_id());
                    retired_tx.send(n).await?;
                }
                Ok::<(),anyhow::Error>(())
            }
        });

        let verdict = tokio::time::timeout(Duration::from_secs(12), async {
            let mut retired_viewer: Option<RtcControl> = None;
            let mut previous_connection: Option<Connection> = None;
            let mut cut = None;
            let mut first_pixels = Vec::new();
            let mut reopened_us = None;
            for (n, wanted) in generations.iter().enumerate() {
                let signals = RtcSignals::open(&viewer,address.clone(),host_id,session.clone()).await?;
                ensure!(&signals.generation == wanted && signals.peer == host_id);
                let link = signals.connection().clone();
                if let Some(previous) = &previous_connection {
                    ensure!(previous.stable_id() != link.stable_id() && previous.close_reason().is_some());
                }
                await_lan(&link).await?;
                let mut rtc = unsafe { RtcControl::start_granted(sdk.clone(),viewer_id,signals,opts(false)) }?;
                let wake = rtc.wakeup();
                let (left,right) = loop {
                    rtc.react().await?;
                    if let Some(picture) = rtc.take_picture() {
                        ensure!(picture.width == 320 && picture.height == 180);
                        let mut data = vec![0u8;320*180*3/2];
                        ensure!(picture.copy_nv12(&mut data));
                        let (l,r) = (data[90*320+60], data[90*320+260]);
                        let verified = if n == 0 {l < 90 && r > 145} else {l > 145 && r < 90};
                        ensure!(verified && l.abs_diff(r) > 65, "new generation is incorrect or cached");
                        break (l,r);
                    }
                    tokio::select! { _ = wake.notified() => (), _ = tokio::time::sleep(Duration::from_millis(35)) => () }
                };
                first_pixels.push([left,right]);
                if n == 0 { cut = Some(Instant::now()); }
                else {
                    reopened_us = cut.map(|at| at.elapsed().as_micros() as u64);
                    let old = retired_viewer.as_mut().ok_or_else(|| anyhow!("missing retired fixture SDK"))?;
                    ensure!(!old.session().sender_ready()
                        && old.session().signal(b"stale-grant-again") == Err(DirectError::NotAuthorized),
                        "retired SDK scope was reused");
                }
                // Scope-only disconnect: no endpoint stop, network or OS mutation.
                rtc.revoke();
                ensure!(retired_rx.recv().await == Some(n), "host did not verify old lease retirement");
                retired_viewer = Some(rtc);
                previous_connection = Some(link);
            }
            let report = serde_json::json!({
                "scope": "same persistent synthetic paired endpoints and media session, new MiniRTC generation after explicit media-only close",
                "width": 320, "height": 180, "distinct_media_connections": 2,
                "decoded_luma_by_generation": first_pixels,
                "close_to_reopened_first_picture_us": reopened_us,
                "retired_sdk_scope_rejected_with_new_scope_live": true,
                "matching_existing_trust": true, "automatic_retry_or_real_network_outage": false,
            });
            println!("SDK_RECONNECT_JSON={report}");
            Ok::<(),anyhow::Error>(())
        }).await;
        if matches!(verdict, Ok(Ok(()))) {
            host_task.await??;
        } else {
            if !host_task.is_finished() { host_task.abort(); }
            if let Ok(Err(error)) = host_task.await { eprintln!("synthetic reconnect sender: {error:#}"); }
        }
        verdict??;
        Ok(())
    }

    async fn await_lan(link: &Connection) -> Result<()> {
        let end = Instant::now() + Duration::from_secs(2);
        while selected_lan(link).is_none() {
            ensure!(Instant::now() < end && link.close_reason().is_none(), "local fixture did not select a private path");
            tokio::time::sleep(Duration::from_millis(40)).await;
        }
        Ok(())
    }

    fn opts(offerer: bool) -> DirectOptions {
        DirectOptions {
            offerer, hardware: false, native_video: false, frame_rate: 30,
            quality: 1, degradation: 2, desktop_mode: 0, direct_start_bitrate_bps: 0,
            disable_receiver_padding_probing: false,
        }
    }
}
