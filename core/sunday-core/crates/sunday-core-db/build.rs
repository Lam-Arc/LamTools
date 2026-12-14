use std::{env, fs, io, path::{Path, PathBuf}};

fn sources(root: &Path, result: &mut Vec<PathBuf>) -> io::Result<()> {
    for entry in fs::read_dir(root)? {
        let entry = entry?;
        if entry.file_type()?.is_dir() {
            sources(&entry.path(), result)?;
        } else if entry.path().extension().is_some_and(|ext| ext == "rs") {
            result.push(entry.path());
        }
    }
    Ok(())
}

fn main() -> io::Result<()> {
    // This is a build identity, not a security digest. Hash the same source
    // set the Python dev loader can see, normalizing Git checkout line endings.
    let crate_dir = PathBuf::from(env::var_os("CARGO_MANIFEST_DIR").expect("crate directory"));
    let workspace = crate_dir.parent().and_then(Path::parent).expect("workspace directory");
    let mut paths = vec![crate_dir.join("Cargo.toml"), crate_dir.join("build.rs"), workspace.join("Cargo.lock")];
    sources(&crate_dir.join("src"), &mut paths)?;
    let mut inputs = paths.into_iter().map(|path| {
        let name = path.strip_prefix(workspace).expect("relative workspace source")
            .to_string_lossy().replace('\\', "/");
        (name, path)
    }).collect::<Vec<_>>();
    inputs.sort_by(|left, right| left.0.cmp(&right.0));
    let mut fingerprint = 0xcbf29ce484222325u64;
    let mut add = |byte: u8| {
        fingerprint ^= u64::from(byte);
        fingerprint = fingerprint.wrapping_mul(0x100000001b3);
    };
    for (name, path) in inputs {
        println!("cargo:rerun-if-changed={}", path.display());
        for byte in name.bytes() {
            add(byte);
        }
        add(0);
        let bytes = fs::read(path)?;
        for (i, &byte) in bytes.iter().enumerate() {
            if byte != b'\r' || bytes.get(i + 1) != Some(&b'\n') {
                add(byte);
            }
        }
        add(0);
    }
    println!("cargo:rustc-env=SUNDAY_CORE_DB_SOURCE_ID={fingerprint}");
    Ok(())
}
