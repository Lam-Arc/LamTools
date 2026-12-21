use std::sync::{Arc, OnceLock, atomic::{AtomicBool, AtomicU64, Ordering}};
use tauri::Emitter;
use tokio::{sync::Notify, time::{Duration, Instant, MissedTickBehavior, interval}};
use sunday_p2p::{iroh::{endpoint::Connection, Endpoint, EndpointAddr, EndpointId},
    minirtc_control::{RtcControl, selected_lan}, minirtc_presentation::LivePresentationScope,
    minirtc_render::AndroidPictureOutput,
    minirtc_session::DirectOptions,
    minirtc_signal::RtcSignals, native_media_wire::MediaId};
use crate::{remote_video_surface::Rect, rtc_surface_session::RtcSurfaceSession};

#[derive(Clone, Copy)]
struct NativeWitnessMark {
    sequence: u64,
    system_nano: i64,
}

struct CurrentProofSurface {
    epoch: u64,
    newest: NativeWitnessMark,
    updates: tokio::sync::watch::Sender<NativeWitnessMark>,
}

// A stale receipt must neither publish input authority nor ask the next
// viewer to reconnect. A live failure has already consumed this generation's
// one proof lane, so report it to the current media owner, not the WebView.
fn resolve_first_presentation<T, E>(
    receipt: Result<T, E>, still_visible: impl FnOnce() -> bool,
    end_current: impl FnOnce(),
) -> Option<T> {
    if !still_visible() { return None; }
    match receipt {
        Ok(receipt) => Some(receipt),
        Err(_) => { end_current(); None }
    }
}

fn presentation_end_matches(requested_epoch: u64, visible_epoch: Option<u64>) -> bool {
    requested_epoch != 0 && visible_epoch == Some(requested_epoch)
}

// MediaCodec reports Android's local System.nanoTime timebase. This is only
// a local freshness check, never a comparison to Windows/SDK capture PTS.
fn recent_native_witness(system_nano: i64) -> bool {
    #[repr(C)]
    struct Timespec { sec: std::ffi::c_long, nano: std::ffi::c_long }
    extern "C" {
        fn clock_gettime(clock: std::ffi::c_int, value: *mut Timespec) -> std::ffi::c_int;
    }
    const CLOCK_MONOTONIC: std::ffi::c_int = 1;
    let mut local = Timespec { sec: 0, nano: 0 };
    if system_nano <= 0 || unsafe { clock_gettime(CLOCK_MONOTONIC, &mut local) } != 0 {
        return false;
    }
    let now = (local.sec as i128) * 1_000_000_000 + local.nano as i128;
    (0..=5_000_000_000).contains(&(now - i128::from(system_nano)))
}

pub(crate) struct RtcSelected {
    pub lease: u64,
    pub epoch: u64,
    connection: Connection,
    presentation: std::sync::Mutex<Option<LivePresentationScope>>,
    live: AtomicBool,
    activity: Arc<AtomicU64>,
    lease_epoch: Arc<AtomicU64>,
    surface: OnceLock<Arc<RtcSurfaceSession>>,
    changed: Notify,
}

impl RtcSelected {
    fn owns_selection(&self) -> bool {
        self.activity.load(Ordering::Acquire) == self.epoch
            && self.lease_epoch.load(Ordering::Acquire) == self.lease
    }

    pub fn alive(&self) -> bool {
        self.live.load(Ordering::Acquire) && self.owns_selection()
            && self.connection.close_reason().is_none()
    }

    pub fn stop(&self) { self.stop_once(); }

    fn stop_once(&self) -> bool {
        if !self.live.swap(false, Ordering::AcqRel) { return false; }
        // Detach and retire the same lease before the SDK worker is shut down.
        if let Some(surface) = self.surface.get() { surface.close(); }
        self.connection.close(0u8.into(), b"viewer ended");
        self.changed.notify_one();
        true
    }

    fn emit_current_terminal(&self, app: &tauri::AppHandle) {
        if self.owns_selection() {
            let _ = app.emit_to("main", "sunday-remote-surface",
                serde_json::json!({"handle":self.lease,"kind":"terminal","code":"rtc_surface_ended"}));
        }
    }

