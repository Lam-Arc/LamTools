use std::{
    ffi::OsStr,
    fs::{self, File, Metadata},
    io::{self, Read},
    path::{Path, PathBuf},
    sync::atomic::{AtomicU64, Ordering},
};

const CONTROL_DESCRIPTOR: &str = "device-control.json";
static NEXT_STAGE: AtomicU64 = AtomicU64::new(0);

fn metadata(path: &Path) -> io::Result<Option<Metadata>> {
    match fs::symlink_metadata(path) {
        Ok(info) => Ok(Some(info)),
        Err(err) if err.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(err) => Err(err),
    }
}

fn is_generated(name: &OsStr, top_level: bool) -> bool {
    top_level && name == CONTROL_DESCRIPTOR
}

fn has_files(path: &Path, top_level: bool) -> io::Result<bool> {
    let Some(info) = metadata(path)? else {
        return Ok(false);
    };
    if !info.is_dir() {
        return Ok(true);
    }
    for entry in fs::read_dir(path)? {
        let entry = entry?;
        if !is_generated(&entry.file_name(), top_level) && has_files(&entry.path(), false)? {
            return Ok(true);
        }
    }
    Ok(false)
}

/// Do not prune a different, unverified image left by an earlier attempt.
pub(super) fn rootfs_has_legacy_payload(rootfs: &Path) -> io::Result<bool> {
    if has_files(&rootfs.join("root/.sunday"), true)? {
        return Ok(true);
    }
    for name in ["core.db", "core.db-wal", "core.db-journal"] {
        if metadata(&rootfs.join("opt/sunday/data").join(name))?.is_some() {
            return Ok(true);
        }
    }
    Ok(false)
}

fn make_stage(parent: &Path) -> io::Result<PathBuf> {
    loop {
        let serial = NEXT_STAGE.fetch_add(1, Ordering::Relaxed);
        let stage = parent.join(format!(".userdata-migrate-{}-{serial}", std::process::id()));
        match fs::create_dir(&stage) {
            Ok(()) => return Ok(stage),
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(error),
        }
    }
}

fn same_contents(source: &Path, destination: &Path) -> io::Result<bool> {
    let (mut left, mut right) = (File::open(source)?, File::open(destination)?);
    let mut size = left.metadata()?.len();
    if size != right.metadata()?.len() {
        return Ok(false);
    }
    let (mut a, mut b) = ([0; 16 * 1024], [0; 16 * 1024]);
    while size > 0 {
        let count = size.min(a.len() as u64) as usize;
        left.read_exact(&mut a[..count])?;
        right.read_exact(&mut b[..count])?;
        if a[..count] != b[..count] {
            return Ok(false);
        }
        size -= count as u64;
    }
    Ok(left.read(&mut a[..1])? == 0 && right.read(&mut b[..1])? == 0)
}

fn sync_directory(path: &Path) -> io::Result<()> {
    #[cfg(unix)]
    File::open(path)?.sync_all()?;
    #[cfg(not(unix))]
    let _ = path;
    Ok(())
}

fn merge_tree(
    source: &Path,
    destination: &Path,
    stage: &Path,
    top_level: bool,
    copy: &impl Fn(&Path, &Path) -> io::Result<()>,
) -> io::Result<()> {
    if !fs::symlink_metadata(source)?.is_dir() {
        return Err(io::Error::other(format!(
            "not a legacy data directory: {}",
            source.display()
        )));
    }
    match metadata(destination)? {
        None => fs::create_dir(destination)?,
        Some(info) if info.is_dir() => {}
        Some(_) => {
            return Err(io::Error::other(format!(
                "not a data directory: {}",
                destination.display()
            )))
        }
    }
    for entry in fs::read_dir(source)? {
        let entry = entry?;
        let name = entry.file_name();
        if is_generated(&name, top_level) {
            continue;
        }
        let (from, to) = (entry.path(), destination.join(name));
        let kind = entry.file_type()?;
        if kind.is_dir() {
            merge_tree(&from, &to, stage, false, copy)?;
        } else if kind.is_file() {
            match metadata(&to)? {
                Some(info) if info.is_file() && same_contents(&from, &to)? => {}
                Some(_) => {
                    return Err(io::Error::new(
                        io::ErrorKind::AlreadyExists,
                        format!("different current file exists: {}", to.display()),
                    ))
                }
                None => {
                    copy(&from, stage)?;
                    // Both paths are on the same private filesystem; create the name only
                    // after the bytes are durable, and never replace a concurrent writer.
                    let result = fs::hard_link(stage, &to);
                    let _ = fs::remove_file(stage);
                    result?;
                }
            }
        } else {
            return Err(io::Error::other(format!(
                "unsupported legacy entry: {}",
                from.display()
            )));
        }
    }
    sync_directory(destination)
}

fn migrate_with(
    legacy: &Path,
    userdata: &Path,
    copy: &impl Fn(&Path, &Path) -> io::Result<()>,
) -> io::Result<()> {
    if !has_files(legacy, true)? {
        return Ok(());
    }
    let parent = userdata
        .parent()
        .ok_or_else(|| io::Error::other("missing userdata parent"))?;
    let stage = make_stage(parent)?;
    let incoming = stage.join("incoming");
    let result =
        merge_tree(legacy, userdata, &incoming, true, copy).and_then(|_| sync_directory(parent));
    let _ = fs::remove_file(&incoming);
    let _ = fs::remove_dir(&stage);
    result
}

