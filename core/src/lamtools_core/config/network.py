"""Sunday's outbound policy (Settings → General is the explicit override).

Loopback and General bypass rules are always direct. The explicit General
proxy wins; otherwise use the running Easy Net subscription, then the enabled
static Windows proxy, finally direct. DoH acceleration is only for anonymous
distribution reads when none of these proxies was selected. Never inherit
ambient proxy environment variables or change OS proxy settings.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
import ipaddress
import os
import re
import threading
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

from lamtools_core.config.settings_store import get_setting

NETWORK_NAMESPACE = "core.network"

PROXY_SCHEMES = frozenset({"http", "https", "socks5", "socks5h", "socks4"})

# Every spelling a spawned tool may consult.  They are cleared before the
# configured values are applied so an inherited value can never win.
_PROXY_ENV_NAMES = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
)

_CA_ENV_NAMES = ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS")

_TOKEN_RE = re.compile(r"^[A-Za-z0-9._*:\[\]-]+$")

_EMPTY_CONFIG: dict[str, str] = {"proxy": "", "no_proxy": "", "ca_cert": ""}


# Only Easy Net's owned controller can register application-local endpoints.
# Swap both together so an Agent request cannot see a stale subscription port.
_route_lock = threading.Lock()
_local_routes: tuple[object, str, str] | None = None


def register_easynet_routes(owner: object, *, proxy: str = "", accelerator: str = "") -> None:
    for endpoint in (proxy, accelerator):
        if endpoint:
            parsed = urlsplit(endpoint)
            if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
                    or not parsed.port or parsed.username or parsed.password
                    or parsed.path or parsed.query or parsed.fragment):
                raise ValueError("Easy Net route must be a loopback HTTP endpoint")
    global _local_routes
    with _route_lock:
        if proxy or accelerator:
            _local_routes = (owner, proxy, accelerator)
        elif _local_routes and _local_routes[0] is owner:
            _local_routes = None


def clear_local_route(owner: object) -> None:
    global _local_routes
    with _route_lock:
        if _local_routes and _local_routes[0] is owner:
            _local_routes = None


def easynet_routes() -> tuple[str, str]:
    with _route_lock:
        return _local_routes[1:] if _local_routes else ("", "")


def register_local_route(owner: object, proxy: str, *, kind: str = "accelerator") -> None:
    """Compatibility for callers registering one known local endpoint."""
    if kind == "accelerator":
        register_easynet_routes(owner, accelerator=proxy)
    elif kind == "proxy":
        register_easynet_routes(owner, proxy=proxy)
    else:
        raise ValueError("Unknown Easy Net route kind")


def local_route():
    """Compatibility view of the currently preferred Easy Net endpoint."""
    with _route_lock:
        if not _local_routes:
            return None
        owner, proxy, accelerator = _local_routes
        return (owner, "proxy", proxy) if proxy else (owner, "accelerator", accelerator)


def _text(value: Any) -> str:
    return str(value or "").strip()


def normalize_proxy(value: Any) -> str:
    """Return a validated proxy URL, or ``""`` for a direct connection."""
    raw = _text(value)
    if not raw:
        return ""
    parsed = urlsplit(raw)
    _ = parsed.port  # validation also rejects nonnumeric/out-of-range ports
    if parsed.scheme.lower() not in PROXY_SCHEMES or not parsed.netloc:
        raise ValueError("代理地址必须是形如 http://127.0.0.1:7890 的完整地址")
    if parsed.query or parsed.fragment or parsed.path not in {"", "/"}:
        raise ValueError("代理地址不能带路径、查询或片段")
    host = parsed.hostname or ""
    if not host:
        raise ValueError("代理地址缺少主机名")
    return raw


def normalize_no_proxy(value: Any) -> str:
    """Return the comma-joined bypass list (``localhost,.corp.com,*.x.com``)."""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        tokens = [_text(item) for item in value]
    else:
        tokens = [item.strip() for item in _text(value).split(",")]
    kept: list[str] = []
    for token in tokens:
        if not token:
            continue
        if not _TOKEN_RE.match(token):
            raise ValueError(f"不使用代理的地址只能是主机或域名规则：{token}")
        if token not in kept:
            kept.append(token)
    return ",".join(kept)


def normalize_ca_cert(value: Any) -> str:
    """Return the PEM path as typed, or ``""``.  A named file must exist."""
    raw = _text(value)
    if not raw:
        return ""
    path = Path(raw).expanduser()
    if not path.is_file():
        raise ValueError(f"自定义证书文件不存在：{raw}")
    return raw


def ca_cert_path(value: Any = None) -> str:
    """Return the absolute PEM path, or ``""`` when unset."""
    raw = _text(value) if value is not None else network_config()["ca_cert"]
    if not raw:
        return ""
    return str(Path(raw).expanduser())


def merge_network(current: Any, incoming: dict[str, Any]) -> dict[str, Any]:
    """Merge a ``core.network`` update, raising ``ValueError`` when invalid.

    Unknown keys are dropped rather than persisted (same discipline as
    ``core.runtimeControls``).
    """
    merged = {**(current if isinstance(current, dict) else {})}
    for key, raw in incoming.items():
        if key == "proxy":
            merged[key] = normalize_proxy(raw)
        elif key == "no_proxy":
            merged[key] = normalize_no_proxy(raw)
        elif key == "ca_cert":
            merged[key] = normalize_ca_cert(raw)
    for key, value in _EMPTY_CONFIG.items():
        merged.setdefault(key, value)
    return merged


def network_config() -> dict[str, str]:
    """Return the stored settings (not a copy of OS or Easy Net settings)."""
    stored = get_setting(NETWORK_NAMESPACE)
    values = dict(stored) if isinstance(stored, dict) else {}
    return {key: _text(values.get(key)) for key in _EMPTY_CONFIG}


def proxy_url() -> str:
    return network_config()["proxy"]


def no_proxy() -> str:
    return network_config()["no_proxy"]


def _split_host_port(token: str) -> str:
    host = token.strip().lower()
    if host.startswith("["):  # [::1]:8080
        end = host.find("]")
        return host[: end + 1] if end >= 0 else host
    if host.count(":") > 1:
        # Unbracketed IPv6 literal (``::1``) — no port to strip.
        return host
    head, _, tail = host.rpartition(":")
    if head and tail.isdigit():
        return head
    return host


def _is_loopback_host(host: str) -> bool:
    """Loopback targets are always direct.

    A configured proxy must never swallow the machine's own endpoints: hook
    URLs, a local image API, and a locally hosted model gateway (e.g. a
    record/replay proxy) all live on 127.0.0.1.
    """
    candidate = _split_host_port(host).strip("[]").rstrip(".")
    if not candidate:
        return False
    if candidate == "localhost" or candidate.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(candidate).is_loopback
    except ValueError:
        return False


def host_bypasses_proxy(host: str, bypass: str | None = None) -> bool:
    """True when ``host`` must connect directly instead of via the proxy."""
    if _is_loopback_host(host):
        return True
    rules = no_proxy() if bypass is None else bypass
    if not rules:
        return False
    target = _split_host_port(host).strip("[]").rstrip(".")
    if not target:
        return False
    for raw_rule in str(rules).split(","):
        rule = raw_rule.strip().lower()
        if not rule:
            continue
        if rule == "*":
            return True
        if rule.startswith("*."):
            rule = rule[1:]
        elif rule.startswith("*"):
            rule = rule[1:]
        candidate = _split_host_port(rule).strip("[]").rstrip(".")
        if not candidate:
            continue
        if candidate.startswith("."):
            bare = candidate[1:]
            if target == bare or target.endswith(candidate):
                return True
            continue
        if target == candidate:
            return True
    return False


def url_bypasses_proxy(url: str) -> bool:
    return host_bypasses_proxy(urlsplit(str(url)).hostname or "")


def _windows_static_proxy() -> tuple[str, str]:
    """Read just WinINet's enabled static server/bypass, not PAC or WinHTTP."""
    if os.name != "nt":
        return "", ""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as key:
            if winreg.QueryValueEx(key, "ProxyEnable")[0] != 1:
                return "", ""
            server = winreg.QueryValueEx(key, "ProxyServer")[0]
            try:
                bypass = winreg.QueryValueEx(key, "ProxyOverride")[0]
            except OSError:
                bypass = ""
    except OSError:
        return "", ""
    return (server if isinstance(server, str) else "", bypass if isinstance(bypass, str) else "")


