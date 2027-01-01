//! Cache the loader's required SONAME from the currently installed APK.

use std::{
    fs::{self, File},
    io::{self, Write},
    path::Path,
};

// user:“优化现有的，但是不加新功能”+(升级和异常退出后核对旧缓存，完整写入后才替换。)
pub(crate) fn prepare(native: &Path, shim: &Path, nonce: &str) -> io::Result<()> {
    let source = native.join("libtalloc.so");
    let library = fs::read(&source)?;
    if library.is_empty() {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "empty libtalloc.so"));
    }

    fs::create_dir_all(shim)?;
    if !shim.symlink_metadata()?.is_dir() {
        return Err(io::Error::other("invalid PRoot library directory"));
    }
    let target = shim.join("libtalloc.so.2");
    match target.symlink_metadata() {
        Ok(info) if !info.is_file() => return Err(io::Error::other("invalid PRoot library cache")),
        Ok(info) if info.len() == library.len() as u64 && fs::read(&target)? == library => {
            return Ok(());
        }
        Err(e) if e.kind() != io::ErrorKind::NotFound => return Err(e),
        _ => {}
    }

    let stage = shim.join(format!(".libtalloc-{nonce}.tmp"));
    let mut file = File::options().create_new(true).write(true).open(&stage)?;
    let result = (|| {
        file.write_all(&library)?;
        file.set_permissions(source.metadata()?.permissions())?;
        file.sync_all()?;
        drop(file);
        if fs::read(&stage)? != library {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "incomplete libtalloc copy"));
        }
        fs::rename(&stage, target)
    })();
    if result.is_err() {
        let _ = fs::remove_file(stage);
    }
    result
}

#[cfg(test)]
mod tests {
    use super::prepare;
    use std::{fs, path::Path, time::SystemTime};

    fn fixture(check: impl FnOnce(&Path, &Path)) {
        let stamp = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH).unwrap().as_nanos();
        let root = std::env::temp_dir().join(format!("sunday-shim-{}-{stamp}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let shim = root.join("proot-libs");
        fs::write(root.join("libtalloc.so"), b"current").unwrap();
        check(&root, &shim);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn installs_once_and_repairs_stale_or_partial_library() {
        fixture(|native, shim| {
            let target = shim.join("libtalloc.so.2");
            prepare(native, shim, "first").unwrap();
            assert_eq!(fs::read(&target).unwrap(), b"current");

            // A matching file must not be rewritten, even when staging is unavailable.
            let occupied = shim.join(".libtalloc-second.tmp");
            fs::write(&occupied, b"another writer").unwrap();
            prepare(native, shim, "second").unwrap();
            for old in [b"outdate".as_slice(), b"cut", b""] {
                fs::write(&target, old).unwrap();
                prepare(native, shim, "upgrade").unwrap();
                assert_eq!(fs::read(&target).unwrap(), b"current");
            }
            assert_eq!(fs::read(occupied).unwrap(), b"another writer");
            assert_eq!(fs::read_dir(shim).unwrap().count(), 2);
        });
    }

    #[test]
    fn reports_failure_and_preserves_previous_cache_and_other_writers() {
        fixture(|native, shim| {
            fs::create_dir(shim).unwrap();
            let target = shim.join("libtalloc.so.2");
            fs::write(&target, b"before").unwrap();
            let occupied = shim.join(".libtalloc-busy.tmp");
            fs::write(&occupied, b"another writer").unwrap();
            assert!(prepare(native, shim, "busy").is_err());
            assert_eq!(fs::read(occupied).unwrap(), b"another writer");
            assert_eq!(fs::read(&target).unwrap(), b"before");
            fs::write(native.join("libtalloc.so"), b"").unwrap();
            assert!(prepare(native, shim, "empty").is_err());
            fs::remove_file(native.join("libtalloc.so")).unwrap();
            assert!(prepare(native, shim, "absent").is_err());
            assert_eq!(fs::read(&target).unwrap(), b"before");
        });
    }

    #[test]
    fn rejects_invalid_cache_paths() {
        fixture(|native, shim| {
            fs::write(shim, b"unrelated").unwrap();
            assert!(prepare(native, shim, "invalid").is_err());
            assert_eq!(fs::read(shim).unwrap(), b"unrelated");
            fs::remove_file(shim).unwrap();
            fs::create_dir_all(shim.join("libtalloc.so.2")).unwrap();
            assert!(prepare(native, shim, "invalid").is_err());
            assert!(shim.join("libtalloc.so.2").is_dir());
        });
    }
}
