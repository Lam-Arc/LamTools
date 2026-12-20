// user:“尤其是代理、加速和下载的关系”+(只在控制器决定本机可用出口，宿主保留显式配置与例外规则)
use crate::state::{Controller, Reply};
use serde_json::{json, Value};

pub const MIXED: u16 = 17890;
impl Controller {
    pub async fn start_subscription(&mut self, params: Value) -> Reply {
        let result = self.engines.start_proxy(params).await?;
        self.proxy_expected = true;
        self.accelerator.set_fallback(Some(MIXED));
        Ok(result)
    }

    pub async fn stop_subscription(&mut self) -> Reply {
        self.rollback_endpoint(MIXED).await?;
        self.pause_proxy_downloads().await?;
        self.proxy_expected = false;
        self.accelerator.set_fallback(None);
        self.engines.stop_proxy().await
    }

    pub fn routes(&self) -> Value {
        let port = self.accelerator.port;
        let distribution = if port != 0 {
            json!({"kind":"accelerator","port":port})
        } else if self.proxy_expected {
            json!({"kind":"proxy","port":MIXED})
        } else {
            Value::Null
        };
        json!({"automatic":if port==0 {"direct"}else{"accelerator"},
            "distribution":distribution,"proxy":self.proxy_expected})
    }

    pub async fn switch_local(&mut self, enabled: bool) -> Reply {
        let previous = self.accelerator.port;
        let preference = self.saved.local_enabled;
        if !enabled {
            self.rollback_endpoint(previous).await?;
        }
        if enabled {
            self.accelerator
                .start(self.proxy_expected.then_some(MIXED))
                .await?;
        }
        let next = enabled.then_some(self.accelerator.port);
        self.saved.local_enabled = Some(enabled);
        let change = async {
            if previous != next.unwrap_or_default() {
                self.reroute_auto_downloads(next).await?;
            }
            self.persist()
        }
        .await;
        if let Err(err) = change {
            self.saved.local_enabled = preference;
            if previous != next.unwrap_or_default() {
                if self
                    .reroute_auto_downloads((previous != 0).then_some(previous))
                    .await
                    .is_err()
                {
                    return Err(format!("{err}；部分任务线路未恢复，请重试切换"));
                }
            }
            if previous == 0 {
                self.accelerator.stop();
            }
            return Err(err);
        }
        if !enabled {
            self.accelerator.stop();
        }
        Ok(self.accelerator.status())
    }
}

pub fn loopback(host: &str) -> bool {
    let host = host.trim_end_matches('.');
    host.eq_ignore_ascii_case("localhost")
        || host.to_ascii_lowercase().ends_with(".localhost")
        || host
            .trim_matches(['[', ']'])
            .parse::<std::net::IpAddr>()
            .is_ok_and(|ip| ip.is_loopback())
}

pub fn legacy(row: &Value, options: &Value) -> Result<&'static str, String> {
    match row.get("route").and_then(Value::as_str) {
        Some("proxy") => Ok("proxy"),
        Some("auto") => Ok("auto"),
        Some("direct") => Ok("direct"),
        None if row.get("route").is_none() => match options["all-proxy"].as_str() {
            None | Some("") => Ok("direct"),
            Some("http://127.0.0.1:17890") => Ok("proxy"),
            Some(url) if url.starts_with("http://127.0.0.1:") => Ok("auto"),
            _ => Err("无法确认旧任务的代理线路".into()),
        },
        _ => Err("下载线路无效".into()),
    }
}
pub fn route(
    p: &Value,
    accelerator_port: Option<u16>,
    proxy_running: bool,
) -> Result<(&'static str, String), String> {
    let mode = if let Some(value) = p.get("route") {
        value.as_str().ok_or("下载线路无效")?
    } else if let Some(value) = p.get("proxy") {
        if value.as_bool().ok_or("proxy 必须是布尔值")? {
            "proxy"
        } else {
            "direct"
        }
    } else {
        "auto"
    };
    match mode {
        "auto" => Ok((
            "auto",
            accelerator_port
                .filter(|p| *p > 0)
                .map(|p| format!("http://127.0.0.1:{p}"))
                .unwrap_or_default(),
        )),
        "direct" => Ok(("direct", String::new())),
        "proxy" if proxy_running => Ok(("proxy", format!("http://127.0.0.1:{MIXED}"))),
        "proxy" => Err("请先启动代理".into()),
        _ => Err("下载线路应为 auto、direct 或 proxy".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn legacy_and_local() {
        assert_eq!(
            legacy(&json!({}), &json!({"all-proxy":"http://127.0.0.1:17890"})).unwrap(),
            "proxy"
        );
        assert!(legacy(&json!({}), &json!({"all-proxy":"http://unknown"})).is_err());
        for h in ["localhost.", "test.localhost", "127.0.0.2", "[::1]"] {
            assert!(loopback(h));
        }
        assert!(!loopback("localhost.example.org"));
    }
}
