//! 票据的紧凑二进制编码。
//!
//! user:“这远程连接的配对二维码信息量是不是过大了？简化一下，现在二维码和配对链太复杂、
//! 太长，相机不太好用的话，容易扫不上”+(旧票是把 iroh 的 `EndpointAddr` 整段 JSON 塞进
//! base64，再套一层 base64 的签名信封：一台普通电脑上就是 1163 个字符，二维码密到 137×137
//! 个格子，手机镜头根本对不上焦。这里只写手机真正用得上的东西——节点身份、几个局域网地址
//! 提示、中继入口、过期时间、一次性随机数——整张票压到一百个字符以内)。
//!
//! 编码是定长字段 + 显式长度，没有 JSON 的键名、引号和双重 base64 的开销；解码全程做边界
//! 检查，任何一段短了都报「内容不完整」，不会读越界。

use std::collections::BTreeSet;
use std::net::{IpAddr, SocketAddr};

use anyhow::{bail, Context, Result};
use base64::Engine as _;
use iroh::{EndpointAddr, EndpointId, RelayUrl, TransportAddr};

/// 票据种类：只带地址（已配对设备重连）。
pub const KIND_ADDR: u8 = 1;
/// 票据种类：配对票（地址 + 有效期 + 一次性随机数）。
pub const KIND_PAIR: u8 = 3;

/// 一张票最多带几个地址提示。
///
/// user:“二维码要能扫得上”+(地址提示是「快一点」用的，不是「能不能连」用的：同一局域网
/// 时它省掉一轮中继和发现，跨网络时由中继和 DNS 发现补齐。留三个足够覆盖「Wi-Fi + 有线 +
/// 一个虚拟网卡」，再多只是把二维码撑大)。
pub const MAX_HINTS: usize = 3;

/// 中继地址的四种写法：不写、n0 公共中继（只写机房标签）、n0 测试中继、原样写。
const RELAY_NONE: u8 = 0;
const RELAY_N0: u8 = 1;
const RELAY_N0_STAGING: u8 = 2;
const RELAY_RAW: u8 = 3;

const N0_SUFFIX: &str = ".relay.n0.iroh.link.";
const N0_STAGING_SUFFIX: &str = ".staging-relay.n0.iroh.link.";

/// 地址条目的类型标记，直接用 IP 版本的号，读起来不会认错。
const TAG_IPV4: u8 = 4;
const TAG_IPV6: u8 = 6;

/// 一个够用的上界：中继地址超过它多半是配置写错了，与其悄悄截断不如让用户看见。
const MAX_TEXT: usize = 200;

pub fn b64(bytes: &[u8]) -> String {
    base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(bytes)
}

pub fn unb64(text: &str) -> Result<Vec<u8>> {
    base64::engine::general_purpose::URL_SAFE_NO_PAD
        .decode(text)
        .context("not base64url")
}

/// 顺序读取一段字节，越界就报错而不是 panic。
pub struct Reader<'a> {
    bytes: &'a [u8],
    at: usize,
}

impl<'a> Reader<'a> {
    pub fn new(bytes: &'a [u8]) -> Self {
        Self { bytes, at: 0 }
    }

    fn take(&mut self, count: usize) -> Result<&'a [u8]> {
        let end = self
            .at
            .checked_add(count)
            .context("票据内容不完整")?;
        if end > self.bytes.len() {
            bail!("票据内容不完整");
        }
        let slice = &self.bytes[self.at..end];
        self.at = end;
        Ok(slice)
    }

    pub fn u8(&mut self) -> Result<u8> {
        Ok(self.take(1)?[0])
    }

    /// 正好 `count` 个字节。
    pub fn bytes(&mut self, count: usize) -> Result<&'a [u8]> {
        self.take(count)
    }

    pub fn u32(&mut self) -> Result<u32> {
        let raw = self.take(4)?;
        Ok(u32::from_be_bytes([raw[0], raw[1], raw[2], raw[3]]))
    }

    /// 一段带 1 字节长度的 UTF-8 文本。
    pub fn text(&mut self) -> Result<&'a str> {
        let length = self.u8()? as usize;
        std::str::from_utf8(self.take(length)?).context("票据里的文本不是 UTF-8")
    }
}

