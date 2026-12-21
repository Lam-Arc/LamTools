//! Latest decoded-picture handoff for the pinned MiniRTC viewer adapter.
//!
//! user:「完全参照 crossdesk 完全复刻到 sunday 内实现远程桌面功能」
//! (Bound only decoded output here. Do not discard compressed interframes or
//! use display-queue pressure to recreate the media connection.)

use std::sync::{Condvar, Mutex, MutexGuard};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SurfaceEpoch(u64);

#[derive(Default)]
struct Slot<T> {
    epoch: Option<SurfaceEpoch>,
    pending: Option<T>,
}

/// One pending decoded picture, in addition to any picture currently being
/// submitted. No access is granted by this type: the session owner must
/// validate the current peer and presentation grant before publishing.
pub struct LatestPicture<T> {
    render_gate: Mutex<u64>,
    picture_ready: Condvar,
    slot: Mutex<Slot<T>>,
}

impl<T> Default for LatestPicture<T> {
    fn default() -> Self {
        Self {
            render_gate: Mutex::new(0),
            picture_ready: Condvar::new(),
            slot: Mutex::new(Slot {
                epoch: None,
                pending: None,
            }),
        }
    }
}

// Poison must not allow a picture through after a failed renderer or transition.
fn lock<T>(m: &Mutex<T>) -> Option<MutexGuard<'_, T>> {
    m.lock().ok()
}

impl<T> LatestPicture<T> {
    /// Attach the new native surface while the submit gate is held. Old
    /// decoder callbacks are rejected throughout attachment and after it.
    /// The closure must not re-enter bind/unbind/submit_next.
    pub fn bind(&self, attach: impl FnOnce() -> bool) -> Option<SurfaceEpoch> {
        let mut generation = lock(&self.render_gate)?;
        let next = generation.checked_add(1)?;
        *generation = next;
        let old = {
            let mut slot = lock(&self.slot)?;
            slot.epoch = None;
            slot.pending.take()
        };
        self.picture_ready.notify_all();
        drop(old);
        if !attach() {
            return None;
        }
        let epoch = SurfaceEpoch(next);
        lock(&self.slot)?.epoch = Some(epoch);
        Some(epoch)
    }

    /// Detach only the named binding. A late platform event for a previous
    /// surface must not blank a subsequent binding. Platform teardown runs
    /// under the same gate as native submit, with the decoder queue unlocked.
    pub fn unbind(&self, epoch: SurfaceEpoch, detach: impl FnOnce()) -> bool {
        let Some(_gate) = lock(&self.render_gate) else {
            return false;
        };
        let Some(mut slot) = lock(&self.slot) else {
            return false;
        };
        if slot.epoch != Some(epoch) {
            return false;
        }
        slot.epoch = None;
        let old = slot.pending.take();
        drop(slot);
        self.picture_ready.notify_all();
        drop(old);
        detach();
        true
    }
    /// Called with the epoch captured when the decoder callback was installed,
    /// not a freshly read epoch. Does not take the render gate.
    pub fn publish(&self, epoch: SurfaceEpoch, frame: T) -> bool {
        let Some(mut slot) = lock(&self.slot) else {
            return false;
        };
        if slot.epoch != Some(epoch) {
            return false;
        }
        let old = slot.pending.replace(frame);
        drop(slot);
        self.picture_ready.notify_one();
        drop(old);
        true
    }

