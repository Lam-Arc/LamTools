use std::sync::{
    atomic::{AtomicU64, AtomicU8, Ordering},
    Arc,
};
use sunday_p2p::iroh::{Endpoint, EndpointAddr, EndpointId};
use sunday_p2p::native_media_wire::{MediaId, PaintAckPort, PaintReceipt, ViewerPipe};
use tokio::sync::Mutex;

#[cfg(all(target_os = "android", target_arch = "aarch64"))]
pub(crate) fn load_packaged_minirtc() -> Result<
    Arc<sunday_p2p::minirtc_session::SessionApi>,
    sunday_p2p::minirtc_loader::LoadError,
> {
    use std::sync::Mutex;
    use sunday_p2p::{minirtc_loader::{ExactModule, LoadError}, minirtc_session::SessionApi};
    static EXACT: Mutex<Option<Arc<SessionApi>>> = Mutex::new(None);
    // Called on a blocking worker. The package is immutable in this process;
    // pay one full SHA read after the first successful bind, not every rejoin.
    let mut exact = EXACT.lock().map_err(|_| LoadError::LoadFailed)?;
    if let Some(bound) = exact.as_ref() { return Ok(Arc::clone(bound)); }
    let path = crate::runtime::packaged_native_lib_dir().ok_or(LoadError::NotPackaged)?;
    // No sharing room, env or user path ever supplies the native SDK here.
    let vm = crate::remote_video_surface::java_vm().ok_or(LoadError::AndroidInitializationFailed)?;
    let module = unsafe { ExactModule::from_package_manager_root(path) }?;
    // dlopen does not call JNI_OnLoad. The pinned MiniRTC needs the actual
    // Activity JVM for codec enumeration and its MediaCodec producer Surface.
    let sdk = unsafe { module.bind_android_session(vm) }?;
    *exact = Some(Arc::clone(&sdk));
    Ok(sdk)
}

// No normal invocation or IPC exposes this opt-in local observer.
pub(crate) type QaReceiveObserver = Arc<dyn Fn(&str, u64, usize, std::time::Instant) + Send + Sync>;

pub(crate) struct Selected {
    #[cfg(target_os = "android")]
    pub(crate) generation: String,
    #[cfg(target_os = "android")]
    surface_sink: std::sync::OnceLock<Arc<crate::remote_video_surface::SurfaceSink>>,
    renderer: AtomicU8,

    qa_generation: Option<String>,
    lease: u64,
    pub(crate) epoch: u64,
    pub(crate) video: Mutex<ViewerPipe>,
    pub(crate) control: PaintAckPort,
}

impl Selected {
    fn stop(&self) {
        #[cfg(target_os = "android")]
        if let Some(sink) = self.surface_sink.get() {
            sink.finish();
            crate::remote_video_surface::unbind(self.lease);
        }
        self.control.close();
    }
}

enum ActiveVideo {
    Encoded(Arc<Selected>),
    #[cfg(all(target_os = "android", target_arch = "aarch64"))]
    Rtc(Arc<crate::rtc_selected::RtcSelected>),
}
impl ActiveVideo {
    fn encoded(&self) -> Option<&Arc<Selected>> {
        match self {
            Self::Encoded(active) => Some(active),
            #[cfg(all(target_os = "android", target_arch = "aarch64"))]
            Self::Rtc(_) => None,
        }
    }
    fn stop(&self) {
        match self {
            Self::Encoded(active) => active.stop(),
            #[cfg(all(target_os = "android", target_arch = "aarch64"))]
            Self::Rtc(active) => active.stop(),
        }
    }
}

#[derive(Default)]
pub struct VideoSlot {
    current: Mutex<Option<ActiveVideo>>,
    lease: Arc<AtomicU64>,
    qa_receive: Option<QaReceiveObserver>,
}

impl VideoSlot {
    #[allow(dead_code)]
    pub(crate) fn with_qa_receiver(qa_receive: QaReceiveObserver) -> Self {
        Self { qa_receive: Some(qa_receive), ..Self::default() }
    }