    fn end_current_presentation(&self, app: &tauri::AppHandle, epoch: u64) {
        let visible = self.surface.get().and_then(|surface| surface.epoch().ok().flatten());
        // End only this live generation. Close its paired media connection now
        // rather than waiting behind a pending SDK signaling write. The sender
        // loop owns the remaining SDK cleanup and cannot emit a second terminal.
        if self.alive() && presentation_end_matches(epoch, visible) && self.stop_once() {
            self.emit_current_terminal(app);
        }
    }

    pub fn bind(self: &Arc<Self>, rect: Rect) -> Result<(), String> {
        if !self.alive() { return Err("远程视频已结束".into()); }
        if let Some(surface) = self.surface.get() {
            return surface.update_bounds(rect).map_err(str::to_owned);
        }
        let lease = Arc::downgrade(self);
        let guard = Arc::new(move || lease.upgrade().is_some_and(|slot| slot.alive()));
        let surface = Arc::new(RtcSurfaceSession::bind(self.lease, rect, guard)?);
        if !self.alive() { surface.close(); return Err("远程视频已结束".into()); }
        self.surface.set(surface).map_err(|_| "已有原生画面")?;
        self.changed.notify_one();
        Ok(())
    }

    pub async fn open(
        endpoint: &Endpoint, address: EndpointAddr, peer: EndpointId, session: MediaId,
        lease: u64, epoch: u64, activity: Arc<AtomicU64>, lease_epoch: Arc<AtomicU64>,
    ) -> Result<(Arc<Self>, RtcControl, String), String> {
        let still_selected = || activity.load(Ordering::Acquire) == epoch
            && lease_epoch.load(Ordering::Acquire) == lease;
        let sdk = tauri::async_runtime::spawn_blocking(crate::video_bridge::load_packaged_minirtc)
            .await.map_err(|_| "无法检查 Android 视频组件")?
            .map_err(|_| "当前 Android 版本缺少已验证的视频组件")?;
        if !still_selected() { return Err("设备已切换".into()); }
        let (signals, provisioned) = if sdk.managed_supported() {
            let (signals, snapshot, turn) = RtcSignals::open_managed(endpoint, address, peer, session)
                .await.map_err(|_| "电脑端跨网远控不可用，请检查同源版本和临时连接配置")?;
            (signals, Some((snapshot, turn)))
        } else {
            let signals = RtcSignals::open(endpoint, address, peer, session).await
                .map_err(|_| "电脑端不支持这条原生远控链路")?;
            (signals, None)
        };
        let connection = signals.connection().clone();
        if provisioned.is_none() {
            let give_up = Instant::now() + Duration::from_millis(1200);
            while selected_lan(&connection).is_none() {
                if !still_selected() || connection.close_reason().is_some() || Instant::now() >= give_up {
                    connection.close(0u8.into(), b"paired media route unavailable");
                    return Err("当前原生视频未验证为局域网，无法连接".into());
                }
                tokio::time::sleep(Duration::from_millis(40)).await;
            }
        }
        if !still_selected() {
            connection.close(0u8.into(), b"viewer switched");
            return Err("设备已切换".into());
        }
        let generation = signals.generation.as_str().to_owned();
        let presentation = LivePresentationScope::from_selected(
            connection.clone(), peer, signals.session.clone(), signals.generation.clone(),
        ).map_err(|_| "RTC presentation scope ended")?;
        let options = DirectOptions {
            offerer: false, hardware: true, native_video: true, frame_rate: 30,
            quality: 1, degradation: 0, desktop_mode: 0,
            direct_start_bitrate_bps: 0, disable_receiver_padding_probing: false,
        };
        // P2pState has already verified the live selected client, resume
        // target and request ID; the host returned the reserved Core generation.
        let control = match provisioned {
            Some((snapshot, turn)) => unsafe {
                RtcControl::start_managed_granted(sdk, endpoint.id(), signals, options, snapshot, turn)
            },
            None => unsafe { RtcControl::start_granted(sdk, endpoint.id(), signals, options) },
        }.map_err(|_| "无法启动此已配对设备的原生视频")?;
        let slot = Arc::new(Self { lease, epoch, connection, activity, lease_epoch,
            presentation: std::sync::Mutex::new(Some(presentation)),
            live: AtomicBool::new(true), surface: OnceLock::new(), changed: Notify::new() });
        Ok((slot, control, generation))
    }

