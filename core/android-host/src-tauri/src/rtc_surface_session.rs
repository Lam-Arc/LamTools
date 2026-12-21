//! The one Android viewer surface, driven by an original MiniRTC decoder token.
//! There is no Java decoder, media connection, picture proof, or input authority here.
//! user:“最后只交给我一套功能，不需要有其他冗余”+(继续使用既有远控界面及其唯一 Surface)。
#![cfg(all(target_os = "android", target_arch = "aarch64"))]

use crate::remote_video_surface::{self as surface, Rect, SurfaceSink};
use jni::{objects::JObject, sys::jobject, JNIEnv};
use std::{ffi::c_void, ptr::NonNull, sync::Arc};
use sunday_p2p::minirtc_render::{AndroidPictureOutput, AndroidRenderedWitness, SdkPicture};

pub(crate) type Live = Arc<dyn Fn() -> bool + Send + Sync>;

#[link(name = "android")]
extern "C" {
    fn ANativeWindow_fromSurface(env: *mut jni::sys::JNIEnv, surface: jobject) -> *mut c_void;
    fn ANativeWindow_release(window: *mut c_void);
}

pub(super) struct OwnedWindow(NonNull<c_void>);
// Android's acquired native reference is not tied to the JNI thread or local
// Java object. SurfaceSink serializes every use, detach, and release.
unsafe impl Send for OwnedWindow {}

impl OwnedWindow {
    pub(super) fn from_surface(env: &JNIEnv<'_>, surface: &JObject<'_>) -> Option<Self> {
        if surface.is_null() {
            return None;
        }
        // The object is the live SurfaceHolder callback argument. This API
        // acquires an independent reference, paired exactly once in Drop.
        NonNull::new(unsafe { ANativeWindow_fromSurface(env.get_raw(), surface.as_raw()) })
            .map(Self)
    }
}
impl Drop for OwnedWindow {
    fn drop(&mut self) {
        unsafe { ANativeWindow_release(self.0.as_ptr()) }
    }
}

// Sole owner of the exact ANativeWindow / token pair under the common
// SurfaceSink state lock. Keep one already-consumed token to detach the SDK
// codec to its placeholder on destruction, including after a successful submit.
pub(super) struct SdkOutput {
    live: Live,
    window: Option<OwnedWindow>,
    last_token: Option<(u64, SdkPicture)>,
}

impl SdkOutput {
    pub(super) fn new(live: Live) -> Self {
        Self {
            live,
            window: None,
            last_token: None,
        }
    }
    pub(super) fn live(&self) -> bool {
        std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| (self.live)())).unwrap_or(false)
    }
    pub(super) fn attach(&mut self, window: OwnedWindow) -> bool {
        if !self.live() || self.window.is_some() {
            return false;
        }
        self.window = Some(window);
        true
    }
    pub(super) fn submit(
        &mut self, epoch: u64, mut token: SdkPicture,
    ) -> Result<AndroidPictureOutput, &'static str> {
        if !self.live() || epoch == 0 {
            return Err("RTC surface grant ended");
        }
        let window = self.window.as_ref().ok_or("RTC surface not attached")?.0.as_ptr();
        let mode = token.android_output().ok_or("Unsupported SDK picture format")?;
        match mode {
            AndroidPictureOutput::MediaCodec => {
                if !unsafe { token.submit_android_for_epoch(window, epoch) } {
                    let _ = unsafe { token.submit_android_for_epoch(std::ptr::null_mut(), epoch) };
                    self.detach();
                    return Err("RTC native decoder did not accept the Surface submission");
                }
                // The next observation may contain a decoder-rendered
                // callback. Merely queueing this buffer is never that event.
                self.last_token = Some((epoch, token));
            }
            AndroidPictureOutput::SoftwareNv12 => {
                // Same Surface, same generation. Match the original app:
                // return an existing MediaCodec producer to its placeholder
                // before locking the application's Surface as a CPU producer.
                if let Some((owner_epoch, mut native)) = self.last_token.take() {
                    if owner_epoch != epoch ||
                        !unsafe { native.submit_android_for_epoch(std::ptr::null_mut(), epoch) } {
                        return Err("Could not detach old RTC Surface producer");
                    }
                }
                if !self.live() || !unsafe { token.post_android_software(window) } {
                    return Err("RTC software picture did not post to the Surface");
                }
                // Never manufacture a MediaCodec callback/PTS or input
                // authority from ANativeWindow_unlockAndPost.
            }
        }
        Ok(mode)
    }

    pub(super) fn take_rendered(&mut self, epoch: u64) -> Option<AndroidRenderedWitness> {
        if !self.live() || self.window.is_none() { return None; }
        let (owner_epoch, token) = self.last_token.as_mut()?;
        if *owner_epoch != epoch { return None; }
        token.take_android_rendered(epoch)
    }

    pub(super) fn detach(&mut self) {
        if let Some((epoch, mut previous)) = self.last_token.take() {
            let _ = unsafe { previous.submit_android_for_epoch(std::ptr::null_mut(), epoch) };
        }
        drop(self.window.take());
    }
}
impl Drop for SdkOutput {
    fn drop(&mut self) {
        self.detach();
    }
}