    pub async fn open(
        &self,
        endpoint: &Endpoint,
        address: EndpointAddr,
        peer: EndpointId,
        session: MediaId,
        epoch: u64,
        activity: &AtomicU64,
        trace_enabled: bool,
    ) -> Result<serde_json::Value, String> {
        let _ = trace_enabled;
        if activity.load(Ordering::SeqCst) != epoch {
            return Err("设备已切换".into());
        }
        let lease = {
            let mut current = self.current.lock().await;
            if activity.load(Ordering::SeqCst) != epoch {
                return Err("设备已切换".into());
            }
            let lease = self.lease.fetch_add(1, Ordering::SeqCst) + 1;
            if let Some(old) = current.take() {
                old.stop();
            }
            lease
        };
        let pipe = ViewerPipe::open(endpoint, address, peer, session.clone())
            .await
            .map_err(|_| "这台已配对设备的视频暂不可用".to_owned())?;
        let generation = pipe.generation.as_str().to_owned();
        let control = pipe.acknowledger();
        let mut current = self.current.lock().await;
        if self.lease.load(Ordering::SeqCst) != lease || activity.load(Ordering::SeqCst) != epoch {
            return Err("设备已切换".into());
        }
        *current = Some(ActiveVideo::Encoded(Arc::new(Selected {
            qa_generation: self.qa_receive.as_ref().map(|_| generation.clone()),
            #[cfg(target_os = "android")]
            generation: generation.clone(),
            #[cfg(target_os = "android")]
            surface_sink: std::sync::OnceLock::new(),
            renderer: AtomicU8::new(0),
            lease,
            epoch,
            video: Mutex::new(pipe),
            control,
        })));
        Ok(serde_json::json!({
            "peer": peer.to_string(), "session": session.as_str(), "generation": generation, "handle": lease,
        }))
    }

    #[cfg(all(target_os = "android", target_arch = "aarch64"))]
    pub async fn open_rtc(
        &self, endpoint: &Endpoint, address: EndpointAddr, peer: EndpointId,
        session: MediaId, epoch: u64, activity: Arc<AtomicU64>, app: tauri::AppHandle,
    ) -> Result<serde_json::Value, String> {
        let lease = {
            let mut current = self.current.lock().await;
            if activity.load(Ordering::SeqCst) != epoch { return Err("设备已切换".into()); }
            let lease = self.lease.fetch_add(1, Ordering::SeqCst) + 1;
            if let Some(old) = current.take() { old.stop(); }
            lease
        };
        let (rtc, control, generation) = crate::rtc_selected::RtcSelected::open(
            endpoint, address, peer, session.clone(), lease, epoch, activity.clone(), self.lease.clone(),
        ).await?;
        let mut current = self.current.lock().await;
        if self.lease.load(Ordering::SeqCst) != lease || activity.load(Ordering::SeqCst) != epoch {
            return Err("设备已切换".into());
        }
        *current = Some(ActiveVideo::Rtc(rtc.clone()));
        rtc.run(control, app);
        Ok(serde_json::json!({"peer":peer.to_string(),"session":session.as_str(),
            "generation":generation,"handle":lease,"backend":"minirtc"}))
    }

    async fn selected(&self, lease: u64, activity: &AtomicU64) -> Result<Arc<Selected>, String> {
        let active = self.current.lock().await;
        active
            .as_ref()
            .and_then(ActiveVideo::encoded)
            .filter(|state| {
                state.lease == lease
                    && self.lease.load(Ordering::SeqCst) == lease
                    && activity.load(Ordering::SeqCst) == state.epoch
            })
            .cloned()
            .ok_or_else(|| "视频已结束".to_owned())
    }

