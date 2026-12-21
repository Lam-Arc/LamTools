// user:“内置浏览器、网页要能正常打开”+(外站是不可信输入：顶层导航只放行 http/https，地址栏输入要能区分网址与搜索词，规则只留一份)。
use crate::browser::BrowserError;
use serde::Serialize;

/// 默认搜索引擎：模板里的 `{query}` 会被百分号编码后的关键词替换。
pub const DEFAULT_SEARCH_NAME: &str = "Bing";
pub const DEFAULT_SEARCH_TEMPLATE: &str = "https://www.bing.com/search?q={query}";

/// 除空白页外，顶层导航明确拒绝的协议。`blob:` 只允许页面内部使用，不允许成为顶层文档。
// user:“地址栏里输入「天气」能搜到结果”+(搜索词走搜索引擎模板，不能被当成域名)。
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct SearchEngine {
    pub name: String,
    pub template: String,
}

impl SearchEngine {
    pub fn default_engine() -> Self {
        Self { name: DEFAULT_SEARCH_NAME.to_string(), template: DEFAULT_SEARCH_TEMPLATE.to_string() }
    }

    pub fn url_for(&self, query: &str) -> Result<String, BrowserError> {
        let query = query.trim();
        if query.is_empty() {
            return Err(BrowserError::new("invalid_url", "请输入要搜索的内容", false));
        }
        let encoded = urlencoding::encode(query);
        let raw = self.template.replace("{query}", &encoded);
        let parsed = parse_web(&raw)?;
        Ok(parsed.to_string())
    }
}

impl Default for SearchEngine {
    fn default() -> Self {
        Self::default_engine()
    }
}

/// 地址栏输入的分类结果。
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum AddressInput {
    Url(String),
    Search(String),
}

/// 普通网页和浏览器的精确空白页。其它 about: 页面仍不是网页地址。
pub const BLANK_PAGE: &str = "about:blank";

/// The browser decides page security/origin policy. These classes only describe
/// whether a URL is a document, an action, or not an embedded-browser feature.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum BrowserTarget { Document, Action }

pub fn allowed_navigation(url: &url::Url) -> bool {
    browser_target(url).is_ok()
}

pub fn browser_target(url: &url::Url) -> Result<BrowserTarget, BrowserError> {
    use BrowserTarget::{Action, Document};
    match url.scheme() {
        "http" | "https" if url.host_str().is_some_and(|host| !host.is_empty()) => Ok(Document),
        "http" | "https" => Err(BrowserError::new("invalid_url", "请输入完整的网页地址", false)),
        "about" if url.path().eq_ignore_ascii_case("blank") => Ok(Document),
        "blob" | "data" | "file" => Ok(Document),
        "view-source" if url::Url::parse(url.path()).is_ok_and(|inner|
            inner.scheme() != "view-source" && matches!(browser_target(&inner), Ok(Document))) => Ok(Document),
        "view-source" => Err(protocol_error("查看源代码需要一个可在内置浏览器打开的文档地址")),
        "about" if url.path().eq_ignore_ascii_case("srcdoc") => Err(protocol_error("about:srcdoc 是嵌入网页的框架内容，不是独立网页")),
        "about" | "chrome" | "edge" | "chrome-untrusted" | "chrome-error" | "devtools" => {
            Err(protocol_error("这是浏览器的内部页面，请在对应的独立浏览器中打开"))
        }
        "tauri" | "asset" | "ipc" => Err(protocol_error("这是 Sunday 的应用内部地址，请从对应功能入口打开")),
        "ws" | "wss" => Err(protocol_error("这是 WebSocket 连接地址，请在网页或 WebSocket 客户端中使用")),
        "ftp" => Err(protocol_error("内置浏览器不能浏览 FTP，请使用 FTP 客户端")),
        "vbscript" => Err(protocol_error("当前浏览器引擎不执行 VBScript")),
        // JavaScript stays a browser action and is never evaluated by the host.
        // Other schemes are passed to the engine's OS protocol-launch flow.
        _ => Ok(Action),
    }
}

pub fn parse_target(raw: &str) -> Result<(url::Url, BrowserTarget), BrowserError> {
    let text = raw.trim();
    let parsed = if text.get(..BLANK_PAGE.len()).is_some_and(|part| part.eq_ignore_ascii_case(BLANK_PAGE))
        && matches!(text.as_bytes().get(BLANK_PAGE.len()), None | Some(b'#' | b'?'))
    {
        url::Url::parse(&format!("{BLANK_PAGE}{}", &text[BLANK_PAGE.len()..]))
    } else {
        url::Url::parse(text)
    }.map_err(|_| BrowserError::new("invalid_url", "请输入完整的网页地址", false))?;
    let target = browser_target(&parsed)?;
    Ok((parsed, target))
}