    /// Wait on the sole render worker without polling. Unbinding the named
    /// surface ends the wait. A 'true' result is only permission to try the
    /// next submit; binding may be invalidated before submit takes its gate.
    pub fn wait_for_picture(&self, epoch: SurfaceEpoch) -> bool {
        let Some(slot) = lock(&self.slot) else {
            return false;
        };
        let Ok(slot) = self.picture_ready.wait_while(slot, |slot| {
            slot.epoch == Some(epoch) && slot.pending.is_none()
        }) else {
            return false;
        };
        slot.epoch == Some(epoch) && slot.pending.is_some()
    }
    /// Call only from the named presentation worker. Rebind/unbind cannot
    /// interleave with its native submit callback, but decoding can publish
    /// again concurrently. Returning a result is not a physical-present ACK.
    /// The callback must not re-enter bind, unbind, or submit_next.
    pub fn submit_next<R>(&self, epoch: SurfaceEpoch, submit: impl FnOnce(T) -> R) -> Option<R> {
        let _gate = lock(&self.render_gate)?;
        let frame = {
            let mut slot = lock(&self.slot)?;
            if slot.epoch != Some(epoch) {
                return None;
            }
            slot.pending.take()?
        };
        Some(submit(frame))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{mpsc, Arc};
    use std::thread;
    use std::time::Duration;

    #[test]
    fn stalled_surface_draws_latest_not_every_queued_picture() {
        let handoff = Arc::new(LatestPicture::default());
        let epoch = handoff.bind(|| true).unwrap();
        assert!(handoff.publish(epoch, 1));

        let (entered, in_submit) = mpsc::sync_channel(0);
        let (release, wait) = mpsc::sync_channel(0);
        let draw = Arc::clone(&handoff);
        let worker = thread::spawn(move || {
            draw.submit_next(epoch, |picture| {
                entered.send(()).unwrap();
                wait.recv_timeout(Duration::from_secs(4)).unwrap();
                picture
            })
        });
        in_submit.recv_timeout(Duration::from_secs(4)).unwrap();
        // No need to wait on submit; the decoder can replace the pending slot.
        for picture in [2, 3, 4] {
            assert!(handoff.publish(epoch, picture));
        }
        release.send(()).unwrap();
        assert_eq!(worker.join().unwrap(), Some(1));
        assert_eq!(handoff.submit_next(epoch, |picture| picture), Some(4));
        assert_eq!(handoff.submit_next(epoch, |picture| picture), None);
    }

    #[test]
    fn render_waiter_wakes_for_output_and_then_stops_on_detach() {
        let handoff = Arc::new(LatestPicture::default());
        let epoch = handoff.bind(|| true).unwrap();
        let viewer = Arc::clone(&handoff);
        let (progress, done) = mpsc::sync_channel(0);
        let worker = thread::spawn(move || {
            assert!(viewer.wait_for_picture(epoch));
            progress
                .send(viewer.submit_next(epoch, |picture| picture))
                .unwrap();
            assert!(!viewer.wait_for_picture(epoch));
            progress.send(None).unwrap();
        });
        assert!(handoff.publish(epoch, 1));
        assert_eq!(done.recv_timeout(Duration::from_secs(4)).unwrap(), Some(1));
        assert!(handoff.unbind(epoch, || {}));
        assert_eq!(done.recv_timeout(Duration::from_secs(4)).unwrap(), None);
        worker.join().unwrap();
    }
    #[test]
    fn failed_surface_attachment_invalidates_old_frame_without_enabling_new() {
        let handoff = LatestPicture::default();
        let old = handoff.bind(|| true).unwrap();
        assert!(handoff.publish(old, 7));
        assert_eq!(
            handoff.bind(|| {
                assert!(!handoff.publish(old, 8));
                false
            }),
            None
        );
        assert_eq!(handoff.submit_next(old, |v| v), None);
        assert!(!handoff.unbind(old, || panic!("old retired binding")));
        let active = handoff.bind(|| true).unwrap();
        assert!(handoff.publish(active, 9));
        assert_eq!(handoff.submit_next(active, |v| v), Some(9));
    }
    #[test]
    fn late_picture_and_detach_cannot_touch_next_surface() {
        let handoff = LatestPicture::default();
        let old = handoff.bind(|| true).unwrap();
        assert!(handoff.publish(old, 100));
        let current = handoff.bind(|| true).unwrap();
        assert!(!handoff.unbind(old, || panic!("stale surface teardown")));
        assert!(!handoff.publish(old, 200));
        assert_eq!(handoff.submit_next(current, |v| v), None);
        assert!(handoff.publish(current, 300));
        assert_eq!(handoff.submit_next(old, |v| v), None);
        assert_eq!(handoff.submit_next(current, |v| v), Some(300));
        assert!(handoff.unbind(current, || {}));
        assert!(!handoff.publish(current, 400));
    }
}

/// ABI view presented by the pinned SDK shim. Its storage and native
/// reference are borrowed for the duration of the decoded callback.
#[repr(C)]
pub struct CallbackPictureV1 {
    size: usize,
    nv12: *const u8,
    width: u32,
    height: u32,
    captured_us: u64,
    received_us: u64,
    decoded_us: u64,
    native_frame: *const std::ffi::c_void,
}

#[repr(C)]
pub struct OpaquePicture {
    _private: [u8; 0],
}

type Retain = unsafe extern "C" fn(*const CallbackPictureV1) -> *mut OpaquePicture;
type Release = unsafe extern "C" fn(*mut OpaquePicture);
type CopyNv12 = unsafe extern "C" fn(*const OpaquePicture, *mut u8, usize) -> i32;
type Render = unsafe extern "C" fn(*mut OpaquePicture, *mut std::ffi::c_void) -> i32;

#[derive(Clone, Copy)]
pub struct AndroidRenderQualification {
    pub submit: unsafe extern "C" fn(*mut OpaquePicture, *mut std::ffi::c_void, u64) -> i32,
    pub take: unsafe extern "C" fn(*mut OpaquePicture, u64, *mut i64, *mut i64) -> i32,
    pub software: Option<AndroidSoftwareSurface>,
}

#[derive(Clone, Copy)]
pub struct AndroidSoftwareSurface {
    pub kind: unsafe extern "C" fn(*const OpaquePicture) -> i32,
    pub post_nv12: unsafe extern "C" fn(*const OpaquePicture, *mut std::ffi::c_void) -> i32,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum AndroidPictureOutput {
    MediaCodec,
    SoftwareNv12,
}

/// From the decoder's actual frame-rendered notification, never from submit,
/// the viewer clock, or a Java MediaCodec in a different decoder path.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct AndroidRenderedWitness {
    pub codec_output_pts_us: i64,
    pub platform_system_nano: i64,
}

/// Stable C functions from the vetted SDK library; its lifetime is held
/// through every frame. The loader is responsible for exact build/ABI checks.
pub struct PictureApi {
    retain: Retain,
    release: Release,
    copy_nv12: CopyNv12,
    render: Render,
    android_qualification: Option<AndroidRenderQualification>,
    _module: std::sync::Arc<dyn Send + Sync>,
}

impl PictureApi {
    /// # Safety
    /// All symbols must come from the same checked Sunday MiniRTC ABI, and
    /// 'module' must keep their containing library loaded until it is dropped.
    /// The pinned shim's retained pictures may be transferred between the
    /// decoder callback and the one render thread.
    pub unsafe fn new(
        retain: Retain,
        release: Release,
        copy_nv12: CopyNv12,
        render: Render,
        module: std::sync::Arc<dyn Send + Sync>,
    ) -> Self {
        Self {
            retain,
            release,
            copy_nv12,
            render,
            android_qualification: None,
            _module: module,
        }
    }

