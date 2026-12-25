// (只有主界面可管理本地引擎；不把令牌、命令行或任意可执行路径交给前端。)
use serde_json::Value;
use std::sync::OnceLock;
use std::time::Duration;

pub(crate) fn token() -> Result<&'static str, String> {
    static TOKEN: OnceLock<Result<String, String>> = OnceLock::new();
    TOKEN
        .get_or_init(|| {
            let mut bytes = [0; 32];
            getrandom::fill(&mut bytes).map_err(|_| "本机模型服务暂不可用".to_owned())?;
            Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
        })
        .as_ref()
        .map(String::as_str)
        .map_err(Clone::clone)
}

pub(crate) fn request(base: &str, payload: Value) -> Result<Value, String> {
    request_with_timeout(base, payload, Duration::from_secs(15))
}

// user:“本地轻量语音识别功能”+(仅语音引擎冷启动放宽等待时间，其余本地 IPC 仍为 15 秒)。
pub(super) fn request_with_timeout(
    base: &str,
    payload: Value,
    timeout: Duration,
) -> Result<Value, String> {
    let operation = native_operation_label(&payload);
    let result = request_owned(base, "/api/core/local-models", payload, timeout)?;
    let issue = match result.get("busy") {
        None => Some("缺少 busy 状态字段"),
        Some(value) if !value.is_boolean() => Some("busy 状态字段类型无效"),
        _ => None,
    };
    if let Some(issue) = issue {
        return Err(result["error"]
            .as_str()
            .map(str::to_owned)
            .unwrap_or_else(|| format!("本机服务返回无效结果（{operation}：{issue}）")));
    }
    Ok(result)
}

// Report the failed operation and contract, never the request contents. Keep
// the vocabulary closed so even an unexpected payload cannot enter diagnostics.
fn native_operation_label(payload: &Value) -> String {
    let action = match payload["action"].as_str() {
        Some(
            action @ ("status"
            | "stop"
            | "verify"
            | "retry"
            | "catalog_search"
            | "catalog_detail"
            | "catalog_link"
            | "catalog_revisions"
            | "library_download"
            | "library_import"
            | "library_configure"
            | "library_save_configuration"
            | "library_transfer"
            | "library_remove"
            | "library_connect"
            | "library_status"
            | "library_discover"
            | "library_move"
            | "tide_vision_config"
            | "tide_deploy"
            | "tide_import"
            | "gguf_projector"
            | "hub_status"
            | "hub_refresh"
            | "hub_deploy"
            | "storage"
            | "discover"
            | "plan"
            | "prepare"
            | "start_saved"
            | "switch_saved"
            | "pause_transfer"
            | "resume_transfer"
            | "deploy"
            | "import"
            | "dictation"
            | "read_aloud"),
        ) => action,
        _ => return "unknown-operation".to_owned(),
    };
    if !matches!(action, "dictation" | "read_aloud") {
        return action.to_owned();
    }
    let kind = match payload["request"]["kind"].as_str() {
        Some(
            kind @ ("status"
            | "install"
            | "install_turns"
            | "cancel_install"
            | "begin"
            | "feed"
            | "finish"
            | "abort"
            | "preferences_get"
            | "preferences_set"
            | "start"
            | "export_start"
            | "stream_start"
            | "stream_append"
            | "stream_finish"
            | "next"
            | "stop"
            | "workshop_start"
            | "workshop_status"
            | "workshop_download_status"
            | "workshop_download_prepare"
            | "workshop_cancel_prepare"
            | "workshop_prepare"
            | "workshop_import_assets"
            | "workshop_import_voice"
            | "workshop_cancel"
            | "workshop_voices"
            | "workshop_apply"
            | "workshop_transcribe"
            | "workshop_transcript"),
        ) => kind,
        _ => "unknown-kind",
    };
    format!("{action}/{kind}")
}

#[cfg(windows)]
pub(crate) fn realtime_start(base: &str, payload: Value) -> Result<Value, String> {
    request_owned(base, "/api/core/realtime", payload, Duration::from_secs(10))
}

