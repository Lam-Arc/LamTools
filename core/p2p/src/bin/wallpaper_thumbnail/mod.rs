//! Fixed, authenticated decoration for the device list. Never capture a screen,
//! accept a caller path, expose the configured path, or send source image bytes.
use anyhow::{bail, Result};
use base64::{engine::general_purpose::STANDARD, Engine as _};
use image::{
    codecs::{
        bmp::BmpDecoder,
        jpeg::{JpegDecoder, JpegEncoder},
        png::PngDecoder,
    },
    DynamicImage, ImageDecoder, ImageFormat, Limits,
};
use serde_json::{json, Value};
use std::{
    fs::File,
    io::{Cursor, Read},
    os::windows::{fs::MetadataExt, io::FromRawHandle},
    path::{Path, PathBuf},
    sync::{Mutex, OnceLock},
    time::{Duration, Instant},
};
use sunday_p2p::TrustStore;
use tokio::sync::Semaphore;
use windows::{
    core::{PCWSTR, PWSTR},
    Wdk::{
        Foundation::OBJECT_ATTRIBUTES,
        Storage::FileSystem::{
            NtOpenFile, FILE_NON_DIRECTORY_FILE, FILE_OPEN_NO_RECALL, FILE_OPEN_REPARSE_POINT,
            FILE_SYNCHRONOUS_IO_NONALERT,
        },
    },
    Win32::{
        Foundation::{HANDLE, OBJ_CASE_INSENSITIVE, OBJ_DONT_REPARSE, UNICODE_STRING},
        Storage::FileSystem::{
            GetDriveTypeW, GetFinalPathNameByHandleW, QueryDosDeviceW, FILE_ATTRIBUTE_OFFLINE,
            FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS, FILE_ATTRIBUTE_RECALL_ON_OPEN,
            FILE_ATTRIBUTE_REPARSE_POINT, FILE_READ_ATTRIBUTES, FILE_READ_DATA, FILE_SHARE_DELETE,
            FILE_SHARE_READ, FILE_SHARE_WRITE, SYNCHRONIZE, VOLUME_NAME_NT,
        },
        System::{
            Com::{
                CoCreateInstance, CoInitializeEx, CoTaskMemFree, CoUninitialize,
                CLSCTX_INPROC_SERVER, CLSCTX_LOCAL_SERVER, COINIT_MULTITHREADED,
            },
            IO::IO_STATUS_BLOCK,
        },
        UI::Shell::{DesktopWallpaper, IDesktopWallpaper, DSS_ENABLED},
    },
};

const MAX_SOURCE: u64 = 16 * 1024 * 1024;
const MAX_PIXELS: u64 = 16 * 1024 * 1024;
const EDGE: u32 = 320;
const MAX_JPEG: usize = 32 * 1024;
static SLOT: Semaphore = Semaphore::const_new(1);
static CACHE: OnceLock<Mutex<Option<(Instant, Option<String>)>>> = OnceLock::new();

fn allowed(dir: &Path, peer: &str) -> bool {
    TrustStore::load(dir).is_ok_and(|s| s.allows_remote_control(peer))
}

pub(super) async fn for_authorized_peer(dir: PathBuf, peer: String) -> Result<Value> {
    thumbnail(Some((dir, peer))).await
}

// Inherited desktop-owner stdin only; not registered as a network RPC.
// Both callers share this one pixel-only renderer, cache and worker limit.
pub(super) async fn for_local_owner() -> Result<Value> {
    thumbnail(None).await
}