    /// # Safety
    /// Both optional functions must come from the same exact pinned
    /// module as the existing retained picture ABI with the declared contract.
    pub(crate) unsafe fn with_android_qualification(
        mut self, qualification: Option<AndroidRenderQualification>,
    ) -> Self {
        self.android_qualification = qualification;
        self
    }

    /// # Safety
    /// The frame must be a live decoded callback from the same ABI; it may
    /// not be used after returning unless this operation has retained it.
    pub unsafe fn retain_picture(
        self: &std::sync::Arc<Self>,
        frame: &CallbackPictureV1,
    ) -> Option<SdkPicture> {
        if frame.width == 0 || frame.height == 0 {
            return None;
        }
        let picture = std::ptr::NonNull::new(unsafe { (self.retain)(frame) })?;
        Some(SdkPicture {
            picture,
            api: std::sync::Arc::clone(self),
            width: frame.width,
            height: frame.height,
            captured_us: frame.captured_us,
            received_us: frame.received_us,
            decoded_us: frame.decoded_us,
        })
    }
}

/// Owns exactly one shim reference. This is not an authorization or a
/// display receipt; it is the decoded frame token of its owner's video epoch.
pub struct SdkPicture {
    picture: std::ptr::NonNull<OpaquePicture>,
    api: std::sync::Arc<PictureApi>,
    pub width: u32,
    pub height: u32,
    pub captured_us: u64,
    pub received_us: u64,
    pub decoded_us: u64,
}

// The shim retains native storage across its callback and uses synchronized
// reference/codec state. No Sync: render mutates the owned native buffer.
unsafe impl Send for SdkPicture {}

impl SdkPicture {
    pub fn copy_nv12(&self, output: &mut [u8]) -> bool {
        if self.width % 2 != 0 || self.height % 2 != 0 {
            return false;
        }
        let expected = (self.width as usize)
            .checked_mul(self.height as usize)
            .and_then(|pixels| pixels.checked_add(pixels / 2));
        if expected != Some(output.len()) {
            return false;
        }
        unsafe {
            (self.api.copy_nv12)(self.picture.as_ptr(), output.as_mut_ptr(), output.len()) == 0
        }
    }

    /// # Safety
    /// A non-null 'window' is a live ANativeWindow owned by the requesting
    /// surface binding, called under its render gate. A null window detaches
    /// under that same gate. A successful submission is not a paint receipt.
    pub unsafe fn submit_android(&mut self, window: *mut std::ffi::c_void) -> bool {
        unsafe { (self.api.render)(self.picture.as_ptr(), window) == 0 }
    }

