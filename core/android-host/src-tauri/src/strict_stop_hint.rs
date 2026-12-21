// Recognize the existing stock viewer's one exact strict STOP solely for an
// optional transport hint. Failure always leaves the original RPC unchanged.
// Tauri requestRemoteHttp encodes the canonical one-key JSON body in base64.
const STRICT_V1_BODY_BASE64: &str = "eyJjcm9zc0Rlc2tSZWNvdmVyeVN0b3BWZXJzaW9uIjoxfQ=="; // {"crossDeskRecoveryStopVersion":1}

pub(super) fn previous_session<'a>(
    rpc: &str, params: &'a serde_json::Value, peer: Option<&str>, epoch: Option<u64>,
) -> Option<&'a str> {
    if rpc != "core_http" || params.get("method")?.as_str()? != "POST"
        || !matches!(params.get("path")?.as_str()?,
            "/native-remote-desktop/stop" | "/api/core/native-remote-desktop/stop")
        || peer.is_none_or(str::is_empty)
        || epoch.is_none_or(|n| n == 0 || n > 9_007_199_254_740_991)
        || params.get("body_b64")?.as_str()? != STRICT_V1_BODY_BASE64
    {
        return None;
    }
    let mut matching = params.get("headers")?.as_object()?.iter().filter(|(name,_)|
        name.eq_ignore_ascii_case("X-Sunday-Remote-Session"));
    let (_, value)=matching.next()?;
    if matching.next().is_some() { return None; }
    let session=value.as_str()?;
    // Core creates this session with secrets.token_urlsafe(16); no media wire id.
    (session.len()==22 && session.bytes().all(|b|b.is_ascii_alphanumeric() || b==b'-'||b==b'_'))
        .then_some(session)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    const OLD: &str="w8AaGZsOOx6n2BY4q8etOA";
    fn request(path:&str)->serde_json::Value {
        json!({"method":"POST","path":path,"headers":{"X-Sunday-Remote-Session":OLD,
            "Content-Type":"application/json"},"body_b64":STRICT_V1_BODY_BASE64})
    }
    #[test] fn exact_actual_viewer_and_canonical_relay_path() {
        for path in ["/native-remote-desktop/stop","/api/core/native-remote-desktop/stop"] {
            assert_eq!(previous_session("core_http",&request(path),Some("proved_peer"),Some(7)),Some(OLD));
        }
    }
    #[test] fn unrelated_rpc_path_or_verb_no_hint() {
        let mut r=request("/native-remote-desktop/stop");
        assert!(previous_session("ping",&r,Some("p"),Some(7)).is_none());
        for p in ["/native-remote-desktop/state","/native-remote-desktop/stop?x=1","//api/core/native-remote-desktop/stop","/api/core/native-remote-desktop/stop/"] {
            assert!(previous_session("core_http",&request(p),Some("p"),Some(7)).is_none());
        }
        r["method"]=json!("GET");
        assert!(previous_session("core_http",&r,Some("p"),Some(7)).is_none());
    }
    #[test] fn no_unscoped_expected_link() {
        let r=request("/native-remote-desktop/stop");
        for (p,e) in [(None,Some(7)),(Some(""),Some(7)),(Some("p"),None),(Some("p"),Some(0)),(Some("p"),Some(u64::MAX))] {
            assert!(previous_session("core_http",&r,p,e).is_none());
        }
    }
    #[test] fn spoofed_or_missing_session_never_a_hint() {
        let mut r=request("/native-remote-desktop/stop");
        r["headers"]["x-sunday-remote-session"]=json!(OLD);
        assert!(previous_session("core_http",&r,Some("p"),Some(7)).is_none());
        r["headers"]=json!({"X-Sunday-Remote-Session": 12});
        assert!(previous_session("core_http",&r,Some("p"),Some(7)).is_none());
        r["headers"]=json!({"X-Sunday-Remote-Session": "not a valid identifier"});
        assert!(previous_session("core_http",&r,Some("p"),Some(7)).is_none());
    }
    #[test] fn v1_only_not_legacy_extra_fields_or_duplicate_json() {
        let mut r=request("/native-remote-desktop/stop");
        for body in ["","e30=","eyJjcm9zc0Rlc2tSZWNvdmVyeVN0b3BWZXJzaW9uIjoyfQ==",
            "eyJjcm9zc0Rlc2tSZWNvdmVyeVN0b3BWZXJzaW9uIjoxLCJ4IjoxfQ==",
            "eyJjcm9zc0Rlc2tSZWNvdmVyeVN0b3BWZXJzaW9uIjoxLCJjcm9zc0Rlc2tSZWNvdmVyeVN0b3BWZXJzaW9uIjoxfQ=="] {
            r["body_b64"]=json!(body);
            assert!(previous_session("core_http",&r,Some("p"),Some(7)).is_none());
        }
    }
}
