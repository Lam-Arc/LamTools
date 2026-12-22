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
        self.pause_proxy_downloads().await?;
        self.rollback_endpoint(MIXED).await?;
        self.proxy_expected = false;
        self.accelerator.set_fallback(None);
        self.engines.stop_proxy().await
    }

    pub fn download_route(
        &self, p: &Value, host: &str, scheme: &str, local: Option<u16>,
    ) -> Result<(&'static str, String), String> {
        let mode = requested_mode(p)?;
        if mode != "auto" {
            return if mode == "direct" {
                Ok(("direct", String::new()))
            } else if self.proxy_expected && self.engines.proxy.is_some() {
                Ok(("proxy", endpoint(MIXED)))
            } else {
                Err("请先开启代理".into())
            };
        }
        Ok(("auto", self.auto_policy.route(
            host, scheme, self.proxy_expected && self.engines.proxy.is_some(), local,
        )?))
    }

    pub fn routes(&self) -> Value {
        let port = self.accelerator.port;
        let proxy = if self.proxy_expected && self.engines.proxy.is_some() { MIXED } else { 0 };
        let distribution = if port != 0 {
            json!({"kind":"accelerator","port":port})
        } else if proxy != 0 {
            json!({"kind":"proxy","port":proxy})
        } else {
            Value::Null
        };
        json!({"automatic":if port==0 {"direct"}else{"accelerator"},
            "distribution":distribution,"proxy":self.proxy_expected,
            "proxy_endpoint":proxy,"accelerator_endpoint":port})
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
#[derive(Default, serde::Deserialize)]
#[serde(default)]
pub struct AutoPolicy {
    proxy: String,
    no_proxy: String,
    system_http: String,
    system_https: String,
    system_bypass: String,
}

impl AutoPolicy {
    fn route(&self, host: &str, scheme: &str, easy: bool, local: Option<u16>) -> Result<String, String> {
        let host = host.trim_matches(['[', ']']).trim_end_matches('.').to_ascii_lowercase();
        if loopback(&host) || self.no_proxy.split(',').any(|entry| manual_bypass(&host, entry)) {
            return Ok(String::new());
        }
        if !self.proxy.is_empty() {
            return aria_proxy(&self.proxy);
        }
        if easy {
            return Ok(endpoint(MIXED));
        }
        let system = if scheme.eq_ignore_ascii_case("http") { &self.system_http } else { &self.system_https };
        if !system.is_empty() {
            if self.system_bypass.split([';', ',']).any(|entry| system_bypass(&host, entry)) {
                return Ok(String::new());
            }
            return aria_proxy(system);
        }
        Ok(local.filter(|port| *port != 0).map(endpoint).unwrap_or_default())
    }
}

fn endpoint(port: u16) -> String {
    format!("http://127.0.0.1:{port}")
}

fn aria_proxy(value: &str) -> Result<String, String> {
    let parsed = reqwest::Url::parse(value).map_err(|_| "自动线路的代理地址无效")?;
    if parsed.scheme() != "http" {
        return Err("下载内核只支持 HTTP 代理。请为该任务选择直连，或在开启 Easy Net 后选择代理。".into());
    }
    // aria2 consumes credentials from the HTTP proxy URI over its existing local RPC.
    // Do not put this string in argv, durable task options, status results, or logs.
    Ok(value.to_string())
}

fn host_only(value: &str) -> &str {
    if let Some(bracketed) = value.strip_prefix('[') {
        return bracketed.split(']').next().unwrap_or(bracketed);
    }
    if let Some((host, port)) = value.split_once(':') {
        if !host.is_empty() && !port.is_empty() && port.bytes().all(|c| c.is_ascii_digit()) {
            return host;
        }
    }
    value
}

fn manual_bypass(host: &str, entry: &str) -> bool {
    let entry = entry.trim().to_ascii_lowercase();
    if entry == "*" {
        return true;
    }
    let entry = host_only(entry.trim_start_matches('*')).trim_end_matches('.');
    if let Some(bare) = entry.strip_prefix('.') {
        return host == bare || host.ends_with(entry);
    }
    !entry.is_empty() && host == entry
}

fn system_bypass(host: &str, pattern: &str) -> bool {
    let pattern = pattern.trim().trim_end_matches('.').to_ascii_lowercase();
    if pattern == "<local>" {
        return !host.is_empty() && !host.contains(['.', ':']);
    }
    if pattern.is_empty() {
        return false;
    }
    if let Some(suffix) = pattern.strip_prefix('.') {
        return host == suffix || host.ends_with(&pattern);
    }
    let pattern = host_only(&pattern);
    let (pattern, host) = (pattern.as_bytes(), host.as_bytes());
    let (mut p, mut h, mut retry, mut star) = (0, 0, 0, None);
    while h < host.len() {
        if p < pattern.len() && (pattern[p] == b'?' || pattern[p] == host[h]) {
            p += 1;
            h += 1;
        } else if p < pattern.len() && pattern[p] == b'*' {
            star = Some(p);
            p += 1;
            retry = h;
        } else if let Some(position) = star {
            retry += 1;
            h = retry;
            p = position + 1;
        } else {
            return false;
        }
    }
    pattern[p..].iter().all(|c| *c == b'*')
}

fn requested_mode(p: &Value) -> Result<&'static str, String> {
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
        "auto" => Ok("auto"),
        "direct" => Ok("direct"),
        "proxy" => Ok("proxy"),
        _ => Err("下载线路应为 auto、direct 或 proxy".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn auto_uses_platform_bypass_and_obeys_precedence() {
        let mut policy: AutoPolicy = serde_json::from_value(json!({
            "no_proxy":"exact.test,.corp.test", "system_http":"http://127.0.0.1:9010",
            "system_https":"http://127.0.0.1:9011",
            "system_bypass":"<local>;*.office.test;ops?.test;.private.test;[2001:db8::2]"
        })).unwrap();
        let route = |policy: &AutoPolicy, host, scheme, easy| {
            policy.route(host, scheme, easy, Some(9000)).unwrap()
        };
        assert_eq!(route(&policy, "external.test", "http", false), endpoint(9010));
        assert_eq!(route(&policy, "external.test", "https", false), endpoint(9011));
        for host in ["exact.test", "sub.corp.test", "test.localhost", "127.0.0.2", "[::1]"] {
            assert_eq!(route(&policy, host, "https", true), "");
        }
        assert_eq!(route(&policy, "sub.exact.test", "https", false), endpoint(9011));
        for host in ["printer", "pc.office.test", "ops1.test", "foo.private.test", "[2001:db8::2]"] {
            assert_eq!(route(&policy, host, "https", false), "");
        }
        assert_eq!(route(&policy, "external.test", "https", true), endpoint(MIXED));
        assert_eq!(route(&AutoPolicy::default(), "external.test", "https", false), endpoint(9000));
        policy.proxy = "http://fixture:secret@127.0.0.1:9012".into();
        assert_eq!(route(&policy, "external.test", "https", true), policy.proxy);
        policy.proxy = "socks5://fixture:secret@127.0.0.1:9012".into();
        let error = policy.route("external.test", "https", true, None).unwrap_err();
        assert!(!error.contains("secret") && !error.contains("9012"));
        assert_eq!(route(&policy, "exact.test", "https", true), "");
    }

    #[test]
    fn task_modes_distinguish_legacy_false_and_an_absent_selection() {
        assert_eq!(requested_mode(&json!({})).unwrap(), "auto");
        assert_eq!(requested_mode(&json!({"proxy":false})).unwrap(), "direct");
        assert_eq!(requested_mode(&json!({"proxy":true})).unwrap(), "proxy");
        assert_eq!(requested_mode(&json!({"route":"direct","proxy":true})).unwrap(), "direct");
        assert!(requested_mode(&json!({"route":"other"})).is_err());
    }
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
