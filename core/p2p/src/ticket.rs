//! Pairing tickets.
//!
//! user:“设备配对：支持二维码、配对码等简单方式”+(票据本身就是二维码要编码的文本，
//! 也可以直接复制粘贴；二维码只是它的另一种呈现，不需要第二套数据)。
//!
//! What a ticket carries: the peer's endpoint id plus whatever addressing is known at the
//! time (a relay URL and/or local addresses). iroh also publishes endpoint addresses in
//! DNS, so a ticket that only carries the id still dials — the extra addressing just makes
//! the first attempt faster.
//!
//! Pairing invitations and transparent resume addresses are different.
//! Keep the new pairing QR short. Resume addresses use the original JSON
//! carrier so a reinstalled desktop doesn't break an older paired phone.

use anyhow::{bail, Context, Result};
use iroh::EndpointAddr;

use crate::codec;

const PREFIX: &str = "sunday1:";

/// A resume address, not a pairing QR. Sunday 1 decoders expect JSON.
pub fn encode_ticket(addr: &EndpointAddr) -> Result<String> {
    let payload = serde_json::to_vec(addr).context("无法编码设备重连地址")?;
    Ok(format!("{PREFIX}{}", codec::b64(&payload)))
}

/// 任意票据 → 对端地址。
///
/// user:“扫码即可完成配对”+(扫到的是 `sunday3:` 配对票，它既带地址也带授权；已配对设备
/// 重连时手里是 `sunday1:` 地址票。两条路只在这里分叉一次，上层不用关心)。
pub fn decode_any_ticket(text: &str) -> Result<EndpointAddr> {
    let trimmed = text.trim();
    if crate::pair::is_pairing_ticket(trimmed) {
        return Ok(crate::pair::decode_any(trimmed, crate::pair::now())?.addr);
    }
    decode_ticket(trimmed)
}

pub fn decode_ticket(text: &str) -> Result<EndpointAddr> {
    let trimmed = text.trim();
    let body = trimmed.strip_prefix(PREFIX).unwrap_or(trimmed);
    if body.is_empty() {
        bail!("配对票据是空的");
    }
    let bytes = codec::unb64(body).context("配对票据不是合法的 base64")?;
    if bytes.first() == Some(&codec::KIND_ADDR) {
        return codec::read_addr(&mut codec::Reader::new(&bytes[1..]));
    }
    // 旧版地址票：整段 JSON（`{"id":…,"addrs":[…]}`）。已经配对过的设备手里还是它。
    serde_json::from_slice(&bytes).context("配对票据内容无法解析")
}

#[cfg(test)]
mod tests {
    use super::*;
    use iroh::{SecretKey, TransportAddr};

    #[test]
    fn ticket_round_trip_needs_a_real_endpoint_address() {
        // 这段只验证前缀与解码失败路径；真正的往返在 link 的集成测试里用真实地址跑。
        assert!(decode_ticket("sunday1:").is_err());
        assert!(decode_ticket("not-a-ticket").is_err());
    }

    #[test]
    fn both_the_legacy_decoder_and_current_decoder_can_read_a_new_resume_address() {
        let secret = SecretKey::generate();
        let addr = EndpointAddr {
            id: iroh::EndpointId::from(secret.public()),
            addrs: [
                TransportAddr::Relay("https://euc1-1.relay.n0.iroh.link./".parse().unwrap()),
                TransportAddr::Ip("192.168.31.215:61129".parse().unwrap()),
                TransportAddr::Ip("[2408:8207:78b4:49a1::e65]:61131".parse().unwrap()),
            ]
            .into_iter()
            .collect(),
        };
        let ticket = encode_ticket(&addr).unwrap();
        let json = codec::unb64(ticket.strip_prefix(PREFIX).unwrap()).unwrap();
        let old_decoder: EndpointAddr = serde_json::from_slice(&json).unwrap();
        assert_eq!(old_decoder, addr);
        let decoded = decode_ticket(&ticket).unwrap();
        assert_eq!(decoded.id, addr.id);
        assert!(decoded
            .addrs
            .contains(&TransportAddr::Ip("192.168.31.215:61129".parse().unwrap())));
    }

    #[test]
    fn previously_saved_compact_resume_ticket_is_still_accepted() {
        let addr = EndpointAddr::new(SecretKey::generate().public());
        let mut compact = vec![codec::KIND_ADDR];
        codec::write_addr(&mut compact, &addr).unwrap();
        assert_eq!(decode_ticket(&format!("{PREFIX}{}", codec::b64(&compact))).unwrap(), addr);
    }

    /// 旧版 JSON 地址票还能读：已经配对过的设备手里存的就是它。
    #[test]
    fn a_legacy_json_ticket_still_decodes() {
        let secret = SecretKey::generate();
        let addr = EndpointAddr {
            id: iroh::EndpointId::from(secret.public()),
            addrs: [TransportAddr::Ip("192.168.31.215:61129".parse().unwrap())]
                .into_iter()
                .collect(),
        };
        let legacy = format!(
            "{PREFIX}{}",
            codec::b64(&serde_json::to_vec(&addr).unwrap())
        );
        let decoded = decode_ticket(&legacy).unwrap();
        assert_eq!(decoded, addr);
    }
}