/// 写地址：节点身份 + 中继入口 + 最多三个局域网地址提示。
pub fn write_addr(out: &mut Vec<u8>, addr: &EndpointAddr) -> Result<()> {
    out.extend_from_slice(addr.id.as_bytes());
    write_relay(out, relay_of(addr))?;
    let hints = dial_hints(addr);
    out.push(hints.len() as u8);
    for socket in hints {
        write_socket(out, socket);
    }
    Ok(())
}

/// 读地址：与 [`write_addr`] 对称。
pub fn read_addr(input: &mut Reader<'_>) -> Result<EndpointAddr> {
    let raw: [u8; 32] = input.bytes(32)?.try_into().expect("exactly 32 bytes");
    let id = EndpointId::from_bytes(&raw)
        .map_err(|_| anyhow::anyhow!("票据里的节点身份不合法"))?;
    let mut addrs = BTreeSet::new();
    if let Some(url) = read_relay(input)? {
        addrs.insert(TransportAddr::Relay(url));
    }
    let count = input.u8()? as usize;
    if count > MAX_HINTS {
        bail!("票据里的地址数量不对");
    }
    for _ in 0..count {
        addrs.insert(TransportAddr::Ip(read_socket(input)?));
    }
    Ok(EndpointAddr { id, addrs })
}

fn relay_of(addr: &EndpointAddr) -> Option<&RelayUrl> {
    addr.addrs.iter().find_map(|item| match item {
        TransportAddr::Relay(url) => Some(url),
        _ => None,
    })
}

fn write_relay(out: &mut Vec<u8>, url: Option<&RelayUrl>) -> Result<()> {
    let Some(url) = url else {
        out.push(RELAY_NONE);
        return Ok(());
    };
    let host = url.host_str().unwrap_or_default();
    for (tag, suffix) in [(RELAY_N0, N0_SUFFIX), (RELAY_N0_STAGING, N0_STAGING_SUFFIX)] {
        // 公共中继占 37 个字符，是整张票里最大的一块。它只有一个机房标签在变，写标签就够。
        if let Some(label) = host.strip_suffix(suffix) {
            if url.scheme() == "https"
                && url.path() == "/"
                && !label.is_empty()
                && label.len() <= 40
                && !label.contains('.')
            {
                out.push(tag);
                out.push(label.len() as u8);
                out.extend_from_slice(label.as_bytes());
                return Ok(());
            }
        }
    }
    let text = url.to_string();
    if text.len() > MAX_TEXT {
        bail!("中继地址太长（{} 个字符），无法写进配对二维码", text.len());
    }
    out.push(RELAY_RAW);
    out.push(text.len() as u8);
    out.extend_from_slice(text.as_bytes());
    Ok(())
}

fn read_relay(input: &mut Reader<'_>) -> Result<Option<RelayUrl>> {
    let tag = input.u8()?;
    let text = match tag {
        RELAY_NONE => return Ok(None),
        RELAY_N0 | RELAY_N0_STAGING => {
            let suffix = if tag == RELAY_N0 { N0_SUFFIX } else { N0_STAGING_SUFFIX };
            format!("https://{}{suffix}/", input.text()?)
        }
        RELAY_RAW => input.text()?.to_owned(),
        other => bail!("票据里的中继写法（{other}）不认识"),
    };
    Ok(Some(
        text.parse::<RelayUrl>()
            .context("票据里的中继地址无法解析")?,
    ))
}

fn write_socket(out: &mut Vec<u8>, socket: SocketAddr) {
    match socket.ip() {
        IpAddr::V4(ip) => {
            out.push(TAG_IPV4);
            out.extend_from_slice(&ip.octets());
        }
        IpAddr::V6(ip) => {
            out.push(TAG_IPV6);
            out.extend_from_slice(&ip.octets());
        }
    }
    out.extend_from_slice(&socket.port().to_be_bytes());
}

