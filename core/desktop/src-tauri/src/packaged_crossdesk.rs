//! Release-only activation of the original 1130 official route. This module
//! never emits an approval document, copies an identity, or starts a process.
use std::{path::PathBuf, process::Command};

const BACKEND: &str = "SUNDAY_REMOTE_BACKEND";
const OWNER_CONFIG: &str = "SUNDAY_CROSSDESK_OWNER_CONFIG";
const PROFILE: &str = "SUNDAY_CROSSDESK_PROFILE";

pub(super) fn original_selected() -> bool {
    #[cfg(all(windows, target_arch = "x86_64"))]
    match windows::installed() {
        windows::Activation::Ready(_) => return true,
        windows::Activation::Rejected => return false,
        windows::Activation::Unconfigured => {}
    }
    std::env::var(BACKEND).as_deref() == Ok("crossdesk-original")
}

pub(super) fn packaged_broker() -> Option<PathBuf> {
    #[cfg(all(windows, target_arch = "x86_64"))]
    if let windows::Activation::Ready(activation) = windows::installed() {
        return Some(activation.broker.clone());
    }
    None
}

pub(super) fn configure_child(command: &mut Command) {
    #[cfg(all(windows, target_arch = "x86_64"))]
    match windows::installed() {
        windows::Activation::Ready(activation) => {
            command
                .env(BACKEND, "crossdesk-original")
                .env(OWNER_CONFIG, &activation.policy)
                .env(PROFILE, &activation.profile);
        }
        windows::Activation::Rejected => {
            command
                .env_remove(BACKEND)
                .env_remove(OWNER_CONFIG)
                .env_remove(PROFILE);
        }
        windows::Activation::Unconfigured => {} // Existing explicit lab launch remains supported.
    }
    #[cfg(not(all(windows, target_arch = "x86_64")))]
    let _ = (command, OWNER_CONFIG, PROFILE);
}

pub(super) fn can_confirm_remote_pair(
    local: bool,
    original: bool,
    original_ready: bool,
    legacy_enabled: bool,
) -> bool {
    local
        && if original {
            original_ready
        } else {
            legacy_enabled
        }
}

#[cfg(all(windows, target_arch = "x86_64"))]
mod windows {
    use serde::Deserialize;
    use sha2::{Digest, Sha256};
    use std::{
        fs::{self, File, OpenOptions},
        io::{self, Read},
        os::windows::fs::{MetadataExt, OpenOptionsExt},
        path::{Component, Path, PathBuf, Prefix},
        sync::OnceLock,
    };

    const RELEASE_POLICY_NAME: &str = "crossdesk-official-deployment.json";
    const LIMIT: u64 = 8192;
    const REPARSE: u32 = 0x400;
    static DEPLOYMENT: OnceLock<Activation> = OnceLock::new();

    pub(super) enum Activation {
        Unconfigured,
        Rejected,
        Ready(Launch),
    }

    pub(super) struct Launch {
        pub(super) policy: PathBuf,
        pub(super) profile: PathBuf,
        pub(super) broker: PathBuf,
        // Keep the approved bytes locked against replace/write for all child launches.
        _policy: File,
    }

    #[derive(Deserialize)]
    #[serde(rename_all = "camelCase", deny_unknown_fields)]
    struct OwnerPolicy {
        mode: String,
        official_use_approved: bool,
    }

    fn fixed_path(path: &Path) -> bool {
        path.is_absolute()
            && matches!(path.components().next(), Some(Component::Prefix(p)) if matches!(p.kind(), Prefix::Disk(_)))
            && path.components().all(|c| {
                !matches!(c, Component::ParentDir | Component::CurDir)
                    && !matches!(c, Component::Normal(n) if n.to_string_lossy().contains(':'))
            })
    }

    fn regular(path: &Path, directory: bool) -> bool {
        fs::symlink_metadata(path).is_ok_and(|m| {
            m.file_attributes() & REPARSE == 0 && if directory { m.is_dir() } else { m.is_file() }
        })
    }

    fn local_dir(path: &Path) -> bool {
        fixed_path(path)
            && path
                .ancestors()
                .filter(|p| p.is_absolute())
                .all(|p| regular(p, true))
    }