async fn thumbnail(peer: Option<(PathBuf, String)>) -> Result<Value> {
    // Never queue work or block any connection/session/Core/foreground thread. If
    // the Shell or filesystem stalls, the single background worker retains its
    // permit until it really exits; a timeout cannot create extra threads.
    let Ok(permit) = SLOT.try_acquire() else {
        return Ok(Value::Null);
    };
    let task = tokio::task::spawn_blocking(move || -> Result<Value> {
        let _permit = permit;
        if peer.as_ref().is_some_and(|(dir, peer)| !allowed(dir, peer)) {
            bail!("Wallpaper thumbnail unavailable")
        }
        let cache = CACHE.get_or_init(Default::default);
        let hit = cache.lock().ok().and_then(|slot| {
            slot.as_ref()
                .filter(|(at, _)| at.elapsed() < Duration::from_secs(30))
                .map(|(_, img)| img.clone())
        });
        let b64 = hit.unwrap_or_else(|| {
            let result = configured_path()
                .and_then(local_file)
                .and_then(encode_thumbnail)
                .map(|jpeg| STANDARD.encode(jpeg));
            if let Ok(mut slot) = cache.lock() {
                *slot = Some((Instant::now(), result.clone()));
            }
            result
        });
        // Check the same authenticated peer again, including on cache hits: a
        // valid grant at the start is not permission to return bytes after revoke.
        if peer.as_ref().is_some_and(|(dir, peer)| !allowed(dir, peer)) {
            bail!("Wallpaper thumbnail unavailable")
        }
        Ok(b64
            .map(|s| json!({"contentType":"image/jpeg","dataBase64":s}))
            .unwrap_or(Value::Null))
    });
    match tokio::time::timeout(Duration::from_millis(1400), task).await {
        Ok(Ok(reply)) => reply,
        _ => Ok(Value::Null),
    }
}

fn configured_path() -> Option<String> {
    // No desktop capture or registry scan. Reject ambiguous per-monitor values,
    // slideshow/disabled states or missing wallpaper (including plain colour).
    struct Apartment;
    impl Drop for Apartment {
        fn drop(&mut self) {
            unsafe { CoUninitialize() }
        }
    }
    unsafe {
        CoInitializeEx(None, COINIT_MULTITHREADED).ok().ok()?;
        let _apartment = Apartment;
        let shell: IDesktopWallpaper = CoCreateInstance(
            &DesktopWallpaper,
            None,
            CLSCTX_INPROC_SERVER | CLSCTX_LOCAL_SERVER,
        )
        .ok()?;
        let flags = shell.GetStatus().ok()?.0;
        if flags != DSS_ENABLED.0 {
            return None;
        }
        // Null monitor ID asks the shell for the one common static wallpaper;
        // S_FALSE (different wallpapers) is not interchangeable with S_OK.
        use windows::core::Interface;
        let mut raw = PWSTR::null();
        let hr = (Interface::vtable(&shell).GetWallpaper)(
            Interface::as_raw(&shell),
            PCWSTR::null(),
            &mut raw,
        );
        let path = if hr.0 == 0 && !raw.is_null() {
            raw.to_string().ok()
        } else {
            None
        };
        CoTaskMemFree(Some(raw.0.cast()));
        path
    }
}