/// The search template remains a web URL, never a protocol action or a data page.
pub fn parse_web(raw: &str) -> Result<url::Url, BrowserError> {
    let (url, target) = parse_target(raw)?;
    if target == BrowserTarget::Document && matches!(url.scheme(), "http" | "https") {
        Ok(url)
    } else {
        Err(protocol_error("搜索服务需要 HTTP 或 HTTPS 地址"))
    }
}

pub fn protocol_error(message: &str) -> BrowserError {
    BrowserError::new("blocked_scheme", message, false)
}

/// 取显式写出的协议名。`localhost:3000` 这种 host:port 也会被这里切出一段，由调用方按端口判定。
fn explicit_scheme(raw: &str) -> Option<(&str, &str)> {
    let bytes = raw.as_bytes();
    if bytes.is_empty() || !bytes[0].is_ascii_alphabetic() {
        return None;
    }
    let mut index = 1;
    while index < bytes.len()
        && (bytes[index].is_ascii_alphanumeric() || matches!(bytes[index], b'+' | b'-' | b'.'))
    {
        index += 1;
    }
    if index < bytes.len() && bytes[index] == b':' {
        Some((&raw[..index], &raw[index + 1..]))
    } else {
        None
    }
}

fn host_of(text: &str) -> &str {
    let host = text.split(['/', '?', '#']).next().unwrap_or(text);
    match host.rsplit_once(':') {
        Some((name, port)) if !port.is_empty() && port.chars().all(|c| c.is_ascii_digit()) => name,
        _ => host,
    }
}

fn is_local_host(text: &str) -> bool {
    let host = text.split(['/', '?', '#']).next().unwrap_or(text);
    // IPv6 字面量在首版按本地地址处理（站点自测用），完整解析标为待验证。
    if host.starts_with('[') {
        return true;
    }
    let host = host_of(text);
    host.eq_ignore_ascii_case("localhost") || host.parse::<std::net::Ipv4Addr>().is_ok()
}

/// 像域名的判断只看主机的形状：不含空白、全 ASCII、带点，且最后一段是至少两位的字母（`v2.0` 走搜索）。
fn looks_like_domain(text: &str) -> bool {
    if text.is_empty() || text.chars().any(|c| c.is_whitespace()) || !text.is_ascii() {
        return false;
    }
    let host = host_of(text);
    if !host.contains('.') {
        return false;
    }
    match host.split('.').next_back() {
        Some(last) => last.len() >= 2 && last.chars().all(|c| c.is_ascii_alphabetic()),
        None => false,
    }
}

fn host_candidate(text: &str) -> String {
    let trimmed = text.trim_end_matches('/');
    let scheme = if is_local_host(trimmed) { "http" } else { "https" };
    if trimmed.contains('/') {
        format!("{scheme}://{trimmed}")
    } else {
        format!("{scheme}://{trimmed}/")
    }
}

// user:“地址栏输入网址、搜索、localhost 都要能用”+(同一个输入先按网址试，试不成才当搜索词)。
pub fn resolve_address(raw: &str, engine: &SearchEngine) -> Result<AddressInput, BrowserError> {
    let text = raw.trim();
    if text.is_empty() {
        return Err(BrowserError::new("invalid_url", "请输入网址或搜索内容", false));
    }
    if let Some((scheme, rest)) = explicit_scheme(text) {
        let port = rest.split(['/', '?', '#']).next().unwrap_or_default();
        let port_like = (scheme.eq_ignore_ascii_case("localhost") || looks_like_domain(scheme))
            && !port.is_empty()
            && port.chars().all(|c| c.is_ascii_digit());
        if !port_like {
            return Ok(AddressInput::Url(parse_target(text)?.0.to_string()));
        }
    }
    if is_local_host(text) || looks_like_domain(text) {
        if let Ok(parsed) = parse_web(&host_candidate(text)) {
            return Ok(AddressInput::Url(parsed.to_string()));
        }
    }
    Ok(AddressInput::Search(engine.url_for(text)?))
}

/// 导航目标：显式地址优先，其次搜索。只有普通网页和空白页能交给 WebView。
pub fn navigation_target(raw: &str, engine: &SearchEngine) -> Result<url::Url, BrowserError> {
    match resolve_address(raw, engine)? {
        AddressInput::Url(url) | AddressInput::Search(url) => parse_target(&url).map(|(url, _)| url),
    }
}

