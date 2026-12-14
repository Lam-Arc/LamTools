fn main() {
    for name in [
        "SUNDAY_BUILD_MANAGED_RTC_SDK",
        "SUNDAY_ENABLE_NATIVE_MEDIA_CANDIDATE",
        "SUNDAY_REMOTE_BACKEND",
    ] {
        println!("cargo:rerun-if-env-changed={name}");
    }

    if std::env::var("CARGO_CFG_TARGET_OS").ok().as_deref() == Some("android")
        && std::env::var("SUNDAY_BUILD_MANAGED_RTC_SDK").ok().as_deref() == Some("1")
    {
        assert!(
            std::env::var("SUNDAY_ENABLE_NATIVE_MEDIA_CANDIDATE").ok().as_deref() == Some("1")
                && std::env::var("SUNDAY_REMOTE_BACKEND").ok().as_deref() == Some("minirtc"),
            "Managed Android MiniRTC requires SUNDAY_ENABLE_NATIVE_MEDIA_CANDIDATE=1 and SUNDAY_REMOTE_BACKEND=minirtc"
        );
    }

    println!("cargo:rerun-if-changed=../../ui/dist-android-app");
    tauri_build::build()
}