fn read_socket(input: &mut Reader<'_>) -> Result<SocketAddr> {
    let tag = input.u8()?;
    let ip = match tag {
        TAG_IPV4 => {
            let raw = input.bytes(4)?;
            IpAddr::from([raw[0], raw[1], raw[2], raw[3]])
        }
        TAG_IPV6 => {
            let raw: [u8; 16] = input.bytes(16)?.try_into().expect("exactly 16 bytes");
            IpAddr::from(raw)
        }
        other => bail!("票据里的地址类型（{other}）不认识"),
    };
    let port = {
        let raw = input.bytes(2)?;
        u16::from_be_bytes([raw[0], raw[1]])
    };
    Ok(SocketAddr::new(ip, port))
}

/// 只挑「对面可能直接连得上」的地址。
///
/// user:“简化配对二维码”+(公网地址写进去也没用：那多半是运营商的出口地址，手机隔着 NAT
/// 直连不上，而且一行就有十几二十字节。留下的都是同一局域网、同一条链路能直达的地址；
/// 跨网络交给中继，地址由中继和 DNS 发现补齐)。
fn dial_hints(addr: &EndpointAddr) -> Vec<SocketAddr> {
    let mut local = Vec::new();
    let mut public = None;
    for item in &addr.addrs {
        let TransportAddr::Ip(socket) = item else { continue };
        match socket.ip() {
            IpAddr::V4(ip) if ip.is_private() || ip.is_link_local() => local.push((0u8, *socket)),
            IpAddr::V4(ip) if ip.is_loopback() || ip.is_unspecified() => {}
            IpAddr::V4(_) => {
                // 一个本地地址都不留时，至少留一个：只有公网地址的机器也得有个提示。
                public.get_or_insert(*socket);
            }
            IpAddr::V6(ip) if ip.is_loopback() || ip.is_unspecified() => {}
            // 全局 IPv6 在两边都有原生 IPv6 时确实更快，但它一行十九个字节，而中继回退
            // 已经能覆盖这种情况，所以只保留真正的本地 IPv6。
            IpAddr::V6(ip) if is_local_v6(&ip) => local.push((1u8, *socket)),
            IpAddr::V6(_) => {}
        }
    }
    // 192.168 段最常见：同一个 Wi-Fi 下的手机第一下就能连上，排前面。
    local.sort_by_key(|(kind, socket)| {
        let common = match socket.ip() {
            IpAddr::V4(ip) => ip.octets()[..2] != [192, 168] && ip.octets()[..2] != [10, 0],
            IpAddr::V6(_) => true,
        };
        (*kind, common, *socket)
    });
    let mut hints: Vec<SocketAddr> = local.into_iter().map(|(_, socket)| socket).collect();
    hints.truncate(MAX_HINTS);
    if hints.is_empty() {
        hints.extend(public);
    }
    hints
}

fn is_local_v6(ip: &std::net::Ipv6Addr) -> bool {
    let first = ip.octets()[0];
    // fc00::/7 唯一本地地址，fe80::/10 链路本地。
    (first & 0xfe) == 0xfc || (ip.segments()[0] & 0xffc0) == 0xfe80
}

#[cfg(test)]
mod tests {
    use super::*;
    use iroh::SecretKey;

    fn id(secret: &SecretKey) -> EndpointId {
        EndpointId::from(secret.public())
    }

    fn addr_with(secret: &SecretKey, items: &[TransportAddr]) -> EndpointAddr {
        EndpointAddr {
            id: id(secret),
            addrs: items.iter().cloned().collect(),
        }
    }

    /// 一张真实电脑的地址（公共中继 + 一堆网卡地址）编完要落在二维码扫得动的范围内。
    #[test]
    fn a_realistic_address_encodes_to_a_scannable_size() {
        let secret = SecretKey::generate();
        let addrs = [
            TransportAddr::Relay("https://euc1-1.relay.n0.iroh.link./".parse().unwrap()),
            TransportAddr::Ip("26.225.255.49:61129".parse().unwrap()),
            TransportAddr::Ip("114.252.9.80:61129".parse().unwrap()),
            TransportAddr::Ip("172.26.160.1:61129".parse().unwrap()),
            TransportAddr::Ip("192.168.31.215:61129".parse().unwrap()),
            TransportAddr::Ip("[2408:8207:78b4:49a1::e65]:61131".parse().unwrap()),
        ];
        let addr = addr_with(&secret, &addrs);
        let mut out = Vec::new();
        write_addr(&mut out, &addr).unwrap();
        // 旧格式这一段是 542 字节；现在必须小一个数量级。
        assert!(out.len() <= 64, "encoded {} bytes", out.len());
    }