fn local_file(path: String) -> Option<File> {
    let b = path.as_bytes();
    if b.len() < 4 || !b[0].is_ascii_alphabetic() || &b[1..3] != b":\\" {
        return None;
    }
    let tail = &path[3..];
    if tail.contains(['/', ':', '\0'])
        || tail
            .split('\\')
            .any(|v| v.is_empty() || v == "." || v == "..")
    {
        return None;
    }
    let drive = [b[0] as u16, b':' as u16, 0];
    let root = [drive[0], drive[1], b'\\' as u16, 0];
    unsafe {
        // Query the object-manager drive mapping first. UNC, mapped network,
        // SUBST, devices and redirected volumes never lead to a file open.
        let mut target = [0u16; 1024];
        if QueryDosDeviceW(PCWSTR(drive.as_ptr()), Some(&mut target)) == 0 {
            return None;
        }
        let volume = String::from_utf16(&target[..target.iter().position(|c| *c == 0)?]).ok()?;
        let number = volume.strip_prefix(r"\Device\HarddiskVolume")?;
        if number.is_empty()
            || !number.bytes().all(|v| v.is_ascii_digit())
            || GetDriveTypeW(PCWSTR(root.as_ptr())) != 3
        {
            return None;
        }
        // Start directly at that local NT volume. OBJ_DONT_REPARSE rejects a
        // junction/symlink anywhere in the path *during lookup*, before it
        // can redirect to a remote filesystem. Never resolve a canonicalized
        // path and then reopen it; all checks and all reads use this one handle.
        let mut native: Vec<u16> = format!("{volume}\\{tail}").encode_utf16().collect();
        let len: u16 = native.len().checked_mul(2)?.try_into().ok()?;
        let name = UNICODE_STRING {
            Length: len,
            MaximumLength: len,
            Buffer: PWSTR(native.as_mut_ptr()),
        };
        let oa = OBJECT_ATTRIBUTES {
            Length: std::mem::size_of::<OBJECT_ATTRIBUTES>() as u32,
            ObjectName: &name,
            Attributes: OBJ_CASE_INSENSITIVE | OBJ_DONT_REPARSE,
            ..Default::default()
        };
        let mut ios = IO_STATUS_BLOCK::default();
        let mut handle = HANDLE::default();
        let result = NtOpenFile(
            &mut handle,
            (FILE_READ_DATA | FILE_READ_ATTRIBUTES | SYNCHRONIZE).0,
            &oa,
            &mut ios,
            (FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE).0,
            (FILE_NON_DIRECTORY_FILE
                | FILE_OPEN_REPARSE_POINT
                | FILE_OPEN_NO_RECALL
                | FILE_SYNCHRONOUS_IO_NONALERT)
                .0,
        );
        if result.0 != 0 || handle.is_invalid() {
            return None;
        }
        let file = File::from_raw_handle(handle.0);
        let m = file.metadata().ok()?;
        let deny = FILE_ATTRIBUTE_OFFLINE
            | FILE_ATTRIBUTE_REPARSE_POINT
            | FILE_ATTRIBUTE_RECALL_ON_OPEN
            | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS;
        if !m.is_file() || m.len() == 0 || m.len() > MAX_SOURCE || m.file_attributes() & deny.0 != 0
        {
            return None;
        }
        let mut final_name = vec![0u16; native.len().checked_add(256)?];
        let n = GetFinalPathNameByHandleW(handle, &mut final_name, VOLUME_NAME_NT) as usize;
        if n == 0 || n >= final_name.len() {
            return None;
        }
        // Shrunk/expanded 8.3 aliases on the same volume are local as well;
        // require this exact kernel-volume prefix, including its separator.
        let final_name = String::from_utf16(&final_name[..n]).ok()?;
        if !final_name.starts_with(&format!("{volume}\\")) {
            return None;
        }
        Some(file)
    }
}

fn bounded_decode(mut d: impl ImageDecoder, limits: Limits) -> Option<DynamicImage> {
    let (w, h) = d.dimensions();
    if w == 0
        || h == 0
        || w > 8192
        || h > 8192
        || w as u64 * h as u64 > MAX_PIXELS
        || d.total_bytes() > 80 * 1024 * 1024
    {
        return None;
    }
    d.set_limits(limits).ok()?;
    let orientation = d.orientation().ok()?;
    let mut img = DynamicImage::from_decoder(d).ok()?;
    img.apply_orientation(orientation);
    Some(img)
}

fn encode_thumbnail(file: File) -> Option<Vec<u8>> {
    let mut bytes = Vec::with_capacity(64 * 1024);
    file.take(MAX_SOURCE + 1).read_to_end(&mut bytes).ok()?;
    if bytes.len() as u64 > MAX_SOURCE {
        return None;
    }
    let mut lim = Limits::default();
    lim.max_image_width = Some(8192);
    lim.max_image_height = Some(8192);
    lim.max_alloc = Some(96 * 1024 * 1024);
    let reader = Cursor::new(&bytes);
    let img = match image::guess_format(&bytes).ok()? {
        ImageFormat::Jpeg => bounded_decode(JpegDecoder::new(reader).ok()?, lim)?,
        ImageFormat::Png => {
            let png = PngDecoder::with_limits(reader, lim.clone()).ok()?;
            if png.is_apng().ok()? {
                return None;
            }
            bounded_decode(png, lim)?
        }
        ImageFormat::Bmp => bounded_decode(BmpDecoder::new(reader).ok()?, lim)?,
        _ => return None,
    };
    let edge = EDGE.min(img.width().max(img.height()));
    let rgb = img.thumbnail(edge, edge).into_rgb8();
    // Fresh pixel-only JPEG. Never pass EXIF/GPS/XMP/ICC, original filenames
    // or metadata through. A pathological/noisy image cannot exceed the cap.
    for quality in [76u8, 56, 38] {
        let mut out = Vec::with_capacity(16 * 1024);
        JpegEncoder::new_with_quality(&mut out, quality)
            .encode_image(&rgb)
            .ok()?;
        if out.len() <= MAX_JPEG {
            return Some(out);
        }
    }
    None
}
