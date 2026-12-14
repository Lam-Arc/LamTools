//! Backup-excluded installation key. All app signers share one private-directory lock.
use std::{
    fs::{self, File, OpenOptions, TryLockError},
    io::{self, ErrorKind, Read, Write},
    path::Path,
    sync::atomic::{AtomicU64, Ordering},
    thread,
    time::{Duration, Instant},
};

const IDENTITY: &str = "sunday-crossdesk-device-login-v1.key";
const MUTEX: &str = ".sunday-crossdesk-device-login-v1.lock";
static TEMP_COUNTER: AtomicU64 = AtomicU64::new(0);

fn bad_file() -> io::Error {
    io::Error::new(ErrorKind::InvalidData, "Invalid app-private signing store")
}

fn private(options: &mut OpenOptions) -> &mut OpenOptions {
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    options
}

#[cfg(not(target_os = "android"))]
fn try_store_lock(file: &File) -> Result<(), TryLockError> { file.try_lock() }

#[cfg(target_os = "android")]
fn try_store_lock(file: &File) -> Result<(), TryLockError> {
    use std::{ffi::c_int, os::fd::AsRawFd};
    // Rust 1.95's File::try_lock omits Android even though Bionic exports
    // flock from API 1. NDK <sys/file.h> includes LOCK_EX (2), LOCK_NB (4).
    const LOCK_EX: c_int = 2;
    const LOCK_NB: c_int = 4;
    unsafe extern "C" { fn flock(fd: c_int, operation: c_int) -> c_int; }
    // SAFETY: the caller owns an open regular file descriptor through return.
    if unsafe { flock(file.as_raw_fd(), LOCK_EX | LOCK_NB) } == 0 { return Ok(()); }
    let error=io::Error::last_os_error();
    match error.kind() {
        ErrorKind::WouldBlock => Err(TryLockError::WouldBlock),
        _ => Err(TryLockError::Error(error)),
    }
}

fn check_regular(path: &Path) -> io::Result<Option<fs::Metadata>> {
    match fs::symlink_metadata(path) {
        Ok(m) if m.file_type().is_file() => Ok(Some(m)),
        Ok(_) => Err(bad_file()),
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(None),
        Err(error) => Err(error),
    }
}

fn existing(path: &Path) -> io::Result<Option<[u8;32]>> {
    let Some(info) = check_regular(path)? else { return Ok(None); };
    if info.len() != 32 { return Err(bad_file()); }
    let mut file = File::open(path)?;
    if !file.metadata()?.is_file() || file.metadata()?.len() != 32 { return Err(bad_file()); }
    let mut seed = [0;32];
    file.read_exact(&mut seed)?;
    Ok(Some(seed))
}

