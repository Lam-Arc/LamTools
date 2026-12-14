//! Installed Android build metadata for the remote-session trace. No other package fields.
use serde::Serialize;

#[derive(Clone, Default, Serialize)]
pub(crate) struct RemoteTraceBuild {
    #[serde(skip_serializing_if = "Option::is_none")]
    name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    code: Option<u64>,
}

#[cfg(any(target_os = "android", test))]
impl RemoteTraceBuild {
    fn new(name: Option<String>, code: i64) -> Self {
        Self {
            name: name.filter(|name| !name.trim().is_empty()),
            // The trace expects a JS number; omit corrupt/unrepresentable version codes.
            code: u64::try_from(code)
                .ok()
                .filter(|code| (1..=9_007_199_254_740_991).contains(code)),
        }
    }
}

#[cfg(target_os = "android")]
static BUILD: std::sync::OnceLock<RemoteTraceBuild> = std::sync::OnceLock::new();

#[cfg(target_os = "android")]
pub(crate) fn record(name: Option<String>, code: i64) {
    let candidate = RemoteTraceBuild::new(name, code);
    if candidate.name.is_some() || candidate.code.is_some() {
        // Activity recreation should not change a process's installed build.
        let _ = BUILD.set(candidate);
    }
}

#[tauri::command]
pub(crate) fn mobile_remote_trace_build() -> RemoteTraceBuild {
    #[cfg(target_os = "android")]
    {
        BUILD.get().cloned().unwrap_or_default()
    }
    #[cfg(not(target_os = "android"))]
    {
        RemoteTraceBuild::default()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, to_value};

    #[test]
    fn serializes_only_installed_name_and_long_code() {
        let value = RemoteTraceBuild::new(Some("0.1.6-qa-livevideo-v4-trace".into()), 4_294_968_314);
        assert_eq!(
            to_value(value).unwrap(),
            json!({"name": "0.1.6-qa-livevideo-v4-trace", "code": 4_294_968_314_u64})
        );
    }

    #[test]
    fn omits_invalid_and_missing_values_without_fabricating_a_build() {
        assert_eq!(
            to_value(RemoteTraceBuild::new(Some(" ".into()), -1)).unwrap(),
            json!({})
        );
        assert_eq!(
            to_value(RemoteTraceBuild::new(None, 1018)).unwrap(),
            json!({"code": 1018})
        );
        assert_eq!(
            to_value(RemoteTraceBuild::new(Some("v1018".into()), 9_007_199_254_740_992)).unwrap(),
            json!({"name": "v1018"})
        );
    }
}