def _windows_proxy_servers(server: str) -> dict[str, str]:
    """Parse either host:port or WinINet's http=...;https=... scheme map."""
    endpoints = {}
    for entry in server.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        scheme, marker, endpoint = entry.partition("=")
        scheme = scheme.strip().lower()
        if marker and scheme in {"ftp", "socks"}:
            continue
        if marker and scheme not in {"http", "https"}:
            marker = ""
        mappings = (scheme,) if marker else ("http", "https")
        endpoint = (endpoint if marker else entry).strip()
        if "://" not in endpoint:
            endpoint = "http://" + endpoint  # HTTPS destination can use an HTTP CONNECT proxy.
        try:
            proxy = normalize_proxy(endpoint)
        except ValueError:
            continue
        for protocol in mappings:
            if protocol in {"http", "https"} and proxy:
                endpoints[protocol] = proxy
    return endpoints


def system_proxy() -> tuple[dict[str, str], str]:
    server, bypass = _windows_static_proxy()
    return _windows_proxy_servers(server), bypass


def windows_host_bypasses_proxy(host: str, bypass: str) -> bool:
    target = _split_host_port(host).strip("[]").rstrip(".")
    for item in re.split(r"[;,]", bypass):
        rule = item.strip().lower().rstrip(".")
        if not rule:
            continue
        if rule == "<local>":
            if "." not in target and ":" not in target:
                return True
            continue
        if rule.startswith("."):
            if target == rule[1:] or target.endswith(rule):
                return True
        elif fnmatchcase(target, _split_host_port(rule).strip("[]").replace("[", "[[]")):
            return True
    return False


