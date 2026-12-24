fn main() {
    // The Windows icon is consumed by tauri-build as a separate resource.
    // An icon-only update must relink the executable even with a warm Cargo cache.
    println!("cargo:rerun-if-changed=icons/icon.ico");
    tauri_build::build();
}
