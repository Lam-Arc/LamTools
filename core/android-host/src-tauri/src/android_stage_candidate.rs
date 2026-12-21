//! Private, single-owner staging contract for the Android SAF result.
//! TLS/HTTP do not participate. The host chooses the directory before invoking
//! the system picker; its native callback returns the chosen display name only.
use anyhow::{bail, Result};
use std::{fs, io, path::{Path, PathBuf}, time::Duration};
use sunday_p2p::transfer::{as_anyhow, sanitize_file_name, MAX_FILE_BYTES};

pub struct PickerStage {
    directory: PathBuf,
}

pub(crate) fn staging_id(id: &str) -> bool {
    id.len() == 32 && id.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

impl PickerStage {
    pub fn reserve(cache_dir: &Path, id: &str) -> Result<Self> {
        if !staging_id(id) { bail!("文件传输编号无效") }
        let cache_dir = cache_dir.canonicalize()?;
        let parent = cache_dir.join("sunday-send");
        match fs::create_dir(&parent) {
            Ok(()) => {}
            Err(err) if err.kind() == io::ErrorKind::AlreadyExists => {}
            Err(err) => return Err(err.into()),
        }
        let meta = fs::symlink_metadata(&parent)?;
        if !meta.is_dir() || meta.file_type().is_symlink() || parent.canonicalize()?.parent() != Some(cache_dir.as_path()) {
            bail!("文件暂存目录不可用");
        }
        // The app may have been stopped before Drop ran. Only the owned idle
        // reservations can be reclaimed; never enumerate beyond this cache.
        purge_old_stages(&parent, Duration::from_secs(30 * 60));
        let directory = parent.join(id);
        fs::create_dir(&directory)?;
        Ok(Self { directory })
    }

    /// For the in-process SAF bridge, never returned to the application UI.
    /// The bridge writes "payload.part" and renames it to "payload" only after
    /// its length check/close succeed.
    pub fn native_directory(&self) -> &Path {
        &self.directory
    }

    pub fn selected(&self, display_name: &str) -> Result<(PathBuf, String)> {
        let path = self.directory.join("payload");
        let metadata = fs::symlink_metadata(&path)?;
        if !metadata.is_file() || metadata.file_type().is_symlink() || metadata.len() > MAX_FILE_BYTES {
            bail!("选中的文件无法发送，单文件上限为 8 GiB");
        }
        let name = sanitize_file_name(display_name).map_err(as_anyhow)?;
        Ok((path, name))
    }
}

fn purge_old_stages(parent: &Path, max_age: Duration) {
    let Ok(entries) = fs::read_dir(parent) else { return };
    for entry in entries.flatten() {
        let name = entry.file_name();
        if !name.to_str().is_some_and(staging_id) { continue; }
        let Ok(metadata) = fs::symlink_metadata(entry.path()) else { continue };
        if !metadata.is_dir() || metadata.file_type().is_symlink() { continue; }
        if metadata.modified().ok().and_then(|mtime| mtime.elapsed().ok()).is_some_and(|age| age >= max_age) {
            drop(PickerStage { directory: entry.path() });
        }
    }
}

impl Drop for PickerStage {
    fn drop(&mut self) {
        // Never traverse the cache: this reservation owns exactly two paths.
        if fs::symlink_metadata(&self.directory).is_ok_and(|p| p.is_dir() && !p.file_type().is_symlink()) {
            let _ = fs::remove_file(self.directory.join("payload.part"));
            let _ = fs::remove_file(self.directory.join("payload"));
            let _ = fs::remove_dir(&self.directory);
        }
    }
}
