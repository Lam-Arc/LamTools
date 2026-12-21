//! Host-side adapter for explicitly importing a private phone receipt.
//! The existing guest userdata mount is its only shared channel. Never expose
//! the app-cache path to the WebView or to the paired computer.
use sha2::{Digest, Sha256};
use std::{fs, io, path::PathBuf, time::Duration};

const MAX_AGE: Duration = Duration::from_secs(24 * 60 * 60);

fn folder() -> Result<PathBuf, String> {
    let path = crate::runtime::host_path("/root/.sunday/file-library-stage")
        .ok_or_else(|| "手机资料库暂存尚未就绪".to_owned())?;
    let parent = path.parent().ok_or_else(|| "手机资料库暂存尚未就绪".to_owned())?;
    if !parent.is_absolute() || !parent.is_dir() {
        return Err("手机资料库暂存尚未就绪".to_owned());
    }
    match fs::create_dir(&path) {
        Ok(()) => (),
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => (),
        Err(error) => return Err(error.to_string()),
    }
    let info = fs::symlink_metadata(&path).map_err(|error| error.to_string())?;
    if !info.is_dir() || info.file_type().is_symlink() {
        return Err("手机资料库暂存位置无效".to_owned());
    }
    Ok(path)
}

fn key_shape(key: &str) -> bool {
    key.len() == 64 && key.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

pub fn stage(source: &std::path::Path, peer: &str, id: &str) -> Result<(String, u64), String> {
    let key = format!("{:x}", Sha256::digest(format!("{peer}:{id}").as_bytes()));
    let root = folder()?;
    let target = root.join(&key);
    // Sweep only our owned aliases. A filesystem hard link does not extend the
    // visible 24-hour receive window; it survives here only for a retry.
    if let Ok(rows) = fs::read_dir(&root) {
        for entry in rows.flatten() {
            let name = entry.file_name();
            let Some(name) = name.to_str() else { continue; };
            if name == key || !key_shape(name) { continue; }
            if fs::symlink_metadata(entry.path()).is_ok_and(|info|
                info.is_file() && !info.file_type().is_symlink()
                && info.modified().ok().and_then(|t| t.elapsed().ok()).is_some_and(|age| age >= MAX_AGE)
            ) {
                let _ = fs::remove_file(entry.path());
            }
        }
    }
    let info = fs::symlink_metadata(source).map_err(|error| error.to_string())?;
    if !info.is_file() || info.file_type().is_symlink() {
        return Err("手机收件原件已不可用".to_owned());
    }
    if target.exists() {
        let old = fs::symlink_metadata(&target).map_err(|error| error.to_string())?;
        // Android's native cache and files directory are on the same private
        // volume: reject a replacement rather than borrowing unexpected bytes.
        #[cfg(unix)]
        {
            use std::os::unix::fs::MetadataExt as _;
            if old.ino() != info.ino() || old.dev() != info.dev() {
                return Err("暂存已指向不同的原件，不会覆盖".to_owned());
            }
        }
        if !old.is_file() || old.file_type().is_symlink() || old.len() != info.len() {
            return Err("手机收件原件已变化".to_owned());
        }
    } else {
        fs::hard_link(source, &target).map_err(|_| "不能发布本机收件到资料库暂存，原件未改变".to_owned())?;
    }
    Ok((key, info.len()))
}

pub fn discard(key: &str) -> Result<(), String> {
    if !key_shape(key) {
        return Err("手机暂存回执无效".to_owned());
    }
    match fs::remove_file(folder()?.join(key)) {
        Ok(()) => Ok(()),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(()),
        Err(error) => Err(error.to_string()),
    }
}