// Status reads are observational; a transport failure says nothing about the model process.
fn transport_error(error: &ureq::Error, timeout: Duration, operation: &str) -> String {
    use std::io::ErrorKind;
    let kind = match error {
        ureq::Error::Timeout(_) => "读取超时",
        ureq::Error::Io(error) => match error.kind() {
            ErrorKind::TimedOut => "读取超时",
            ErrorKind::ConnectionRefused => "连接被拒绝",
            ErrorKind::ConnectionReset
            | ErrorKind::ConnectionAborted
            | ErrorKind::BrokenPipe
            | ErrorKind::UnexpectedEof => "连接中断",
            _ => "本机通信失败",
        },
        ureq::Error::ConnectionFailed => "连接失败",
        ureq::Error::Protocol(_) => "响应协议错误",
        _ => "请求失败",
    };
    eprintln!("[sunday] {operation}: {kind}; timeout={timeout:?}; error={error}");
    if matches!(error, ureq::Error::Timeout(_))
        || matches!(error, ureq::Error::Io(e) if e.kind() == ErrorKind::TimedOut)
    {
        format!("{operation}{kind}（{:.1} 秒），操作结果未确认。", timeout.as_secs_f64())
    } else {
        format!("{operation}{kind}（{error}）")
    }
}

pub(super) fn request_owned(
    base: &str,
    endpoint: &str,
    payload: Value,
    timeout: Duration,
) -> Result<Value, String> {
    let url = url::Url::parse(base).map_err(|_| "本机服务地址无效")?;
    if url.scheme() != "http"
        || url.host_str() != Some("127.0.0.1")
        || url.port().is_none()
        || !url.username().is_empty()
        || url.password().is_some()
        || url.path() != "/"
        || url.query().is_some()
        || url.fragment().is_some()
    {
        return Err("仅限本机服务".into());
    }
    let agent = ureq::Agent::config_builder()
        .proxy(None)
        .max_redirects(0)
        .http_status_as_error(false)
        .timeout_global(Some(timeout))
        .build()
        .new_agent();
    let status_read = endpoint == "/api/core/local-models"
        && payload.get("action").and_then(Value::as_str) == Some("status");
    let operation = if status_read {
        Some("本机模型状态")
    } else if endpoint == "/api/core/realtime" {
        Some("建立实时会话")
    } else {
        None
    };
    let mut reply = agent
        .post(format!("{}{endpoint}", base.trim_end_matches('/')))
        .header("X-Sunday-Models", token()?)
        .send_json(payload)
        .map_err(|error| {
            if let Some(operation) = operation {
                transport_error(&error, timeout, operation)
            } else {
                "本机模型服务不可用，请确认已更新并重启桌面端。".to_owned()
            }
        })?;
    let status = reply.status();
    let ok = status.is_success();
    let result: Value = reply.body_mut().read_json().map_err(|error| {
        if let Some(operation) = operation {
            transport_error(&error, timeout, operation)
        } else {
            "本机服务返回无效结果。".to_owned()
        }
    })?;
    if !ok {
        let detail = result["detail"].as_str().or_else(|| result["error"].as_str());
        return Err(match (operation, detail) {
            (Some(operation), Some(detail)) => format!("{operation}失败：{detail}"),
            (Some(operation), None) => format!("{operation}失败：HTTP {status}，本机服务未提供错误详情。"),
            (None, Some(detail)) => detail.to_owned(),
            (None, None) => "本机服务拒绝此请求。".to_owned(),
        });
    }
    Ok(result)
}

#[cfg(test)]
mod status_error_tests {
    use super::*;
    use std::io::{Error, ErrorKind};

    #[test]
    fn reports_connection_refusal_and_interruption_separately() {
        let refused = ureq::Error::Io(Error::from(ErrorKind::ConnectionRefused));
        let reset = ureq::Error::Io(Error::from(ErrorKind::ConnectionReset));
        assert!(transport_error(&refused, Duration::from_secs(15), "本机模型状态").contains("连接被拒绝"));
        assert!(transport_error(&reset, Duration::from_secs(15), "建立实时会话").contains("建立实时会话连接中断"));
        let timeout = ureq::Error::Io(Error::from(ErrorKind::TimedOut));
        assert!(transport_error(&timeout, Duration::from_secs(10), "建立实时会话").contains("10.0 秒"));
    }
}