// Construct only from the existing authorized VideoSlot, on the same handle.
// The callback must be a cheap, non-reentrant read of exact lease/generation
// authorization, e.g. atomics; never acquire the incoming VideoSlot mutex.
pub(crate) struct RtcSurfaceSession {
    sink: Arc<SurfaceSink>,
}
impl RtcSurfaceSession {
    pub(crate) fn bind(lease: u64, rect: Rect, live: Live) -> Result<Self, &'static str> {
        if !valid_rect(rect) {
            return Err("RTC viewer bounds invalid");
        }
        let sdk = SdkOutput::new(live);
        if !sdk.live() || lease == 0 {
            return Err("RTC surface grant ended");
        }
        let this = Self {
            sink: SurfaceSink::create_sdk(lease, sdk)?,
        };
        this.update_bounds(rect)?;
        Ok(this)
    }
    pub(crate) fn update_bounds(&self, rect: Rect) -> Result<(), &'static str> {
        self.epoch()?;
        if !valid_rect(rect) {
            return Err("RTC viewer bounds invalid");
        }
        if !surface::bind_sdk(self.sink.lease, rect)? {
            return Err("RTC Surface unavailable");
        }
        Ok(())
    }
    pub(crate) fn epoch(&self) -> Result<Option<u64>, &'static str> {
        self.sink.sdk_epoch()
    }
    pub(crate) async fn wait_ready(&self) -> Result<u64, &'static str> {
        tokio::time::timeout(std::time::Duration::from_millis(1500), async {
            loop {
                let signal = self.sink.changed.notified();
                tokio::pin!(signal);
                signal.as_mut().enable();
                if let Some(epoch) = self.epoch()? {
                    return Ok(epoch);
                }
                signal.await;
            }
        })
        .await
        .map_err(|_| "RTC Surface creation timed out")?
    }
    // Let the owner terminate its SDK/authorization stream on pause, stop or
    // Surface destruction even if the viewer no longer receives any pictures.
    // The owner must also select its own asynchronous session revocation/close.
    pub(crate) async fn wait_ended(&self, epoch: u64) {
        loop {
            let signal = self.sink.changed.notified();
            tokio::pin!(signal);
            signal.as_mut().enable();
            if self.epoch() != Ok(Some(epoch)) {
                return;
            }
            signal.await;
        }
    }
    // A pending token bound to a previous epoch is never retagged to a
    // replacement surface; callers pass the observed epoch explicitly.
    pub(crate) fn submit(
        &self, epoch: u64, picture: SdkPicture,
    ) -> Result<AndroidPictureOutput, &'static str> {
        self.sink.submit_sdk(epoch, picture)
    }

    pub(crate) fn take_rendered(&self, epoch: u64) -> Option<AndroidRenderedWitness> {
        self.sink.take_sdk_rendered(epoch)
    }

    pub(crate) fn close(&self) {
        if self.sink.finish() {
            surface::unbind(self.sink.lease);
        }
    }
}
fn valid_rect(rect: Rect) -> bool {
    rect.left >= 0
        && rect.top >= 0
        && rect.width > 0
        && rect.height > 0
        && rect.left.checked_add(rect.width).is_some()
        && rect.top.checked_add(rect.height).is_some()
}
impl Drop for RtcSurfaceSession {
    fn drop(&mut self) {
        self.close();
    }
}