def _httpx_base(config: dict[str, str]) -> dict[str, Any]:
    cert = ca_cert_path(config["ca_cert"])
    return {"trust_env": False, **({"verify": cert} if cert else {})}


def httpx_route_candidates(
    target_url: str = "", *, accelerate: bool = False, system_alternative: bool = False,
) -> list[dict[str, Any]]:
    """Select an egress and any caller-authorized, configuration-preserving retries."""
    config = network_config()
    direct = _httpx_base(config)
    target = urlsplit(str(target_url))
    host = target.hostname or ""
    if host_bypasses_proxy(host, config["no_proxy"]):
        return [direct]

    configured = config["proxy"]
    easy_proxy, accelerator = easynet_routes()
    if configured:
        return [{**direct, "proxy": configured}]
    if easy_proxy and not system_alternative:
        return [{**direct, "proxy": easy_proxy}]

    proxies, bypass = system_proxy()
    system = proxies.get(target.scheme or "https")
    if easy_proxy:
        routes = [{**direct, "proxy": easy_proxy}]
        # For an explicit caller choosing retry routes, Auto may use an
        # independently configured Windows proxy. Never replace a manual
        # override or fall back to an unproxied connection here.
        if system and system != easy_proxy and not windows_host_bypasses_proxy(host, bypass):
            routes.append({**direct, "proxy": system})
        return routes
    if system:
        if windows_host_bypasses_proxy(host, bypass):
            return [direct]
        return [{**direct, "proxy": system}]

    if accelerate and accelerator and host and target.scheme in {"http", "https"}:
        return [{**direct, "proxy": accelerator}, direct]
    return [direct]


def httpx_client_kwargs(target_url: str = "") -> dict[str, Any]:
    """Apply the current route (not environment variables) to an HTTP client."""
    return httpx_route_candidates(target_url)[0]