pub(super) fn migrate_legacy_userdata(legacy: &Path, userdata: &Path) -> io::Result<()> {
    migrate_with(legacy, userdata, &|source, staged| {
        let mut input = File::open(source)?;
        let expected = input.metadata()?;
        let mut output = File::options().create_new(true).write(true).open(staged)?;
        if io::copy(&mut input, &mut output)? != expected.len()
            || input.metadata()?.modified()? != expected.modified()?
        {
            return Err(io::Error::other("legacy file changed during migration"));
        }
        output.set_permissions(expected.permissions())?;
        output.sync_all()
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> (tempfile::TempDir, PathBuf, PathBuf) {
        let temp = tempfile::tempdir().unwrap();
        let prior = temp.path().join("rootfs-prior");
        let home = prior.join("root/.sunday");
        let userdata = temp.path().join("userdata");
        fs::create_dir_all(home.join("core/config")).unwrap();
        fs::write(home.join("core/config/models.json"), b"legacy models").unwrap();
        (temp, prior, userdata)
    }

    #[test]
    fn merges_into_directory_already_created_by_the_host() {
        let (_temp, prior, userdata) = fixture();
        let legacy = prior.join("root/.sunday");
        fs::create_dir_all(&userdata).unwrap();
        fs::write(
            userdata.join("device-control.json"),
            b"current runtime endpoint",
        )
        .unwrap();
        fs::write(
            legacy.join("device-control.json"),
            b"regenerated old endpoint",
        )
        .unwrap();

        migrate_legacy_userdata(&legacy, &userdata).unwrap();
        migrate_legacy_userdata(&legacy, &userdata).unwrap();
        assert_eq!(
            fs::read(userdata.join("core/config/models.json")).unwrap(),
            b"legacy models"
        );
        assert_eq!(
            fs::read(userdata.join("device-control.json")).unwrap(),
            b"current runtime endpoint"
        );
        assert!(legacy.join("core/config/models.json").is_file());
    }

    #[test]
    fn interrupted_copy_publishes_no_partial_file_and_keeps_legacy_source_for_retry() {
        let (_temp, prior, userdata) = fixture();
        let legacy = prior.join("root/.sunday");
        let relative = "core/config/models.json";

        let fail = |_: &Path, destination: &Path| {
            fs::write(destination, b"partial write")?;
            Err(io::Error::other("simulated full storage"))
        };
        assert!(migrate_with(&legacy, &userdata, &fail).is_err());
        assert!(!userdata.join(relative).exists());
        assert_eq!(fs::read(legacy.join(relative)).unwrap(), b"legacy models");
        migrate_legacy_userdata(&legacy, &userdata).unwrap();
        assert_eq!(fs::read(userdata.join(relative)).unwrap(), b"legacy models");
    }

    #[test]
    fn conflicting_settings_leave_both_generations_unchanged() {
        let (_temp, prior, userdata) = fixture();
        let legacy = prior.join("root/.sunday");
        let relative = "core/config/models.json";
        fs::create_dir_all(userdata.join("core/config")).unwrap();
        // Same size, unequal content: do not treat length as proof of identity.
        fs::write(userdata.join(relative), b"newest models").unwrap();

        assert!(migrate_legacy_userdata(&legacy, &userdata).is_err());
        assert_eq!(fs::read(userdata.join(relative)).unwrap(), b"newest models");
        assert_eq!(fs::read(legacy.join(relative)).unwrap(), b"legacy models");
    }

    #[test]
    fn cleanup_can_distinguish_empty_images_from_unverified_user_files() {
        let (temp, prior, _) = fixture();
        let usable = temp.path().join("rootfs-other");
        fs::create_dir_all(usable.join("root/.sunday/work")).unwrap();
        fs::write(
            usable.join("root/.sunday/device-control.json"),
            b"generated",
        )
        .unwrap();

        assert!(!rootfs_has_legacy_payload(&usable).unwrap());
        assert!(rootfs_has_legacy_payload(&prior).unwrap());
        fs::create_dir_all(usable.join("opt/sunday/data")).unwrap();
        fs::write(usable.join("opt/sunday/data/core.db-wal"), b"retained WAL").unwrap();
        assert!(rootfs_has_legacy_payload(&usable).unwrap());
    }

    #[test]
    fn install_stops_before_deleting_or_recording_a_new_version_if_migration_fails() {
        let source = include_str!("runtime.rs");
        let install = source.split("pub fn install(").nth(1).unwrap();
        let migrate = install
            .split("migrate_legacy_userdata(")
            .nth(1)
            .expect("install must migrate .sunday before any destructive action");
        let guarded = migrate.split("let rootfs =").next().unwrap();
        assert!(guarded.contains("保留旧运行时") && guarded.contains(")?;"));
        let delete_pos = install.find("remove_dir_all(&rootfs)").unwrap();
        assert!(install.find("migrate_legacy_userdata(").unwrap() < delete_pos);
        assert!(delete_pos < install.find("std::fs::write(marker_path").unwrap());
    }
}