pub fn require_main(view: &tauri::Webview) -> Result<(), BrowserError> {
    // user:“只有主窗口能发命令”+(子 webview 加载的是不可信网页，不能反向指挥宿主)。
    if view.label() == "main" {
        Ok(())
    } else {
        Err(BrowserError::new("permission_denied", "此操作仅供主工作区使用", false))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn engine() -> SearchEngine {
        SearchEngine::default_engine()
    }

    fn kind(raw: &str) -> Result<AddressInput, BrowserError> {
        resolve_address(raw, &engine())
    }

    #[test]
    fn accepts_web_addresses() {
        for raw in [
            "https://example.com/docs",
            "http://example.com",
            "example.com",
            "example.com/path?q=1",
        ] {
            match kind(raw).unwrap() {
                AddressInput::Url(url) => assert!(url.starts_with("http"), "{raw} -> {url}"),
                AddressInput::Search(_) => panic!("{raw} 应该被识别成网址"),
            }
        }
    }

    #[test]
    fn local_hosts_use_plain_http() {
        for (raw, expected) in [
            ("localhost", "http://localhost/"),
            ("localhost:3000", "http://localhost:3000/"),
            ("127.0.0.1:5173", "http://127.0.0.1:5173/"),
            ("192.168.1.1", "http://192.168.1.1/"),
        ] {
            match kind(raw).unwrap() {
                AddressInput::Url(url) => assert_eq!(url, expected),
                AddressInput::Search(_) => panic!("{raw} 应该被识别成网址"),
            }
        }
    }

    #[test]
    fn keywords_become_search_queries() {
        for raw in ["天气", "好用的 网站", "rust cargo", "hello"] {
            match kind(raw).unwrap() {
                AddressInput::Search(url) => {
                    assert!(url.starts_with("https://"), "{raw} -> {url}");
                    assert!(!url.contains(' '), "搜索词必须编码");
                }
                AddressInput::Url(url) => panic!("{raw} 应该走搜索，实际是 {url}"),
            }
        }
    }

    #[test]
    fn search_query_is_percent_encoded() {
        let url = engine().url_for("a b&c").unwrap();
        assert!(url.contains("a%20b%26c"), "{url}");
    }

    #[test]
    fn browser_protocols_follow_their_native_roles() {
        use BrowserTarget::{Action, Document};
        for (raw, expected) in [
            ("file:///C:/example.html", Document),
            ("data:text/html,hello", Document),
            ("blob:https://example.com/id", Document),
            ("about:blank?other=1#section", Document),
            ("view-source:https://example.com/", Document),
            ("mailto:someone@example.com", Action),
            ("tel:123", Action),
            ("custom-protocol:resource", Action),
            ("javascript:void(0)", Action),
        ] {
            assert_eq!(parse_target(raw).unwrap().1, expected, "{raw}");
            assert!(matches!(kind(raw).unwrap(), AddressInput::Url(_)), "{raw}");
        }
        for raw in ["tauri://localhost", "asset://localhost/x.png", "ipc://localhost/x", "view-source:ipc://localhost/x", "about:srcdoc", "about:config", "chrome://settings", "edge://settings", "ws://example.com/socket", "wss://example.com/socket", "ftp://example.com/", "vbscript:1"] {
            let error = kind(raw).expect_err(raw);
            assert_eq!(error.code, "blocked_scheme", "{raw} -> {error:?}");
        }
    }

    #[test]
    fn normalizes_the_blank_page_name_without_losing_fragments() {
        assert_eq!(kind("about:blank").unwrap(), AddressInput::Url(BLANK_PAGE.into()));
        assert_eq!(kind("ABOUT:BLANK").unwrap(), AddressInput::Url(BLANK_PAGE.into()));
        assert_eq!(kind("ABOUT:BLANK#test").unwrap(), AddressInput::Url("about:blank#test".into()));
    }

    #[test]
    fn rejects_malformed_web_addresses() {
        for raw in ["https://", "http://", "https://?q=1"] {
            let error = kind(raw).expect_err(raw);
            assert!(matches!(error.code.as_str(), "invalid_url" | "blocked_scheme"), "{raw} -> {error:?}");
        }
    }

    #[test]
    fn navigation_target_is_always_web() {
        for raw in ["example.com", "天气", "localhost:8080"] {
            let url = navigation_target(raw, &engine()).unwrap();
            assert!(allowed_navigation(&url), "{raw} -> {url}");
        }
    }
}