    /// # Safety
    /// The caller owns this exact Android Surface and current epoch, and
    /// serializes its submits/teardown. Lack of optional ABI means no witness.
    pub unsafe fn submit_android_for_epoch(
        &mut self, window: *mut std::ffi::c_void, epoch: u64,
    ) -> bool {
        if epoch == 0 { return false; }
        if let Some(qualifier) = self.api.android_qualification {
            unsafe { (qualifier.submit)(self.picture.as_ptr(), window, epoch) == 0 }
        } else {
            // Base ABI may still show a picture, but never reports presentation.
            unsafe { self.submit_android(window) }
        }
    }

    /// A native decoder buffer and CPU NV12 are alternative storage formats
    /// for the same authorized picture and Surface, not alternative streams.
    pub fn android_output(&self) -> Option<AndroidPictureOutput> {
        let software = self.api.android_qualification?.software?;
        match unsafe { (software.kind)(self.picture.as_ptr()) } {
            1 => Some(AndroidPictureOutput::MediaCodec),
            2 => Some(AndroidPictureOutput::SoftwareNv12),
            _ => None,
        }
    }

    /// # Safety
    /// The current admitted surface's ANativeWindow must remain owned for the
    /// call. A prior MediaCodec producer must be detached under that same gate.
    /// Success means posted to the buffer queue, not presented.
    pub unsafe fn post_android_software(&self, window: *mut std::ffi::c_void) -> bool {
        if window.is_null() || self.android_output() != Some(AndroidPictureOutput::SoftwareNv12) {
            return false;
        }
        let Some(software) = self.api.android_qualification.and_then(|q| q.software) else {
            return false;
        };
        unsafe { (software.post_nv12)(self.picture.as_ptr(), window) == 0 }
    }

    pub fn take_android_rendered(&mut self, epoch: u64) -> Option<AndroidRenderedWitness> {
        if epoch == 0 { return None; }
        let qualification = self.api.android_qualification?;
        if qualification.software.is_some() && self.android_output() != Some(AndroidPictureOutput::MediaCodec) {
            return None;
        }
        let (mut pts, mut nanos) = (-1, -1);
        let code = unsafe { (qualification.take)(self.picture.as_ptr(), epoch, &mut pts, &mut nanos) };
        (code == 1 && pts >= 0 && nanos > 0).then_some(AndroidRenderedWitness {
            codec_output_pts_us: pts, platform_system_nano: nanos,
        })
    }
}

impl Drop for SdkPicture {
    fn drop(&mut self) {
        unsafe { (self.api.release)(self.picture.as_ptr()) };
    }
}

/// Product FFI ownership drives lifetime across decoded callback→renderer.
#[cfg(test)]
mod ffi_tests {
    use super::*;
    use std::sync::{
        atomic::{AtomicUsize, Ordering},
        Arc,
    };

    struct Stub(Arc<AtomicUsize>);
    struct Guard;
    static DROPS: AtomicUsize = AtomicUsize::new(0);
    static CALLS: AtomicUsize = AtomicUsize::new(0);

    impl Drop for Guard {
        fn drop(&mut self) {
            DROPS.fetch_add(1, Ordering::SeqCst);
        }
    }

    unsafe extern "C" fn retain(_: *const CallbackPictureV1) -> *mut OpaquePicture {
        Box::into_raw(Box::new(Stub(Arc::new(AtomicUsize::new(0))))).cast()
    }
    unsafe extern "C" fn release(p: *mut OpaquePicture) {
        drop(unsafe { Box::from_raw(p.cast::<Stub>()) });
        CALLS.fetch_add(1, Ordering::SeqCst);
    }
    unsafe extern "C" fn copy(_: *const OpaquePicture, to: *mut u8, n: usize) -> i32 {
        if n != 6 {
            return -1;
        }
        unsafe { std::slice::from_raw_parts_mut(to, n) }.copy_from_slice(&[1, 2, 3, 4, 5, 6]);
        0
    }
    unsafe extern "C" fn render(p: *mut OpaquePicture, window: *mut std::ffi::c_void) -> i32 {
        let picture = unsafe { &*p.cast::<Stub>() };
        if window.is_null() {
            return 0;
        }
        if picture.0.fetch_add(1, Ordering::SeqCst) == 0 {
            0
        } else {
            -1
        }
    }

