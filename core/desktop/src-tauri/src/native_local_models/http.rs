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
    let result = request_owned(base, "/api/core/local-models", payload, timeout)?;
    if result.get("busy").is_none() {
        return Err(result["error"]
            .as_str()
            .unwrap_or("本机服务返回无效结果。")
            .to_owned());
    }
    Ok(result)
}

#[cfg(windows)]
pub(crate) fn realtime_start(base: &str, payload: Value) -> Result<Value, String> {
    request_owned(base, "/api/core/realtime", payload, Duration::from_secs(10))
}

// Status reads are observational; a transport failure says nothing about the model process.
fn status_transport_error(error: &ureq::Error, timeout: Duration) -> String {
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
    eprintln!("[sunday] local-models status: {kind}; timeout={timeout:?}; error={error}");
    if matches!(error, ureq::Error::Timeout(_))
        || matches!(error, ureq::Error::Io(e) if e.kind() == ErrorKind::TimedOut)
    {
        format!("本机模型状态{kind}（{:.1} s）", timeout.as_secs_f64())
    } else {
        format!("本机模型状态{kind}（{error}）")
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
    let mut reply = agent
        .post(format!("{}{endpoint}", base.trim_end_matches('/')))
        .header("X-Sunday-Models", token()?)
        .send_json(payload)
        .map_err(|error| {
            if status_read {
                status_transport_error(&error, timeout)
            } else {
                "本机模型服务不可用，请确认已更新并重启桌面端。".to_owned()
            }
        })?;
    let ok = reply.status().is_success();
    let result: Value = reply.body_mut().read_json().map_err(|error| {
        if status_read {
            status_transport_error(&error, timeout)
        } else {
            "本机服务返回无效结果。".to_owned()
        }
    })?;
    if !ok {
        return Err(result["detail"]
            .as_str()
            .unwrap_or("本机服务拒绝此请求。")
            .to_owned());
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
        assert!(status_transport_error(&refused, Duration::from_secs(15)).contains("连接被拒绝"));
        assert!(status_transport_error(&reset, Duration::from_secs(15)).contains("连接中断"));
    }
}