    fn report_current_presentation(
        self: &Arc<Self>, app: tauri::AppHandle, surface: Arc<RtcSurfaceSession>,
        epoch: u64, first: NativeWitnessMark,
    ) -> Option<CurrentProofSurface> {
        // Only the original SDK's current actual MediaCodec callback reaches
        // here. Never called by a WebView invoke, CPU post, or decoded event.
        if !recent_native_witness(first.system_nano) { return None; }
        let scope = self.presentation.lock().ok().and_then(|mut p| p.take())?;
        let (updates, mut latest) = tokio::sync::watch::channel(first);
        let owner = Arc::clone(self);
        tauri::async_runtime::spawn(async move {
            let still_visible = || owner.alive() && surface.epoch() == Ok(Some(epoch));
            use sunday_p2p::minirtc_presentation::PresentationMode;
            let current_first = || still_visible() && recent_native_witness(first.system_nano);
            let result = scope.acknowledge_continuous(
                epoch, PresentationMode::Control, current_first,
            ).await;
            let Some(mut receipt) = resolve_first_presentation(
                result, still_visible, || owner.end_current_presentation(&app, epoch),
            ) else { return; };
            if !still_visible() { return; }
            if let Some(token) = receipt.input_generation() {
                // Vue only receives the scoped input token. It never gets a
                // view heartbeat token or the ability to report a witness.
                let _ = app.emit_to("main", "sunday-remote-surface",
                    serde_json::json!({"handle": owner.lease, "kind":"native-input-ready",
                        "generation": receipt.generation().as_str(), "inputGeneration": token.as_str()}));
            }
            let spacing = Duration::from_millis(1300);
            let mut tick = tokio::time::interval_at(Instant::now() + spacing, spacing);
            tick.set_missed_tick_behavior(MissedTickBehavior::Skip);
            let mut sent = 1;
            while still_visible() {
                tokio::select! {
                    _ = owner.connection.closed() => break,
                    _ = tick.tick() => {
                        if latest.has_changed().is_err() { break; }
                        let mark = *latest.borrow_and_update();
                        if mark.sequence <= sent || !recent_native_witness(mark.system_nano) {
                            continue;
                        }
                        if receipt.renew(mark.sequence, || still_visible()
                            && recent_native_witness(mark.system_nano)).await.is_err()
                        { break; }
                        sent = mark.sequence;
                        // Keep extra margin above Core's one-second rate
                        // limit even after a slow acknowledgement.
                        tick.reset();
                    }
                }
            }
            owner.end_current_presentation(&app, epoch);
        });
        Some(CurrentProofSurface { epoch, newest: first, updates })
    }