    pub async fn next(
        &self,
        lease: u64,
        activity: &AtomicU64,
    ) -> Result<tauri::ipc::Response, String> {
        let selected = self.selected(lease, activity).await?;
        let _ = selected.renderer.compare_exchange(0, 1, Ordering::SeqCst, Ordering::SeqCst);
        if selected.renderer.load(Ordering::SeqCst) != 1 {
            return Err("Native Surface owns this reader".into());
        }
        let result = {
            let mut reader = selected.video.try_lock().map_err(|_| "已有视频读取")?;
            let result = reader.next_frame().await;
            result
        };
        self.selected(lease, activity).await?;
        match result {
            Ok(bytes) => {
                if let (Some(note), Some(generation)) = (&self.qa_receive, &selected.qa_generation) {
                    // next_frame already checked SCV2 framing, length, peer and media generation.
                    if let (Some(n), Some(stamp)) = (bytes.len().checked_sub(33), bytes.get(8..16)) {
                        if n > 0 && self.lease.load(Ordering::SeqCst) == lease
                            && activity.load(Ordering::SeqCst) == selected.epoch
                        {
                            let mut be = [0; 8];
                            be.copy_from_slice(stamp);
                            let observed = std::time::Instant::now();
                            let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                                note(generation, u64::from_be_bytes(be), n, observed);
                            }));
                        }
                    }
                }
                Ok(tauri::ipc::Response::new(bytes))
            }
            Err(error) if error.is::<sunday_p2p::native_media_wire::MediaTransportInterrupted>() => {
                self.close(Some(lease)).await;
                Ok(tauri::ipc::Response::new(Vec::<u8>::new()))
            }
            Err(_) => {
                self.close(Some(lease)).await;
                Err("视频数据不兼容或组件不可用".into())
            }
        }
    }

    pub async fn drawn(
        &self,
        lease: u64,
        receipt: &str,
        activity: &AtomicU64,
    ) -> Result<bool, String> {
        let proof = PaintReceipt::from_hex(receipt).map_err(|_| "视频首帧无效")?;
        let selected = self.selected(lease, activity).await?;
        if selected.renderer.load(Ordering::SeqCst) == 2 {
            return Err("Native Surface owns the paint proof".into());
        }
        let result = selected
            .control
            .drawn(proof)
            .await
            .map_err(|_| "视频已结束")?;
        self.selected(lease, activity).await?;
        Ok(result)
    }

    #[cfg(target_os = "android")]
    pub(crate) async fn bind_surface(
        &self,
        lease: u64,
        activity: Arc<AtomicU64>,
        rect: crate::remote_video_surface::Rect,
        app: tauri::AppHandle,
    ) -> Result<(), String> {
        use crate::{remote_video_surface as output, surface_session::SurfaceRun};
        // Keep current locked while selecting exactly one permanently attached
        // renderer for this lease. Layout updates do not start a second reader.
        let selected = self.current.lock().await;
        #[cfg(target_arch = "aarch64")]
        if let Some(ActiveVideo::Rtc(rtc)) = selected.as_ref() {
            return if rtc.lease == lease && self.lease.load(Ordering::SeqCst) == lease
                && activity.load(Ordering::SeqCst) == rtc.epoch {
                rtc.bind(rect)
            } else { Err("视频已结束".into()) };
        }
        let slot = selected
            .as_ref()
            .and_then(ActiveVideo::encoded)
            .filter(|slot| slot.lease == lease && self.lease.load(Ordering::SeqCst) == lease
                && activity.load(Ordering::SeqCst) == slot.epoch)
            .ok_or("Video session ended")?;
        match slot.renderer.compare_exchange(0, 2, Ordering::SeqCst, Ordering::SeqCst) {
            Ok(_) => {
                if !output::supports_avc() {
                    return Err("Android AVC decoder unavailable".into());
                }
                let sink = output::SurfaceSink::create(lease);
                if slot.surface_sink.set(Arc::clone(&sink)).is_err() {
                    return Err("Video surface already selected".into());
                }
                if !output::bind(lease, rect)? {
                    sink.finish();
                    return Err("Android video Surface unavailable".into());
                }
                SurfaceRun { selected: Arc::clone(slot), sink, activity, app }.start();
                Ok(())
            }
            Err(2) if slot.surface_sink.get().is_some_and(|sink| sink.epoch().is_ok()) => {
                if output::bind(lease, rect)? { Ok(()) }
                else { Err("Android video Surface unavailable".into()) }
            }
            Err(_) => Err("A different renderer already owns this video stream".into()),
        }
    }

    pub async fn close(&self, only: Option<u64>) {
        let mut current = self.current.lock().await;
        if only.is_some_and(|lease| self.lease.load(Ordering::SeqCst) != lease) {
            return;
        }
        self.lease.fetch_add(1, Ordering::SeqCst);
        if let Some(active) = current.take() {
            active.stop();
        }
    }
}