    fn profile(parent: &Path) -> Result<PathBuf, &'static str> {
        if !local_dir(parent) {
            return Err("invalid per-user data directory");
        }
        let mut path = parent.to_owned();
        for name in ["Sunday", "CrossDesk"] {
            path.push(name);
            if let Err(e) = fs::create_dir(&path) {
                if e.kind() != io::ErrorKind::AlreadyExists {
                    return Err("cannot create the dedicated CrossDesk profile");
                }
            }
            if !local_dir(&path) {
                return Err("invalid CrossDesk profile directory");
            }
        }
        // The original native host creates and protects its official child here.
        // No old profiles, identities, or passwords are imported.
        Ok(path)
    }

    fn verify_policy(bytes: &[u8], pinned_hash: &str) -> bool {
        if bytes.len() > LIMIT as usize
            || pinned_hash.len() != 64
            || !pinned_hash.bytes().all(|b| b.is_ascii_hexdigit())
            || !format!("{:x}", Sha256::digest(bytes)).eq_ignore_ascii_case(pinned_hash)
        {
            return false;
        }
        let json = bytes.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(bytes);
        serde_json::from_slice::<OwnerPolicy>(json)
            .is_ok_and(|p| p.mode == "official-crossdesk" && p.official_use_approved)
    }

    fn prepare(app_dir: &Path, local_app_data: &Path, pin: &str) -> Result<Launch, &'static str> {
        if !local_dir(app_dir) {
            return Err("invalid app installation directory");
        }
        let policy = app_dir.join(RELEASE_POLICY_NAME);
        let broker = app_dir.join("sunday-p2p.exe");
        if !regular(&broker, false) || !regular(&policy, false) {
            return Err("missing pinned deployment inputs");
        }
        let lock = OpenOptions::new()
            .read(true)
            .share_mode(1) // FILE_SHARE_READ only
            .custom_flags(0x0020_0000) // FILE_FLAG_OPEN_REPARSE_POINT
            .open(&policy)
            .map_err(|_| "cannot lock the packaged deployment policy")?;
        if !lock
            .metadata()
            .is_ok_and(|m| m.is_file() && m.file_attributes() & REPARSE == 0)
        {
            return Err("invalid packaged deployment policy");
        }
        let mut bytes = Vec::new();
        (&lock)
            .take(LIMIT + 1)
            .read_to_end(&mut bytes)
            .map_err(|_| "cannot read the packaged deployment policy")?;
        if !verify_policy(&bytes, pin) {
            return Err("packaged deployment policy was not approved for this build");
        }
        Ok(Launch {
            policy,
            broker,
            profile: profile(local_app_data)?,
            _policy: lock,
        })
    }

    pub(super) fn installed() -> &'static Activation {
        DEPLOYMENT.get_or_init(|| {
            let Some(pin) = option_env!("SUNDAY_PACKAGED_CROSSDESK_POLICY_SHA256") else {
                return Activation::Unconfigured;
            };
            let try_prepare = || {
                let exe = std::env::current_exe().map_err(|_| "cannot locate Sunday")?;
                let local = std::env::var_os("LOCALAPPDATA").ok_or("per-user data unavailable")?;
                prepare(
                    exe.parent()
                        .ok_or("cannot locate the installation directory")?,
                    Path::new(&local),
                    pin,
                )
            };
            match try_prepare() {
                Ok(activation) => Activation::Ready(activation),
                Err(reason) => {
                    eprintln!("[sunday] packaged CrossDesk inactive: {reason}");
                    Activation::Rejected
                }
            }
        })
    }

    #[cfg(test)]
    mod tests {
        use super::{prepare, verify_policy, RELEASE_POLICY_NAME};
        use sha2::{Digest, Sha256};

        // Isolated verifier fixture; never used by an executable build or provider.
        const SYNTHETIC: &[u8] = br#"{"mode":"official-crossdesk","officialUseApproved":true}"#;
        fn hash(b: &[u8]) -> String {
            format!("{:x}", Sha256::digest(b))
        }

        #[test]
        fn only_the_pinned_minimal_policy_is_a_valid_launch_input() {
            assert!(verify_policy(SYNTHETIC, &hash(SYNTHETIC)));
            assert!(!verify_policy(SYNTHETIC, &"0".repeat(64)));
            for bytes in [
                br#"{"mode":"official-crossdesk","officialUseApproved":false}"#.as_slice(),
                br#"{"mode":"official-crossdesk","officialUseApproved":"true"}"#,
                br#"{"mode":"official-crossdesk","officialUseApproved":true,"path":"another-machine"}"#,
                br#"{"mode":"private","officialUseApproved":true}"#,
                br#"{"mode":"official-crossdesk","officialUseApproved":false,"officialUseApproved":true}"#,
            ] {
                assert!(!verify_policy(bytes, &hash(bytes)));
            }
        }

        #[test]
        fn approval_is_checked_before_creation_and_only_a_fresh_user_root_is_used() {
            use std::{
                fs,
                sync::atomic::{AtomicU64, Ordering},
            };
            static COUNTER: AtomicU64 = AtomicU64::new(0);
            let dir = std::env::temp_dir().join(format!(
                "sunday-owner-plan-{}-{}",
                std::process::id(),
                COUNTER.fetch_add(1, Ordering::Relaxed)
            ));
            fs::create_dir(&dir).unwrap();
            let app = dir.join("installed");
            let user = dir.join("different-user-data");
            fs::create_dir(&app).unwrap();
            fs::create_dir(&user).unwrap();
            fs::write(
                app.join("sunday-p2p.exe"),
                b"inert broker fixture, never launched",
            )
            .unwrap();
            assert!(prepare(&app, &user, &hash(SYNTHETIC)).is_err());
            fs::write(app.join(RELEASE_POLICY_NAME), SYNTHETIC).unwrap();
            assert!(prepare(&app, &user, &"a".repeat(64)).is_err());
            assert!(!user.join("Sunday").exists());
            let launch = prepare(&app, &user, &hash(SYNTHETIC)).unwrap();
            assert_eq!(launch.profile, user.join("Sunday").join("CrossDesk"));
            assert_eq!(launch.broker, app.join("sunday-p2p.exe"));
            assert!(fs::read_dir(&launch.profile).unwrap().next().is_none());
            drop(launch);
            // Only remove the three explicit synthetic leaf paths and empty ancestors.
            fs::remove_file(app.join(RELEASE_POLICY_NAME)).unwrap();
            fs::remove_file(app.join("sunday-p2p.exe")).unwrap();
            fs::remove_dir(user.join("Sunday").join("CrossDesk")).unwrap();
            fs::remove_dir(user.join("Sunday")).unwrap();
            fs::remove_dir(user).unwrap();
            fs::remove_dir(app).unwrap();
            fs::remove_dir(dir).unwrap();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::can_confirm_remote_pair;

    #[test]
    fn original_pair_requires_the_live_original_broker_never_a_legacy_flag() {
        assert!(can_confirm_remote_pair(true, true, true, false));
        assert!(!can_confirm_remote_pair(true, true, false, true));
        assert!(!can_confirm_remote_pair(false, true, true, false));
        assert!(can_confirm_remote_pair(true, false, false, true));
        assert!(!can_confirm_remote_pair(true, false, false, false));
    }
}