    #[test]
    fn software_post_is_a_buffer_submission_never_a_mediacodec_witness() {
        unsafe extern "C" fn software_token(f: *const CallbackPictureV1) -> *mut OpaquePicture {
            let output_kind = unsafe { (*f).captured_us as u8 };
            Box::into_raw(Box::new(output_kind)).cast()
        }
        unsafe extern "C" fn forget_token(p: *mut OpaquePicture) {
            drop(unsafe { Box::from_raw(p.cast::<u8>()) });
        }
        unsafe extern "C" fn kind(p: *const OpaquePicture) -> i32 {
            i32::from(unsafe { *p.cast::<u8>() })
        }
        unsafe extern "C" fn post(p: *const OpaquePicture, window: *mut std::ffi::c_void) -> i32 {
            if unsafe { kind(p) } == 2 && !window.is_null() { 0 } else { -1 }
        }
        unsafe extern "C" fn submit(_: *mut OpaquePicture, _: *mut std::ffi::c_void, _: u64) -> i32 {
            -1
        }
        // Deliberately over-eager library to prove CPU frames never reach
        // the codec-render callback API, even if the function returns 1.
        unsafe extern "C" fn take(_: *mut OpaquePicture, _: u64, pts: *mut i64, ns: *mut i64) -> i32 {
            unsafe { *pts = 17; *ns = 20; }
            1
        }
        let api = Arc::new(unsafe {
            PictureApi::new(software_token, forget_token, copy, render, Arc::new(()))
                .with_android_qualification(Some(AndroidRenderQualification {
                    submit, take, software: Some(AndroidSoftwareSurface { kind, post_nv12: post }),
                }))
        });
        let mut frame = CallbackPictureV1 {
            width: 16, height: 16, size: 0, nv12: std::ptr::null(),
            native_frame: std::ptr::null(), captured_us: 2, received_us: 3, decoded_us: 4,
        };
        let mut sentinel = 0u8;
        let window = std::ptr::from_mut(&mut sentinel).cast();
        let mut sw = unsafe { api.retain_picture(&frame) }.unwrap();
        assert_eq!(sw.android_output(), Some(AndroidPictureOutput::SoftwareNv12));
        assert!(!unsafe { sw.post_android_software(std::ptr::null_mut()) });
        assert!(unsafe { sw.post_android_software(window) });
        assert_eq!(sw.take_android_rendered(7), None);
        frame.captured_us = 1;
        let mut hw = unsafe { api.retain_picture(&frame) }.unwrap();
        assert_eq!(hw.android_output(), Some(AndroidPictureOutput::MediaCodec));
        assert!(!unsafe { hw.post_android_software(window) });
        assert_eq!(hw.take_android_rendered(0), None);
        assert_eq!(hw.take_android_rendered(7).unwrap().codec_output_pts_us, 17);
        frame.captured_us = 3;
        let mut unknown = unsafe { api.retain_picture(&frame) }.unwrap();
        assert_eq!(unknown.android_output(), None);
        assert!(!unsafe { unknown.post_android_software(window) });
        assert_eq!(unknown.take_android_rendered(7), None);
    }

    #[test]
    fn native_reference_survives_callback_and_unloads_after_dropping_owner() {
        let api =
            Arc::new(unsafe { PictureApi::new(retain, release, copy, render, Arc::new(Guard)) });
        let frame = CallbackPictureV1 {
            width: 2,
            height: 2,
            size: 0,
            nv12: std::ptr::null(),
            native_frame: std::ptr::null(),
            captured_us: 15,
            received_us: 33,
            decoded_us: 40,
        };
        let picture = unsafe { api.retain_picture(&frame) }.unwrap();
        drop(api);
        assert_eq!(DROPS.load(Ordering::SeqCst), 0);
        std::thread::spawn(move || {
            let mut picture = picture;
            assert_eq!(
                (picture.captured_us, picture.received_us, picture.decoded_us),
                (15, 33, 40)
            );
            assert!(!picture.copy_nv12(&mut [0; 5]));
            let mut scratch = [0; 6];
            assert!(picture.copy_nv12(&mut scratch));
            assert_eq!(scratch, [1, 2, 3, 4, 5, 6]);
            let mut sentinel = 0u8;
            let window = std::ptr::from_mut(&mut sentinel).cast();
            assert!(unsafe { picture.submit_android(window) });
            assert!(!unsafe { picture.submit_android(window) });
            assert!(unsafe { picture.submit_android(std::ptr::null_mut()) });
        })
        .join()
        .unwrap();
        assert_eq!(CALLS.load(Ordering::SeqCst), 1);
        assert_eq!(DROPS.load(Ordering::SeqCst), 1);
    }
}