pub(super) fn read_or_publish(
    base: &Path, generate: impl FnOnce() -> [u8;32],
) -> io::Result<[u8;32]> {
    if !fs::symlink_metadata(base)?.file_type().is_dir() { return Err(bad_file()); }
    let path = base.join(IDENTITY);
    let lock_path = base.join(MUTEX);
    check_regular(&lock_path)?;
    let mut opts = OpenOptions::new();
    let lock = private(opts.read(true).write(true).create(true).truncate(false)).open(lock_path)?;
    if !lock.metadata()?.is_file() { return Err(bad_file()); }
    let until = Instant::now()+Duration::from_millis(750);
    loop {
        match try_store_lock(&lock) {
            Ok(()) => break,
            Err(TryLockError::WouldBlock) if Instant::now()<until => thread::sleep(Duration::from_millis(8)),
            Err(TryLockError::WouldBlock) => return Err(io::Error::new(ErrorKind::TimedOut,"Private signing store lock busy")),
            Err(TryLockError::Error(error)) if error.kind()==ErrorKind::Interrupted && Instant::now()<until => {},
            Err(TryLockError::Error(error)) => return Err(error),
        }
    }
    // A previous hard-link-published key is an ordinary file and is consumed
    // unchanged. Malformed files fail closed and never trigger re-enrollment.
    if let Some(seed) = existing(&path)? { return Ok(seed); }

    let seed = generate();
    let mut opened = None;
    for _ in 0..8 {
        let name = format!(".sunday-login-{}-{}.part",std::process::id(),TEMP_COUNTER.fetch_add(1,Ordering::Relaxed));
        let path = base.join(name);
        let mut opts = OpenOptions::new();
        match private(opts.write(true).create_new(true)).open(&path) {
            Ok(file) => { opened = Some((path, file)); break; }
            Err(error) if error.kind() == ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(error),
        }
    }
    let (tmp, mut file) = opened.ok_or_else(||io::Error::new(ErrorKind::AlreadyExists,"Private signing store temporary names occupied"))?;
    let result = (|| {
        file.write_all(&seed)?;
        file.sync_all()?;
        drop(file);
        // One same-directory atomic rename under the shared OS lock. Android's
        // application sandbox does not permit hard links in all private stores.
        fs::rename(&tmp,&path)?;
        // The complete key is already safely visible; persist directory metadata
        // as well where supported (Windows cannot open a directory with File::open).
        #[cfg(unix)]
        let _ = File::open(base).and_then(|dir| dir.sync_all());
        Ok(seed)
    })();
    let _=fs::remove_file(&tmp);
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{Arc, Barrier, atomic::AtomicUsize};
    struct Scratch(std::path::PathBuf);
    impl Scratch {
        fn new() -> Self {
            let dir = std::env::temp_dir().join(format!("sunday-signer-check-{}-{}",std::process::id(),TEMP_COUNTER.fetch_add(1,Ordering::Relaxed)));
            fs::create_dir(&dir).unwrap();
            Self(dir)
        }
    }
    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = fs::remove_file(self.0.join(IDENTITY));
            let _ = fs::remove_file(self.0.join(MUTEX));
            let _ = fs::remove_dir(&self.0);
        }
    }
    #[test]
    fn existing_signed_identity_is_not_replaced() {
        let s=Scratch::new();
        fs::write(s.0.join(IDENTITY),[4;32]).unwrap();
        assert_eq!(read_or_publish(&s.0,||panic!("existing identity must not regenerate")).unwrap(),[4;32]);
    }
    #[test]
    fn invalid_identity_is_not_replaced() {
        let s=Scratch::new();
        fs::write(s.0.join(IDENTITY),[4;31]).unwrap();
        assert_eq!(read_or_publish(&s.0,||panic!("invalid identity must fail closed"))
                   .unwrap_err().kind(),ErrorKind::InvalidData);
        assert_eq!(fs::metadata(s.0.join(IDENTITY)).unwrap().len(),31);
    }
    #[test]
    fn one_atomic_key_even_on_simultaneous_first_use() {
        let s=Scratch::new();
        let count=Arc::new(AtomicUsize::new(0));
        let go=Arc::new(Barrier::new(12));
        thread::scope(|threads| {
            let mut all=Vec::new();
            for _ in 0..12 {
                let (dir,c,g)=(&s.0,count.clone(),go.clone());
                all.push(threads.spawn(move|| {
                    g.wait();
                    read_or_publish(dir,|| {
                        c.fetch_add(1,Ordering::SeqCst);
                        [9;32]
                    }).unwrap()
                }));
            }
            for thread in all { assert_eq!(thread.join().unwrap(),[9;32]); }
        });
        assert_eq!(count.load(Ordering::SeqCst),1);
        assert_eq!(fs::read_dir(&s.0).unwrap().count(),2);
    }
    #[test]
    fn missing_private_directory_never_creates_another_store() {
        let s=Scratch::new();
        let missing=s.0.join("missing");
        assert_eq!(read_or_publish(&missing,|| panic!("no alternate store")).unwrap_err().kind(),ErrorKind::NotFound);
        assert!(!missing.exists());
    }
}