    /// 编解码往返：节点身份、中继、局域网地址一个都不能丢。
    #[test]
    fn a_compact_address_round_trips() {
        let secret = SecretKey::generate();
        let relay: RelayUrl = "https://euc1-1.relay.n0.iroh.link./".parse().unwrap();
        let addr = addr_with(
            &secret,
            &[
                TransportAddr::Relay(relay.clone()),
                TransportAddr::Ip("192.168.31.215:61129".parse().unwrap()),
                TransportAddr::Ip("172.26.160.1:61129".parse().unwrap()),
                TransportAddr::Ip("26.225.255.49:61129".parse().unwrap()),
            ],
        );
        let mut out = Vec::new();
        write_addr(&mut out, &addr).unwrap();
        let decoded = read_addr(&mut Reader::new(&out)).unwrap();
        assert_eq!(decoded.id, addr.id);
        assert!(decoded.addrs.contains(&TransportAddr::Relay(relay)));
        assert!(decoded
            .addrs
            .contains(&TransportAddr::Ip("192.168.31.215:61129".parse().unwrap())));
        // 公网地址在没有本地地址时才补一个；这里有本地地址，所以它不该出现。
        assert!(!decoded
            .addrs
            .contains(&TransportAddr::Ip("26.225.255.49:61129".parse().unwrap())));
    }

    /// 自建中继要原样带上，不能因为不是 n0 的就丢掉。
    #[test]
    fn a_custom_relay_is_carried_verbatim() {
        let secret = SecretKey::generate();
        let relay: RelayUrl = "https://relay.example.com./".parse().unwrap();
        let addr = addr_with(&secret, &[TransportAddr::Relay(relay.clone())]);
        let mut out = Vec::new();
        write_addr(&mut out, &addr).unwrap();
        let decoded = read_addr(&mut Reader::new(&out)).unwrap();
        assert!(decoded.addrs.contains(&TransportAddr::Relay(relay)));
    }

    /// 只有公网地址的机器也要能给出一个提示。
    #[test]
    fn a_public_only_machine_still_gets_one_hint() {
        let secret = SecretKey::generate();
        let addr = addr_with(
            &secret,
            &[TransportAddr::Ip("203.0.113.9:5000".parse().unwrap())],
        );
        let mut out = Vec::new();
        write_addr(&mut out, &addr).unwrap();
        let decoded = read_addr(&mut Reader::new(&out)).unwrap();
        assert!(decoded
            .addrs
            .contains(&TransportAddr::Ip("203.0.113.9:5000".parse().unwrap())));
    }

    /// 地址提示有上限，多网卡不会把票据撑爆。
    #[test]
    fn hints_are_capped() {
        let secret = SecretKey::generate();
        let addrs: Vec<TransportAddr> = (1..=6)
            .map(|index| TransportAddr::Ip(format!("192.168.{index}.2:5000").parse().unwrap()))
            .collect();
        let addr = addr_with(&secret, &addrs);
        assert_eq!(dial_hints(&addr).len(), MAX_HINTS);
    }

    /// 半截数据要报「内容不完整」，不能 panic。
    #[test]
    fn a_truncated_address_is_an_error_not_a_panic() {
        let secret = SecretKey::generate();
        let addr = addr_with(
            &secret,
            &[TransportAddr::Ip("192.168.31.215:61129".parse().unwrap())],
        );
        let mut out = Vec::new();
        write_addr(&mut out, &addr).unwrap();
        for cut in 0..out.len() {
            assert!(read_addr(&mut Reader::new(&out[..cut])).is_err(), "cut at {cut}");
        }
    }
}