def transfer_policy_snapshot() -> dict:
    """For the owned controller's stdin only; never expose or persist this snapshot."""
    config = network_config()
    proxies, bypass = system_proxy() if not config["proxy"] else ({}, "")
    return {"proxy": config["proxy"], "no_proxy": config["no_proxy"],
            "system_http": proxies.get("http", ""), "system_https": proxies.get("https", ""),
            "system_bypass": bypass}


def to_wsl_path(value: str) -> str:
    """Translate a Windows path into the WSL mount form (``C:\\x`` → ``/mnt/c/x``).

    A Windows path handed to a Linux-side tool is worse than no path at all:
    it silently points the trust store at a file that does not exist.
    """
    raw = _text(value)
    if not raw:
        return ""
    path = Path(raw)
    drive = path.drive
    if len(drive) == 2 and drive[1] == ":":
        rest = str(path)[2:].lstrip("\\/").replace("\\", "/")
        return f"/mnt/{drive[0].lower()}/{rest}"
    return raw.replace("\\", "/")


def subprocess_env(base: Mapping[str, str] | None = None, *, wsl: bool = False) -> dict[str, str]:
    """Environment for a spawned tool (MCP server, hook, observer, shell).

    Inherited proxy variables are always cleared first, so the effective route
    comes from Sunday’s configured outbound policy.  ``wsl=True`` translates the CA bundle
    path for the Linux side.
    """
    env = dict(os.environ if base is None else base)
    for name in _PROXY_ENV_NAMES:
        env.pop(name, None)

    config = network_config()
    proxy = config["proxy"] or easynet_routes()[0]
    if proxy:
        env["HTTP_PROXY"] = proxy
        env["HTTPS_PROXY"] = proxy
        env["ALL_PROXY"] = proxy
        env["http_proxy"] = proxy
        env["https_proxy"] = proxy
        env["all_proxy"] = proxy
    proxies, windows_bypass = system_proxy() if not proxy else ({}, "")
    for scheme, endpoint in proxies.items():
        env[f"{scheme.upper()}_PROXY"] = env[f"{scheme}_proxy"] = endpoint
    bypass = config["no_proxy"]
    if proxy or proxies:
        # Supported broadly by subprocess libraries even though their richer
        # NO_PROXY grammars vary. Ignore WinINet's special <local> token here.
        windows_rules = (rule.strip() for rule in re.split(r"[;,]", windows_bypass))
        rules = [*bypass.split(","), "localhost", "127.0.0.1", "::1",
                 *(item for item in windows_rules if item and item != "<local>")]
        bypass = ",".join(dict.fromkeys(item for item in rules if item))
    if bypass:
        env["NO_PROXY"] = bypass
        env["no_proxy"] = bypass
    cert = ca_cert_path(config["ca_cert"])
    if cert:
        resolved = to_wsl_path(cert) if wsl else cert
        for name in _CA_ENV_NAMES:
            env[name] = resolved
    return env


def has_routing() -> bool:
    """True when the settings differ from a plain direct connection."""
    config = network_config()
    return bool(config["proxy"] or config["ca_cert"] or easynet_routes()[0] or system_proxy()[0])


def wsl_forward_names(env: Mapping[str, str]) -> list[str]:
    """Routing variable names present in ``env`` that must cross into WSL.

    ``wsl.exe`` only relays names listed in ``WSLENV``.
    """
    return [name for name in (*_PROXY_ENV_NAMES, *_CA_ENV_NAMES) if name in env]


__all__ = [
    "NETWORK_NAMESPACE",
    "PROXY_SCHEMES",
    "ca_cert_path",
    "has_routing",
    "host_bypasses_proxy",
    "httpx_client_kwargs",
    "merge_network",
    "network_config",
    "no_proxy",
    "normalize_ca_cert",
    "normalize_no_proxy",
    "normalize_proxy",
    "proxy_url",
    "subprocess_env",
    "to_wsl_path",
    "url_bypasses_proxy",
    "wsl_forward_names",
]