    pub fn run(self: Arc<Self>, mut control: RtcControl, app: tauri::AppHandle) {
        tauri::async_runtime::spawn(async move {
            let wake = control.wakeup();
            let mut timer = interval(Duration::from_millis(25));
            timer.set_missed_tick_behavior(MissedTickBehavior::Skip);
            let mut submitted_format = None;
            let mut proof_surface: Option<CurrentProofSurface> = None;
            while self.alive() {
                if control.react().await.is_err() { break; }
                let picture = control.take_picture();
                if let Some(surface) = self.surface.get() {
                    match surface.epoch() {
                        Ok(Some(epoch)) => {
                            if proof_surface.as_ref().is_some_and(|current| current.epoch != epoch) {
                                // Never carry an old readiness token across a
                                // replaced Activity or Surface on this lease.
                                break;
                            }
                            if let Some(sample) = surface.take_rendered(epoch) {
                                // Read the existing validated render token
                                // before submitting a newer one can retire it.
                                if recent_native_witness(sample.platform_system_nano) {
                                    if let Some(current) = proof_surface.as_mut() {
                                        if sample.platform_system_nano > current.newest.system_nano {
                                            let Some(sequence) = current.newest.sequence.checked_add(1) else { break; };
                                            current.newest = NativeWitnessMark {
                                                sequence, system_nano: sample.platform_system_nano,
                                            };
                                            current.updates.send_replace(current.newest);
                                        }
                                    } else {
                                        let first = NativeWitnessMark { sequence: 1,
                                            system_nano: sample.platform_system_nano };
                                        let _ = app.emit_to("main", "sunday-remote-surface",
                                            serde_json::json!({"handle":self.lease,
                                                "kind":"native-rendered-qualification",
                                                "codecOutputPtsUs":sample.codec_output_pts_us,
                                                "platformSystemNano":sample.platform_system_nano}));
                                        proof_surface = self.report_current_presentation(
                                            app.clone(), Arc::clone(surface), epoch, first,
                                        );
                                    }
                                }
                            }
                            if let Some(picture) = picture {
                                let size = (picture.width, picture.height);
                                if !self.alive() { break; }
                                let Ok(mode) = surface.submit(epoch, picture) else { break; };
                                if mode == AndroidPictureOutput::SoftwareNv12 && proof_surface.is_some() {
                                    // Software posting cannot retain the old
                                    // MediaCodec Surface's input authority.
                                    break;
                                }
                                if submitted_format != Some((size, mode)) {
                                    submitted_format = Some((size, mode));
                                    let presenter = match mode {
                                        AndroidPictureOutput::MediaCodec => "mediacodec",
                                        AndroidPictureOutput::SoftwareNv12 => "software-nv12",
                                    };
                                    // Real destination buffer submission and
                                    // size; never a rendered-frame ACK.
                                    let _ = app.emit_to("main", "sunday-remote-surface",
                                        serde_json::json!({"handle":self.lease,"kind":"submitted",
                                            "width":size.0,"height":size.1,"presenter":presenter}));
                                }
                            }
                        }
                        Ok(None) if proof_surface.is_some() => break,
                        Ok(None) => (),
                        Err(_) => break,
                    }
                }
                tokio::select! { _ = self.changed.notified() => (),
                    _ = wake.notified() => (), _ = timer.tick() => () }
            }
            let ended = self.stop_once();
            control.revoke();
            // Explicit stop or selection replacement already owns teardown.
            // Only an unexpected end of this still-selected generation reaches
            // the existing viewer retry path; the payload keeps its old handle.
            if ended { self.emit_current_terminal(&app); }
        });
    }
}

impl Drop for RtcSelected {
    fn drop(&mut self) { self.stop(); }
}


#[cfg(test)]
mod tests {
    use super::{presentation_end_matches, resolve_first_presentation};
    use std::cell::Cell;

    #[test]
    fn live_hardware_proof_failure_requests_one_media_end_without_input() {
        let attempts = Cell::new(0);
        let result = resolve_first_presentation(Err::<&str, _>("proof timed out"), || true,
            || attempts.set(attempts.get() + 1));
        assert_eq!(result, None);
        assert_eq!(attempts.get(), 1);
    }

    #[test]
    fn obsolete_hardware_receipts_neither_unlock_nor_restart_the_new_surface() {
        for receipt in [Ok("retired receipt"), Err("old proof failed")] {
            assert_eq!(resolve_first_presentation(receipt, || false,
                || panic!("an obsolete proof requested media restart")), None);
        }
        assert!(!presentation_end_matches(41, Some(42)));
        assert!(!presentation_end_matches(41, None));
    }

    #[test]
    fn fresh_receipt_unblocks_only_its_current_generation() {
        assert_eq!(resolve_first_presentation(Ok::<_, ()>("current receipt"), || true,
            || panic!("successful current proof requested restart")), Some("current receipt"));
        assert!(presentation_end_matches(42, Some(42)));
    }

    #[test]
    fn software_without_a_hardware_receipt_has_no_proof_restart_request() {
        assert!(!presentation_end_matches(0, Some(42)));
        assert!(!presentation_end_matches(0, Some(0)));
    }
}
