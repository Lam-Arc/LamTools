//! 配对授权：短时、一次性、绑定节点身份的票据。
//!
//! user:“二维码是短时、一次性的配对授权：有效期明确（建议 ≤5 分钟）、用过即失效、
//! 过期后必须重新生成；重复使用要被拒绝并给出可读原因”+(以前 `sunday1:` 票据只是
//! 「节点 id + 地址」的另一种写法：谁看到这张码，谁就能在任何时候连进来，用完也不作废。
//! 现在票据里带过期时间与一次性随机数，服务端把随机数记成已用，同一张码不能再用第二次)。
//!
//! user:“票据不可伪造（绑定节点身份/公钥）、不可重放到其它设备”+(新票靠「这台电脑确实
//! 签发过这个随机数」算数：签发时记进本机的已签发名单，名单里没有的一律当伪造处理；
//! 随机数只能用一次，所以第二台设备拿同一张码来连会被拒绝)。
//!
//! user:“这远程连接的配对二维码信息量是不是过大了？简化一下，现在二维码和配对链太复杂、
//! 太长，相机不太好用的话，容易扫不上”+(旧票把整段 JSON 套两层 base64 再带一个 64 字节
//! 签名：一台普通电脑上就是 1163 个字符，二维码密到 137×137 个格子，手机镜头对不上焦。
//! 现在只写手机真正用得上的字段，编码是紧凑二进制，整张票通常不到一百个字符)。
//!
//! 票据文本形如 `sunday3:<base64url(版本|地址|过期时间|一次性随机数)>`。旧的 `sunday2:`
//! （自带签名的分组信封）仍然能读，方便还没更新的手机；`sunday1:` 只表示地址，不代表授权。

use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::Write as _;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::{bail, Context, Result};
use iroh::{EndpointAddr, PublicKey, SecretKey, Signature};
use serde::{Deserialize, Serialize};
use tokio::sync::watch;

use crate::{codec, trust::TrustStore};

/// 配对票据前缀：紧凑二进制 + 有效期 + 一次性随机数。
pub const PREFIX: &str = "sunday3:";
pub const INVITE_SHARE_METHOD: &str = "pairing/invite-preview-v1";

/// No successful variant is printable in logs by default.
pub enum InvitePreview {
    Ready(PairingTicket),
    PermissionRequired,
    NotReady,
}

/// 旧版配对票据前缀：自带出票方签名。只保留读的能力，不再签发。
const LEGACY_PREFIX: &str = "sunday2:";

/// 一张配对票最多活多久。
///
/// user:“有效期明确（建议 ≤5 分钟）”+(再长就等于把「长期通行证」换个说法；出票方传入的
/// 有效期也会被夹到这个上限)。
pub const MAX_TTL_SECS: u64 = 300;
/// Sentinel for an invitation whose lifetime ends by use or explicit replacement.
pub const PERSISTENT_INVITE_EXPIRY: u64 = u32::MAX as u64;

/// 一次性记录的保留时间：过期票据再多留一会儿，防止时钟回拨导致的「复活」。
const KEEP_USED_AFTER_EXPIRY_SECS: u64 = 3600;
pub const REQUEST_TTL_SECS: u64 = 120;

// This process-local edge is only a hint to reread the committed stores. It
// contains no identity or authority; other processes observe the same files.
static DECISION_CHANGES: LazyLock<watch::Sender<u64>> =
    LazyLock::new(|| watch::channel(0).0);

pub(crate) fn decision_notifications() -> watch::Receiver<u64> {
    DECISION_CHANGES.subscribe()
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum PendingResolution {
    Pending,
    Approved,
    Refused,
}

/// Serialize canonical state changes across the running transport and its CLI.
pub fn state_lock(dir: &Path) -> Result<File> {
    std::fs::create_dir_all(dir)?;
    let guard = OpenOptions::new().read(true).write(true).create(true)
        .truncate(false).open(dir.join("p2p-pairing.lock"))?;
    guard.lock()?;
    Ok(guard)
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct Body {
    /// 出票方的节点 id（必须与 `addr` 的 id 一致）。
    id: String,
    /// 拨号地址。
    addr: EndpointAddr,
    /// 过期时间（Unix 秒）。
    exp: u64,
    /// 一次性随机数。
    nonce: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct Envelope {
    /// body 的 base64url；签名覆盖的就是这段字节，校验时按原字节复用。
    b: String,
    /// 十六进制签名。
    s: String,
}

/// 一次性随机数的长度（字节）。64 位随机数在 5 分钟窗口里够用，写成十六进制是 16 个字符。
pub const NONCE_BYTES: usize = 8;

/// 这张票凭什么算数。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Origin {
    /// 本机签发的 `sunday3:`：要能在这台电脑的「已签发」名单里找到。
    Issued,
    /// 旧版 `sunday2:`：自带出票方签名，验签通过即算数。
    LegacySignature,
}

/// 一张带有效期、一次性、绑定本机身份的配对票。
#[derive(Debug, Clone)]
pub struct PairingTicket {
    pub addr: EndpointAddr,
    pub expires_at: u64,
    pub nonce: String,
    /// 二维码里编码的那段文本。
    pub text: String,
    /// 授权依据：新票靠本机签发名单，旧票靠它自己带的签名。
    pub origin: Origin,
}

pub fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|elapsed| elapsed.as_secs())
        .unwrap_or(0)
}

pub fn is_pairing_ticket(text: &str) -> bool {
    let trimmed = text.trim();
    trimmed.starts_with(PREFIX) || trimmed.starts_with(LEGACY_PREFIX)
}

/// 16 个十六进制字符的一次性随机数。
///
/// 用节点密钥生成器取随机字节：不额外引 rand，随机性仍然是操作系统提供的。
pub fn new_nonce() -> String {
    hex_encode(&new_nonce_bytes())
}

fn new_nonce_bytes() -> [u8; NONCE_BYTES] {
    let raw = SecretKey::generate().to_bytes();
    let mut nonce = [0u8; NONCE_BYTES];
    nonce.copy_from_slice(&raw[..NONCE_BYTES]);
    nonce
}

/// 出一张新票。
///
/// user:“二维码信息量过大”“配对链太长”+(不再自带签名：签发的动作本身就是授权依据，校验
/// 时只认「这台电脑发过这个随机数」。省下的 64 个字节正好是二维码密度的一多半)。
pub fn issue(addr: &EndpointAddr, ttl: Duration, now: u64) -> Result<PairingTicket> {
    let ttl = ttl.as_secs().clamp(1, MAX_TTL_SECS);
    // 过期时间只写 4 个字节（Unix 秒，够用到 2106 年）。
    let expires_at = now.saturating_add(ttl).min(PERSISTENT_INVITE_EXPIRY - 1);
    pack_invite(addr, expires_at)
}

fn pack_invite(addr: &EndpointAddr, expires_at: u64) -> Result<PairingTicket> {
    let nonce = new_nonce_bytes();
    let mut payload = Vec::with_capacity(96);
    payload.push(codec::KIND_PAIR);
    codec::write_addr(&mut payload, addr)?;
    payload.extend_from_slice(&(expires_at as u32).to_be_bytes());
    payload.extend_from_slice(&nonce);
    Ok(PairingTicket {
        addr: addr.clone(),
        expires_at,
        nonce: hex_encode(&nonce),
        text: format!("{PREFIX}{}", b64(&payload)),
        origin: Origin::Issued,
    })
}

/// 解析一张新票（`sunday3:`）。
///
/// 这里只做编码层面的检查；「这张票算不算数」由调用方按已签发名单判定——签发和校验发生在
/// 同一个进程里，名单只放在内存，不需要落盘也不需要密码学证明。
pub fn decode(text: &str) -> Result<PairingTicket> {
    let trimmed = text.trim();
    let Some(body) = trimmed.strip_prefix(PREFIX) else {
        bail!("这不是配对二维码（缺少 {PREFIX} 前缀）");
    };
    let bytes = unb64(body).context("配对二维码的内容无法解析")?;
    let mut input = codec::Reader::new(&bytes);
    if input.u8()? != codec::KIND_PAIR {
        bail!("配对二维码的内容无法解析");
    }
    let addr = codec::read_addr(&mut input)?;
    let expires_at = input.u32()? as u64;
    let nonce = hex_encode(input.bytes(NONCE_BYTES)?);
    Ok(PairingTicket {
        addr,
        expires_at,
        nonce,
        text: trimmed.to_owned(),
        origin: Origin::Issued,
    })
}

/// 解析旧版 `sunday2:` 票：签名和正文都在票里，验签通过就算数。
///
/// 留着它是为了还没更新的手机——新电脑出的码是 `sunday3:`，旧电脑出的码新手机也要能扫。
pub fn decode_legacy(text: &str) -> Result<PairingTicket> {
    let trimmed = text.trim();
    let Some(body_text) = trimmed.strip_prefix(LEGACY_PREFIX) else {
        bail!("这不是配对二维码（缺少 {LEGACY_PREFIX} 前缀）");
    };
    let envelope: Envelope =
        serde_json::from_slice(&unb64(body_text).context("配对二维码的内容无法解析")?)
            .context("配对二维码的内容无法解析")?;
    let body_bytes = unb64(&envelope.b).context("配对二维码的正文无法解析")?;
    let body: Body = serde_json::from_slice(&body_bytes).context("配对二维码的正文无法解析")?;

    // 签名用票据里那个节点自己的公钥验证：换成别的私钥签的票在这里就过不去。
    let public = PublicKey::from_bytes(body.addr.id.as_bytes())
        .map_err(|_| anyhow::anyhow!("配对二维码里的节点身份不合法"))?;
    let signature_bytes = hex_decode(&envelope.s).context("配对二维码的签名格式不对")?;
    if signature_bytes.len() != Signature::LENGTH {
        bail!("配对二维码的签名格式不对");
    }
    let mut raw = [0u8; Signature::LENGTH];
    raw.copy_from_slice(&signature_bytes);
    public
        .verify(&body_bytes, &Signature::from_bytes(&raw))
        .map_err(|_| anyhow::anyhow!("配对二维码签名不正确，可能被伪造或篡改"))?;

    Ok(PairingTicket {
        addr: body.addr,
        expires_at: body.exp,
        nonce: body.nonce,
        text: trimmed.to_owned(),
        origin: Origin::LegacySignature,
    })
}

/// 任意版本的配对票 → 解析结果 + 有效期检查。
///
/// user:“重复使用要被拒绝并给出可读原因”+(所有失败路径都给中文原因，界面和 CLI 直接显示，
/// 用户看到的是「二维码用过了」而不是一句 closed by peer)。
pub fn decode_any(text: &str, now: u64) -> Result<PairingTicket> {
    let trimmed = text.trim();
    let ticket = if trimmed.starts_with(LEGACY_PREFIX) {
        decode_legacy(trimmed)?
    } else {
        decode(trimmed)?
    };
    if ticket.expires_at <= now {
        bail!("配对二维码已过期（有效期最多 {MAX_TTL_SECS} 秒），请在电脑上重新生成");
    }
    Ok(ticket)
}

/// 一次性消费记录，落盘在出票方的数据目录里。
///
/// 一次等待电脑确认的配对申请。
///
/// user:“电脑显示待确认设备，用户确认配对”+(扫码只算提出申请；确认之前不能写进
/// 可信名单，也不能让任何远程调用通过)。
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PendingDevice {
    pub id: String,
    #[serde(default)]
    pub request_id: String,
    #[serde(default)]
    ticket_expires_at: u64,
    #[serde(default)]
    pub name: String,
    pub requested_at: u64,
    pub expires_at: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct PairDecision {
    nonce: String,
    device: PendingDevice,
    accepted: bool,
    #[serde(default)]
    remote_control: bool,
    applied: bool,
    // Do not revive a stalled, previously approved handshake when the same
    // peer is later revoked and paired again. This is not a trust decision.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    superseded_for_waiter: bool,
}

/// 一次配对申请的结果。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PairingRequest {
    /// 已登记，等电脑确认。
    Waiting,
    /// 同一张票正在给另一台设备申请。
    TicketBusy,
    /// 这张票已经用过 / 作废。
    TicketUsed,
}

#[test]
fn relay_stability_address_rotation_keeps_only_an_existing_pairing_request_alive() {
    let mut grants = PairingGrants::default();
    assert_eq!(grants.request("claimed", "device", "Device", 300, 1), PairingRequest::Waiting);
    grants.retire_after_address_change("claimed", 300);
    grants.retire_after_address_change("unclaimed", 300);
    assert_eq!(grants.request("claimed", "device", "Device", 300, 2), PairingRequest::Waiting);
    assert_eq!(grants.request("claimed", "other", "Other", 300, 2), PairingRequest::TicketBusy);
    assert_eq!(grants.request("unclaimed", "other", "Other", 300, 2), PairingRequest::TicketUsed);
    grants.retire("claimed", 300);
    assert_eq!(grants.request("claimed", "device", "Device", 300, 3), PairingRequest::TicketUsed);
    assert_eq!(grants.request("older", "device", "Device", 300, 3), PairingRequest::Waiting);
    grants.retire_after_address_change("older", 300);
    assert_eq!(grants.request("newer", "device", "Device", 300, 4), PairingRequest::Waiting);
    assert_eq!(grants.request("older", "other", "Other", 300, 4), PairingRequest::TicketUsed);
}

/// user:“用过即失效”+(只放在内存里的话，传输进程重启一次，同一张码又能用；所以和可信
/// 名单一样写文件，进程重启后仍然记得哪些随机数已经用过)。
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
pub struct PairingGrants {
    /// nonce → 票据过期时间。
    #[serde(default)]
    used: BTreeMap<String, u64>,
    /// nonce → 等待确认的设备。
    #[serde(default)]
    pending: BTreeMap<String, PendingDevice>,
    #[serde(default)]
    decisions: BTreeMap<String, PairDecision>,
    #[serde(default)]
    current_invite: Option<String>,
    /// 本进程签发过的票：nonce → 过期时间。
    ///
    /// user:“配对链太长”+(新票不再自带签名，它凭什么算数就是「这台电脑确实发过这个随机数」。
    /// 这份名单只放在出票进程的内存里：签发和校验在同一个进程，写盘反而会被宿主写待确认
    /// 名单时的重读覆盖，也躲不过「进程重启等于换了一张码」这个已经存在的事实)。
    #[serde(skip)]
    issued: BTreeMap<String, u64>,
    #[serde(skip)]
    path: PathBuf,
    /// 文件身份：(修改时间纳秒, 长度)。宿主确认/拒绝时会改同一个文件，传输进程据此重读。
    #[serde(skip)]
    stamp: Option<(u64, u64)>,
}

impl PairingGrants {
    pub fn load(dir: &Path) -> Result<Self> {
        let path = dir.join("p2p-pairing.json");
        if !path.exists() {
            return Ok(Self {
                used: BTreeMap::new(),
                pending: BTreeMap::new(),
                decisions: BTreeMap::new(),
                current_invite: None,
                issued: BTreeMap::new(),
                path,
                stamp: None,
            });
        }
        let text = std::fs::read_to_string(&path).context("cannot read p2p-pairing.json")?;
        let mut grants: Self =
            serde_json::from_str(&text).context("p2p-pairing.json is not valid JSON")?;
        grants.path = path;
        grants.stamp = file_stamp(&grants.path);
        Ok(grants)
    }

    pub fn save(&mut self) -> Result<()> {
        if self.path.as_os_str().is_empty() {
            return Ok(());
        }
        let text = serde_json::to_string_pretty(self).context("cannot encode the pairing grants")?;
        let temporary = self.path.with_extension("tmp");
        let mut file = File::create(&temporary).context("cannot create pairing stage")?;
        file.write_all(text.as_bytes()).context("cannot write the pairing grants")?;
        file.sync_all().context("cannot sync the pairing grants")?;
        drop(file);
        std::fs::rename(&temporary, &self.path).context("cannot install the pairing grants")?;
        self.stamp = file_stamp(&self.path);
        Ok(())
    }

    /// 宿主确认/拒绝之后，传输进程在握手前按文件时间戳重读。
    pub fn reload_if_stale(&mut self) -> Result<bool> {
        if self.path.as_os_str().is_empty() {
            return Ok(false);
        }
        let current = file_stamp(&self.path);
        if current == self.stamp {
            return Ok(false);
        }
        let Some(dir) = self.path.parent() else {
            return Ok(false);
        };
        let reloaded = Self::load(dir)?;
        self.used = reloaded.used;
        self.pending = reloaded.pending;
        self.decisions = reloaded.decisions;
        self.current_invite = reloaded.current_invite;
        // 已签发名单不跟着重读走：它是本进程签发过什么的事实，盘上没有也不该被清空。
        self.stamp = file_stamp(&self.path);
        Ok(true)
    }

    /// 记下「这台电脑刚刚发出了这张票」。
    ///
    /// 出票和校验在同一个进程里，这份名单就是新票的授权依据：名单里没有的随机数一律当伪造。
    pub fn record_issued(&mut self, nonce: &str, expires_at: u64) {
        self.issued.insert(nonce.to_owned(), expires_at);
    }

    /// 这张票是不是本机签发的。
    pub fn was_issued(&self, nonce: &str) -> bool {
        self.issued.contains_key(nonce)
    }

    pub fn is_used(&self, nonce: &str) -> bool {
        self.used.contains_key(nonce)
    }

    /// 登记一次配对申请；确认之前票不算被消费。
    pub fn request(
        &mut self,
        nonce: &str,
        id: &str,
        name: &str,
        expires_at: u64,
        now: u64,
    ) -> PairingRequest {
        if self.used.contains_key(nonce) || self.decisions.values().any(|decision| {
            !decision.accepted && decision.nonce == nonce && decision.device.id == id
        }) {
            return PairingRequest::TicketUsed;
        }
        if let Some(existing) = self.pending.get(nonce) {
            if existing.expires_at > now && !existing.request_id.is_empty() {
                return if existing.id == id { PairingRequest::Waiting } else { PairingRequest::TicketBusy };
            }
        }
        // 同一台设备重新扫了一张新码：旧申请作废，避免确认到一张已经换掉的码。
        let used = &mut self.used;
        self.pending.retain(|previous, device| {
            if previous != nonce && device.id == id {
                used.insert(previous.clone(), device.ticket_expires_at.max(device.expires_at));
                false
            } else {
                true
            }
        });
        self.pending.insert(
            nonce.to_owned(),
            PendingDevice {
                id: id.to_owned(),
                request_id: new_nonce(),
                name: name.to_owned(),
                requested_at: now,
                expires_at: expires_at.min(now.saturating_add(REQUEST_TTL_SECS)),
                ticket_expires_at: expires_at,
            },
        );
        PairingRequest::Waiting
    }

    pub fn pending_devices(&self) -> Vec<PendingDevice> {
        self.pending.values().cloned().collect()
    }

    pub fn pending_for(&self, id: &str) -> Option<&PendingDevice> {
        self.pending.values().find(|device| device.id == id)
    }

    pub(crate) fn pending_request(&self, nonce: &str, peer: &str, now: u64) -> Option<PendingDevice> {
        self.pending.get(nonce).filter(|p| {
            !nonce.is_empty() && !peer.is_empty() && !self.is_used(nonce)
                && p.id == peer && !p.request_id.is_empty() && p.expires_at > now
        }).cloned()
    }

    /// Resolve only the request captured at admission, under the normal lock
    /// after refreshing grants and trust. Never queue, extend, consume, or grant.
    pub(crate) fn resolve_pending(
        &self, nonce: &str, peer: &str, request_id: &str, now: u64, store: &TrustStore,
    ) -> PendingResolution {
        use PendingResolution::{Approved, Pending, Refused};
        if nonce.is_empty() || peer.is_empty() || request_id.is_empty() {
            return Refused;
        }
        if let Some(d) = self.decisions.get(request_id) {
            let exact = d.accepted && d.applied && !d.superseded_for_waiter
                && d.nonce == nonce && d.device.id == peer && d.device.request_id == request_id
                && d.device.expires_at > now && self.is_used(nonce)
                && store.is_trusted(peer) && !store.is_revoked(peer);
            if !exact { return Refused; }
            // Older decision writers did not record supersession. In a mixed
            // deployment ambiguous equal-second receipts must fail closed.
            let displaced = self.pending_for(peer).is_some()
                || self.decisions.values().any(|other| other.device.id == peer
                    && other.device.request_id != request_id && !other.superseded_for_waiter
                    && other.device.requested_at >= d.device.requested_at);
            return if displaced { Refused } else { Approved };
        }
        if self.pending_request(nonce, peer, now).is_some_and(|p| p.request_id == request_id) {
            Pending
        } else {
            Refused
        }
    }

    /// The receipt retires a used invitation. Only then (or on an explicit
    /// replacement) does the host issue another code. Keep that code across
    /// transport restarts; the request timeout is a separate clock.
    pub fn current_invitation(
        &mut self, address: &EndpointAddr, now: u64, replace: bool,
    ) -> Result<PairingTicket> {
        let current = self.current_invite.as_deref()
            .and_then(|text| decode_any(text, now).ok());
        if let Some(ticket) = current.as_ref() {
            if !replace && ticket.addr.id == address.id && !self.is_used(&ticket.nonce)
                && ticket.expires_at == PERSISTENT_INVITE_EXPIRY
            {
                self.record_issued(&ticket.nonce, ticket.expires_at);
                return Ok(ticket.clone());
            }
        }
        let mut updated = self.clone();
        if let Some(previous) = current {
            updated.retire(&previous.nonce, previous.expires_at);
            updated.issued.remove(&previous.nonce);
        }
        let ticket = pack_invite(address, PERSISTENT_INVITE_EXPIRY)?;
        updated.record_issued(&ticket.nonce, ticket.expires_at);
        updated.current_invite = Some(ticket.text.clone());
        updated.save()?;
        *self = updated;
        Ok(ticket)
    }

    /// Read one already-issued local invitation for an authenticated peer.
    /// The caller holds this live worker's grants mutex. Confirm/revoke uses
    /// the same on-disk lock; a second reading or RPC cannot mint another code.
    pub fn preview_share_invitation(
        &mut self, issuer: &str, authenticated_peer: &str, now: u64,
    ) -> Result<InvitePreview> {
        let dir = self.directory().context("pairing state has no directory")?.to_path_buf();
        let _state = state_lock(&dir)?;
        let trust = TrustStore::load(&dir)?;
        if !trust.allows_pairing_invite_share(authenticated_peer) {
            return Ok(InvitePreview::PermissionRequired);
        }
        self.reload_if_stale()?;
        let Some(ticket) = self.current_invite.as_deref().and_then(|text| decode(text).ok()) else {
            return Ok(InvitePreview::NotReady);
        };
        if ticket.addr.id.to_string() != issuer
            || ticket.expires_at <= now || self.issued.get(&ticket.nonce) != Some(&ticket.expires_at)
            || self.is_used(&ticket.nonce)
            || self.pending.get(&ticket.nonce).is_some_and(|device| device.expires_at > now)
        {
            return Ok(InvitePreview::NotReady);
        }
        Ok(InvitePreview::Ready(ticket))
    }

    pub fn directory(&self) -> Option<&Path> {
        self.path.parent().filter(|dir| !dir.as_os_str().is_empty())
    }

    /// Recover an already committed user decision, never infer a new one.
    /// The reader must hold the state lock and refresh both stores first.
    pub fn finish_decisions(&mut self, store: &mut TrustStore) -> Result<()> {
        self.finish_decisions_and_notify(store, &DECISION_CHANGES)
    }

    fn finish_decisions_and_notify(
        &mut self, store: &mut TrustStore, changes: &watch::Sender<u64>,
    ) -> Result<()> {
        if self.decisions.values().all(|decision| decision.applied) {
            return Ok(());
        }
        let mut applied = self.clone();
        for decision in applied.decisions.values_mut().filter(|value| !value.applied) {
            let device = &decision.device;
            let mut updated_store = store.clone();
            if decision.accepted {
                updated_store.allow(&device.id);
                if !updated_store.is_trusted(&device.id) {
                    updated_store.trust(&device.id, &device.name);
                }
                // Restore exactly the scope recorded by the local operator,
                // never infer it from the peer request or from an old receipt.
                if decision.remote_control {
                    updated_store.set_remote_control(&device.id, true);
                }
            } else {
                updated_store.revoke(&device.id);
            }
            updated_store.save()?;
            *store = updated_store;
            decision.applied = true;
        }
        applied.save()?;
        *self = applied;
        changes.send_modify(|version| *version = version.wrapping_add(1));
        Ok(())
    }

    /// A pending request, not just a device, is the unit of single consent.
    /// The persisted receipt consumes the ticket before publishing trust.
    pub fn decide(
        &mut self, store: &mut TrustStore, id: &str, request_id: &str, accepted: bool, now: u64,
    ) -> Result<Option<PendingDevice>> {
        self.decide_with_remote_control(store, id, request_id, accepted, false, now)
    }

    /// One existing host decision can cover the optional persistent remote-control
    /// capability. This takes the selected host scope, not caller-supplied peer metadata.
    pub fn decide_with_remote_control(
        &mut self, store: &mut TrustStore, id: &str, request_id: &str,
        accepted: bool, remote_control: bool, now: u64,
    ) -> Result<Option<PendingDevice>> {
        self.finish_decisions(store)?;
        if request_id.is_empty() || (remote_control && !accepted) {
            return Ok(None);
        }
        if let Some(previous) = self.decisions.get(request_id) {
            let still_effective = if accepted {
                store.is_trusted(id) && !store.is_revoked(id)
            } else {
                store.is_revoked(id)
            };
            return Ok((previous.device.id == id && previous.accepted == accepted
                && previous.remote_control == remote_control && still_effective
                && (!remote_control || store.allows_remote_control(id))).then(|| previous.device.clone()));
        }
        let Some((nonce, device)) = self.pending.iter().find(|(nonce, value)| {
            !self.used.contains_key(*nonce)
                && value.id == id && value.request_id == request_id && value.expires_at > now
        }) else {
            return Ok(None);
        };
        let (nonce, device) = (nonce.clone(), device.clone());
        let mut decided = self.clone();
        decided.pending.remove(&nonce);
        if accepted {
            decided.used.insert(nonce.clone(), device.ticket_expires_at);
        }
        for previous in decided.decisions.values_mut().filter(|d| d.device.id == id) {
            previous.superseded_for_waiter = true;
        }
        decided.decisions.insert(request_id.to_owned(), PairDecision {
            nonce, device: device.clone(), accepted, remote_control, applied: false, superseded_for_waiter: false,
        });
        decided.save()?;
        *self = decided;
        self.finish_decisions(store)?;
        Ok(Some(device))
    }

    /// 电脑确认：移出待确认，票从此作废。
    #[cfg(test)]
    pub fn confirm(&mut self, id: &str) -> Option<PendingDevice> {
        let nonce = self
            .pending
            .iter()
            .find(|(_, device)| device.id == id)
            .map(|(nonce, _)| nonce.clone())?;
        let device = self.pending.remove(&nonce)?;
        self.used.insert(nonce, device.ticket_expires_at.max(device.expires_at));
        Some(device)
    }

    /// 电脑拒绝：同样把票作废，设备由 TrustStore 记入撤销名单。
    #[cfg(test)]
    pub fn reject(&mut self, id: &str) -> Option<PendingDevice> {
        self.confirm(id)
    }

    /// 设备已经在可信名单里 / 被撤销：旧申请不再展示。
    pub fn cancel(&mut self, id: &str) {
        self.pending.retain(|_, device| device.id != id);
    }

    /// 用掉一张票。返回 `false` 表示它已经被用过（重复使用要被拒绝）。
    pub fn consume(&mut self, nonce: &str, expires_at: u64) -> bool {
        if self.used.contains_key(nonce) {
            return false;
        }
        self.used.insert(nonce.to_owned(), expires_at);
        true
    }

    /// 作废一张还没用过的票（重新生成二维码时，旧码立刻失效）。
    pub fn retire(&mut self, nonce: &str, expires_at: u64) {
        self.pending.remove(nonce);
        self.used.insert(nonce.to_owned(), expires_at);
    }

    // user:“p2p 与 relay 的稳定性核查，并按需优化”+(自动换路时保留已经绑定到申请设备的配对码)。
    pub fn retire_after_address_change(&mut self, nonce: &str, expires_at: u64) {
        if !self.pending.contains_key(nonce) {
            self.retire(nonce, expires_at);
        }
    }

    /// 清理早就过期的记录，文件不会无限长大。
    pub fn prune(&mut self, now: u64) {
        let horizon = now.saturating_sub(KEEP_USED_AFTER_EXPIRY_SECS);
        self.used
            .retain(|_, expires_at| *expires_at >= horizon.min(now));
        // 签发记录只在它还可能是「刚扫进来的票」时有意义；过期即删，内存不会长大。
        self.issued.retain(|_, expires_at| *expires_at > now);
        let used = &mut self.used;
        self.pending.retain(|nonce, device| {
            if device.expires_at > now {
                return true;
            }
            if device.ticket_expires_at != PERSISTENT_INVITE_EXPIRY {
                // Keep the original expiry behavior for old temporary tokens.
                used.insert(nonce.clone(), device.ticket_expires_at.max(device.expires_at));
            }
            false
        });
        self.decisions.retain(|_, decision| !decision.applied || decision.device.expires_at >= horizon);
    }
}

fn file_stamp(path: &Path) -> Option<(u64, u64)> {
    let metadata = std::fs::metadata(path).ok()?;
    let modified = metadata.modified().ok()?;
    let nanos = modified
        .duration_since(UNIX_EPOCH)
        .map(|elapsed| elapsed.as_nanos() as u64)
        .unwrap_or(0);
    Some((nanos, metadata.len()))
}

fn b64(bytes: &[u8]) -> String {
    codec::b64(bytes)
}

fn unb64(text: &str) -> Result<Vec<u8>> {
    codec::unb64(text)
}

fn hex_encode(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 0x0f) as usize] as char);
    }
    out
}

fn hex_decode(text: &str) -> Result<Vec<u8>> {
    if text.len() % 2 != 0 {
        bail!("odd number of hex digits");
    }
    let mut out = Vec::with_capacity(text.len() / 2);
    for pair in text.as_bytes().chunks(2) {
        let high = (pair[0] as char).to_digit(16).context("bad hex digit")? as u8;
        let low = (pair[1] as char).to_digit(16).context("bad hex digit")? as u8;
        out.push((high << 4) | low);
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use iroh::{EndpointId, TransportAddr};

    fn sample_addr(secret: &SecretKey) -> EndpointAddr {
        let mut addrs = std::collections::BTreeSet::new();
        addrs.insert(TransportAddr::Ip("127.0.0.1:4242".parse().unwrap()));
        EndpointAddr {
            id: EndpointId::from(secret.public()),
            addrs,
        }
    }


    /// user:“电脑显示待确认设备，用户确认配对”+(扫码只登记申请，确认前票不作废)。
    #[test]
    fn a_ticket_waits_for_confirmation_before_it_is_consumed() {
        let mut grants = PairingGrants::default();
        let nonce = new_nonce();
        assert_eq!(
            grants.request(&nonce, "phone-1", "Phone", 2_000, 1_000),
            PairingRequest::Waiting
        );
        assert_eq!(grants.pending_devices().len(), 1);
        assert!(!grants.is_used(&nonce));
        let confirmed = grants.confirm("phone-1").expect("pending");
        assert_eq!(confirmed.name, "Phone");
        assert!(grants.is_used(&nonce));
        assert!(grants.pending_devices().is_empty());
    }

    /// 同一张票不能同时给两台设备申请。
    #[test]
    fn a_pending_ticket_cannot_be_shared_by_another_device() {
        let mut grants = PairingGrants::default();
        let nonce = new_nonce();
        assert_eq!(
            grants.request(&nonce, "phone-1", "Phone", 2_000, 1_000),
            PairingRequest::Waiting
        );
        assert_eq!(
            grants.request(&nonce, "tablet-9", "Tablet", 2_000, 1_010),
            PairingRequest::TicketBusy
        );
    }

    /// 待确认记录落盘；过期后自动作废，同一张票不能复活。
    #[test]
    fn pending_survives_a_restart_and_expires_into_the_used_list() {
        let dir = std::env::temp_dir().join(format!("sunday-pending-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let nonce = new_nonce();
        let mut grants = PairingGrants::load(&dir).unwrap();
        assert_eq!(
            grants.request(&nonce, "phone-1", "Phone", 2_000, 1_000),
            PairingRequest::Waiting
        );
        grants.save().unwrap();

        let mut reloaded = PairingGrants::load(&dir).unwrap();
        assert_eq!(reloaded.pending_devices().len(), 1);
        reloaded.prune(3_000);
        assert!(reloaded.pending_devices().is_empty());
        assert!(reloaded.is_used(&nonce));
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// 造一张旧格式（`sunday2:`）的票：还没更新的电脑出的就是它。
    fn legacy_ticket(secret: &SecretKey, addr: &EndpointAddr, exp: u64) -> String {
        let body = serde_json::json!({
            "id": addr.id.to_string(),
            "addr": addr,
            "exp": exp,
            "nonce": new_nonce(),
        });
        let bytes = serde_json::to_vec(&body).unwrap();
        let signature = secret.sign(&bytes);
        let envelope = serde_json::json!({
            "b": b64(&bytes),
            "s": hex_encode(&signature.to_bytes()),
        });
        format!(
            "{LEGACY_PREFIX}{}",
            b64(&serde_json::to_vec(&envelope).unwrap())
        )
    }

    /// user:“扫码即可完成配对”+(一张正常票据应当能解出地址，并且带着还没用过的随机数)。
    #[test]
    fn a_fresh_ticket_decodes_and_carries_its_address() {
        let secret = SecretKey::generate();
        let addr = sample_addr(&secret);
        let ticket = issue(&addr, Duration::from_secs(300), 1_000).unwrap();
        assert!(is_pairing_ticket(&ticket.text));
        let parsed = decode_any(&ticket.text, 1_100).unwrap();
        assert_eq!(parsed.addr.id, addr.id);
        assert_eq!(parsed.nonce, ticket.nonce);
        assert_eq!(parsed.expires_at, 1_300);
        assert_eq!(parsed.origin, Origin::Issued);
    }

    /// user:“过期后必须重新生成”+(过了有效期就是不能用，且原因要说人话)。
    #[test]
    fn an_expired_ticket_is_refused_with_a_readable_reason() {
        let secret = SecretKey::generate();
        let addr = sample_addr(&secret);
        let ticket = issue(&addr, Duration::from_secs(300), 1_000).unwrap();
        let error = decode_any(&ticket.text, 1_301).unwrap_err().to_string();
        assert!(error.contains("已过期"), "unexpected reason: {error}");
    }

    /// 有效期再长也会被夹到 5 分钟。
    #[test]
    fn the_ttl_is_capped_at_five_minutes() {
        let secret = SecretKey::generate();
        let addr = sample_addr(&secret);
        let ticket = issue(&addr, Duration::from_secs(86_400), 1_000).unwrap();
        assert_eq!(ticket.expires_at, 1_000 + MAX_TTL_SECS);
    }

    /// user:“这远程连接的配对二维码信息量是不是过大了”“相机不太好用，容易扫不上”+(
    /// 同一台真实电脑（公共中继 + 六个网卡地址）出票必须短到手机上能扫；旧格式是 1163 个字符)。
    #[test]
    fn a_real_ticket_is_short_enough_to_scan() {
        let secret = SecretKey::generate();
        let addr = EndpointAddr {
            id: EndpointId::from(secret.public()),
            addrs: [
                TransportAddr::Relay("https://euc1-1.relay.n0.iroh.link./".parse().unwrap()),
                TransportAddr::Ip("26.225.255.49:61129".parse().unwrap()),
                TransportAddr::Ip("114.252.9.80:61129".parse().unwrap()),
                TransportAddr::Ip("172.26.160.1:61129".parse().unwrap()),
                TransportAddr::Ip("192.168.31.215:61129".parse().unwrap()),
                TransportAddr::Ip("[2408:8207:78b4:49a1::e65]:61131".parse().unwrap()),
            ]
            .into_iter()
            .collect(),
        };
        let ticket = issue(&addr, Duration::from_secs(300), 1_000).unwrap();
        assert!(
            ticket.text.len() <= 120,
            "ticket is {} chars: {}",
            ticket.text.len(),
            ticket.text
        );
        let parsed = decode_any(&ticket.text, 1_100).unwrap();
        assert_eq!(parsed.nonce, ticket.nonce);
    }

    /// user:“票据不可伪造”+(改一位就解不出原来那个随机数；名单里没有它，握手会被拒)。
    #[test]
    fn a_tampered_ticket_no_longer_matches_the_issued_nonce() {
        let secret = SecretKey::generate();
        let addr = sample_addr(&secret);
        let ticket = issue(&addr, Duration::from_secs(300), 1_000).unwrap();
        let mut tampered = ticket.text.clone();
        let last = tampered.pop().unwrap();
        tampered.push(if last == 'A' { 'B' } else { 'A' });
        if let Ok(parsed) = decode_any(&tampered, 1_100) {
            assert_ne!(parsed.nonce, ticket.nonce);
        }
    }

    /// 旧版 `sunday2:` 票仍然能验签解开：旧电脑出的码，新手机也要能扫。
    #[test]
    fn a_legacy_ticket_still_verifies() {
        let secret = SecretKey::generate();
        let addr = sample_addr(&secret);
        let text = legacy_ticket(&secret, &addr, 1_300);
        let parsed = decode_any(&text, 1_100).unwrap();
        assert_eq!(parsed.addr.id, addr.id);
        assert_eq!(parsed.origin, Origin::LegacySignature);
        assert!(decode_any(&text, 1_400).is_err(), "过期的旧票也不能用");
    }

    /// 旧票的签名仍然管用：改一位就验不过。
    #[test]
    fn a_tampered_legacy_ticket_is_refused() {
        let secret = SecretKey::generate();
        let addr = sample_addr(&secret);
        let text = legacy_ticket(&secret, &addr, 1_300);
        let mut tampered = text.clone();
        let last = tampered.pop().unwrap();
        tampered.push(if last == 'A' { 'B' } else { 'A' });
        assert!(decode_any(&tampered, 1_100).is_err());
    }

    /// user:“用过即失效”“重复使用要被拒绝”+(第二次消费同一个随机数必须失败，而且落盘后仍然失败)。
    #[test]
    fn a_nonce_can_only_be_consumed_once_even_after_a_restart() {
        let dir = std::env::temp_dir().join(format!("sunday-pair-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let nonce = new_nonce();
        let mut grants = PairingGrants::load(&dir).unwrap();
        assert!(grants.consume(&nonce, now() + 300));
        grants.save().unwrap();

        // 进程重启：重新从盘上读。
        let mut reloaded = PairingGrants::load(&dir).unwrap();
        assert!(reloaded.is_used(&nonce));
        assert!(!reloaded.consume(&nonce, now() + 300));
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// 重新生成二维码时旧码立刻作废，不需要等它自己过期。
    #[test]
    fn retiring_a_ticket_makes_it_unusable() {
        let mut grants = PairingGrants::default();
        let nonce = new_nonce();
        grants.retire(&nonce, 1_000);
        assert!(!grants.consume(&nonce, 1_000));
    }

    /// 过期的消费记录会被清掉，文件不会无限长大。
    #[test]
    fn pruning_drops_records_that_expired_long_ago() {
        let mut grants = PairingGrants::default();
        grants.consume("old", 1_000);
        grants.consume("fresh", 100_000);
        grants.prune(100_000);
        assert!(!grants.is_used("old"));
        assert!(grants.is_used("fresh"));
    }
}

#[cfg(test)]
mod decision_tests {
    use super::*;

    #[test]
    fn waiting_handshake_resolves_only_its_exact_unexpired_current_request() {
        use PendingResolution::{Approved, Pending, Refused};
        let mut grants = PairingGrants::default();
        let mut trust = TrustStore::default();
        grants.request("a", "peer", "One", 1000, 10);
        let first = grants.pending_request("a", "peer", 10).unwrap();
        let first_id = first.request_id.as_str();
        assert!(grants.pending_request("a", "other", 10).is_none());
        assert!(grants.pending_request("wrong", "peer", 10).is_none());
        assert!(grants.pending_request("a", "peer", first.expires_at).is_none());
        assert_eq!(grants.resolve_pending("a", "peer", first_id, 11, &trust), Pending);
        assert_eq!(grants.resolve_pending("a", "peer", "", 11, &trust), Refused);
        assert_eq!(grants.resolve_pending("a", "peer", first_id, first.expires_at, &trust), Refused);
        assert_eq!(grants.pending_for("peer"), Some(&first)); // resolution is read-only

        grants.request("b", "peer", "One", 1000, 12);
        let id = grants.pending_request("b", "peer", 12).unwrap().request_id;
        assert_eq!(grants.resolve_pending("a", "peer", first_id, 12, &trust), Refused);
        assert_eq!(grants.resolve_pending("b", "peer", first_id, 12, &trust), Refused);
        grants.decide(&mut trust, "peer", &id, true, 13).unwrap().unwrap();
        assert!(grants.pending_request("b", "peer", 13).is_none());
        assert_eq!(grants.resolve_pending("b", "peer", &id, 13, &trust), Approved);
        assert_eq!(grants.resolve_pending("b", "other", &id, 13, &trust), Refused);
        assert_eq!(grants.resolve_pending("a", "peer", &id, 13, &trust), Refused);
        assert_eq!(grants.resolve_pending("a", "peer", first_id, 13, &trust), Refused);
        assert_eq!(grants.resolve_pending("b", "peer", &id, 132, &trust), Refused);
        assert!(!trust.allows_remote_control("peer"));
    }

    #[test]
    fn waiting_handshake_denial_revocation_and_repair_cannot_revive_an_old_approval() {
        use PendingResolution::{Approved, Pending, Refused};
        let mut grants = PairingGrants::default();
        let mut trust = TrustStore::default();
        grants.request("old", "peer", "Peer", 300, 10);
        let old = grants.pending_request("old", "peer", 10).unwrap().request_id;
        grants.decide(&mut trust, "peer", &old, true, 10).unwrap().unwrap();
        assert_eq!(grants.resolve_pending("old", "peer", &old, 10, &trust), Approved);
        trust.revoke("peer");
        assert_eq!(grants.resolve_pending("old", "peer", &old, 10, &trust), Refused);
        grants.request("denied", "peer", "Peer", 300, 10);
        let denied = grants.pending_request("denied", "peer", 10).unwrap().request_id;
        assert_eq!(grants.resolve_pending("denied", "peer", &denied, 10, &trust), Pending);
        grants.decide(&mut trust, "peer", &denied, false, 10).unwrap().unwrap();
        assert_eq!(grants.resolve_pending("denied", "peer", &denied, 10, &trust), Refused);
        grants.request("new", "peer", "Peer", 300, 10);
        let fresh = grants.pending_request("new", "peer", 10).unwrap().request_id;
        grants.decide(&mut trust, "peer", &fresh, true, 10).unwrap().unwrap();
        assert_eq!(grants.resolve_pending("new", "peer", &fresh, 11, &trust), Approved);
        assert_eq!(grants.resolve_pending("old", "peer", &old, 11, &trust), Refused);
        assert_eq!(grants.resolve_pending("denied", "peer", &denied, 11, &trust), Refused);
    }

    #[test]
    fn waiting_handshake_notification_occurs_only_after_both_files_are_published() {
        use PendingResolution::{Approved, Refused};
        let dir = std::env::temp_dir().join(format!("sunday-waiting-handshake-{}", new_nonce()));
        std::fs::create_dir(&dir).unwrap();
        let guard = state_lock(&dir).unwrap();
        let mut grants = PairingGrants::load(&dir).unwrap();
        let mut trust = TrustStore::load(&dir).unwrap();
        let (changes, mut listener) = watch::channel(0u64);
        grants.request("t", "peer", "Phone", 200, 10);
        let id = grants.pending_request("t", "peer", 10).unwrap().request_id;
        // Real local approval persists, but the independent trust write fails.
        let trust_stage = dir.join("p2p-trust.tmp");
        std::fs::create_dir(&trust_stage).unwrap();
        assert!(grants.decide(&mut trust, "peer", &id, true, 11).is_err());
        assert_eq!(grants.resolve_pending("t", "peer", &id, 11, &trust), Refused);
        assert!(grants.finish_decisions_and_notify(&mut trust, &changes).is_err());
        assert!(!listener.has_changed().unwrap());
        std::fs::remove_dir(trust_stage).unwrap();

        // Even after trust is written, failure to publish the applied receipt
        // must neither wake the stream nor grant a stale, merely trusted peer.
        let grant_stage = dir.join("p2p-pairing.tmp");
        std::fs::create_dir(&grant_stage).unwrap();
        assert!(grants.finish_decisions_and_notify(&mut trust, &changes).is_err());
        assert!(TrustStore::load(&dir).unwrap().is_trusted("peer"));
        assert_eq!(grants.resolve_pending("t", "peer", &id, 11, &trust), Refused);
        assert!(!listener.has_changed().unwrap());
        std::fs::remove_dir(grant_stage).unwrap();

        grants.finish_decisions_and_notify(&mut trust, &changes).unwrap();
        assert!(listener.has_changed().unwrap());
        assert_eq!(*listener.borrow_and_update(), 1);
        assert_eq!(PairingGrants::load(&dir).unwrap().resolve_pending(
            "t", "peer", &id, 12, &TrustStore::load(&dir).unwrap(),
        ), Approved);
        grants.finish_decisions_and_notify(&mut trust, &changes).unwrap();
        assert!(!listener.has_changed().unwrap());
        drop(guard);
        for name in ["p2p-trust.json", "p2p-pairing.json", "p2p-pairing.lock"] {
            std::fs::remove_file(dir.join(name)).unwrap();
        }
        std::fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn one_existing_consent_grants_only_the_selected_additional_capability() {
        let mut grants = PairingGrants::default();
        let mut store = TrustStore::default();
        assert_eq!(grants.request("ticket", "paired-desktop", "Desktop", 100, 10), PairingRequest::Waiting);
        let request = grants.pending_devices().into_iter().next().unwrap();
        assert!(grants.decide_with_remote_control(
            &mut store, "paired-desktop", &request.request_id, true, true, 12,
        ).unwrap().is_some());
        assert!(store.is_trusted("paired-desktop"));
        assert!(store.allows_remote_control("paired-desktop"));
        assert!(store.set_remote_control("paired-desktop", false));
        assert!(store.is_trusted("paired-desktop"));
        assert!(!store.allows_remote_control("paired-desktop"));
        assert!(grants.decide_with_remote_control(
            &mut store, "paired-desktop", &request.request_id, true, true, 13,
        ).unwrap().is_none());
        assert!(!store.allows_remote_control("paired-desktop"));
    }

    #[test]
    fn old_device_records_and_replayed_general_pairing_are_not_promoted() {
        let mut store: TrustStore = serde_json::from_str(
            r#"{"devices":[{"id":"existing","name":"Old","added_at":1}]}"#,
        ).unwrap();
        assert!(store.is_trusted("existing") && !store.allows_remote_control("existing"));
        let mut grants = PairingGrants::default();
        assert_eq!(grants.request("conversation", "chat", "Chat", 100, 10), PairingRequest::Waiting);
        let request = grants.pending_devices().into_iter().next().unwrap();
        assert!(grants.decide(&mut store, "chat", &request.request_id, true, 12).unwrap().is_some());
        assert!(!store.allows_remote_control("chat"));
        assert!(grants.decide_with_remote_control(
            &mut store, "chat", &request.request_id, true, true, 13,
        ).unwrap().is_none());
        assert!(!store.allows_remote_control("chat"));
        assert!(!store.set_remote_control("unknown", true));
        store.revoke("chat");
        assert!(!store.set_remote_control("chat", true));
    }


    #[test]
    fn approval_is_stable_for_one_request_and_idempotent_after_commit() {
        let mut grants = PairingGrants::default();
        let mut trust = TrustStore::default();
        assert_eq!(grants.request("invite-1", "device", "Phone", 1000, 10), PairingRequest::Waiting);
        let request = grants.pending_for("device").unwrap().clone();
        assert_eq!(request.expires_at, 10 + REQUEST_TTL_SECS);
        grants.request("invite-1", "device", "Phone", 1000, 11);
        assert_eq!(grants.pending_for("device").unwrap(), &request);
        assert_eq!(grants.decide(&mut trust, "device", &request.request_id, true, 12).unwrap(), Some(request.clone()));
        assert!(trust.is_trusted("device") && grants.is_used("invite-1"));
        assert_eq!(grants.decide(&mut trust, "device", &request.request_id, true, 13).unwrap(), Some(request.clone()));
        trust.revoke("device");
        assert_eq!(grants.decide(&mut trust, "device", &request.request_id, true, 14).unwrap(), None);
        assert!(trust.is_revoked("device"));
    }

    #[test]
    fn expiry_of_one_request_does_not_consume_the_invite() {
        let mut grants = PairingGrants::default();
        let mut trust = TrustStore::default();
        grants.request("invite-1", "first", "First", PERSISTENT_INVITE_EXPIRY, 10);
        let request = grants.pending_for("first").unwrap().clone();
        let deadline = request.expires_at;
        assert_eq!(grants.decide(&mut trust, "first", &request.request_id, true, deadline).unwrap(), None);
        assert!(!trust.is_trusted("first") && !grants.is_used("invite-1"));
        grants.prune(deadline);
        assert_eq!(grants.request("invite-1", "second", "Second", PERSISTENT_INVITE_EXPIRY, deadline), PairingRequest::Waiting);
        let second = grants.pending_for("second").unwrap().clone();
        assert_ne!(request.request_id, second.request_id);
        assert_eq!(grants.decide(&mut trust, "second", &second.request_id, true, deadline + 1).unwrap(), Some(second));
    }

    #[test]
    fn rejection_frees_the_invite_for_a_different_device() {
        let mut grants = PairingGrants::default();
        let mut trust = TrustStore::default();
        grants.request("invite-1", "first", "First", 1000, 10);
        let request = grants.pending_for("first").unwrap().clone();
        assert_eq!(grants.decide(&mut trust, "first", &request.request_id, false, 11).unwrap(), Some(request));
        assert!(!grants.is_used("invite-1") && trust.is_revoked("first"));
        assert_eq!(grants.request("invite-1", "second", "Second", 1000, 12), PairingRequest::Waiting);
    }

    #[test]
    fn unused_invitation_survives_restart_then_rotates_on_approval() {
        let dir = std::env::temp_dir().join(format!("sunday-fixed-invite-{}", new_nonce()));
        std::fs::create_dir(&dir).unwrap();
        let guard = state_lock(&dir).unwrap();
        let id = SecretKey::generate().public();
        let addr = EndpointAddr::new(id);
        let mut grants = PairingGrants::load(&dir).unwrap();
        let code = grants.current_invitation(&addr, 10, false).unwrap();
        assert_eq!(code.expires_at, PERSISTENT_INVITE_EXPIRY);

        let mut reopened = PairingGrants::load(&dir).unwrap();
        let same = reopened.current_invitation(&addr, 100_000, false).unwrap();
        assert_eq!(same.text, code.text);
        assert!(reopened.was_issued(&same.nonce));
        reopened.request(&same.nonce, "device", "Phone", same.expires_at, 100_001);
        let request = reopened.pending_for("device").unwrap().clone();
        let mut store = TrustStore::load(&dir).unwrap();
        reopened.decide(&mut store, "device", &request.request_id, true, 100_002).unwrap();
        let rotated = reopened.current_invitation(&addr, 100_003, false).unwrap();
        assert_ne!(rotated.text, same.text);
        assert!(reopened.is_used(&same.nonce));

        drop(guard);
        for name in ["p2p-trust.json", "p2p-pairing.json", "p2p-pairing.lock"] {
            std::fs::remove_file(dir.join(name)).unwrap();
        }
        std::fs::remove_dir(&dir).unwrap();
    }

    #[test]
    fn committed_consent_survives_a_failed_trust_write_without_a_second_action() {
        let dir = std::env::temp_dir().join(format!("sunday-pair-decision-{}", new_nonce()));
        std::fs::create_dir(&dir).unwrap();
        let _lock = state_lock(&dir).unwrap();
        let mut grants = PairingGrants::load(&dir).unwrap();
        let mut trust = TrustStore::load(&dir).unwrap();
        grants.request("invite-1", "device", "Phone", 1000, 10);
        let request = grants.pending_for("device").unwrap().clone();
        // Simulate a local storage error on the trust projection after the
        // single durable consent has already been staged.
        let obstructed_stage = dir.join("p2p-trust.tmp");
        std::fs::create_dir(&obstructed_stage).unwrap();
        assert!(grants.decide(&mut trust, "device", &request.request_id, true, 11).is_err());
        assert!(!trust.is_trusted("device"));
        std::fs::remove_dir(&obstructed_stage).unwrap();
        let mut recovered = PairingGrants::load(&dir).unwrap();
        assert!(recovered.is_used("invite-1") && recovered.pending_for("device").is_none());
        recovered.finish_decisions(&mut trust).unwrap();
        assert!(TrustStore::load(&dir).unwrap().is_trusted("device"));
        drop(_lock);
        // Remove only the synthetic files and directories this fixture owns.
        for name in ["p2p-trust.json", "p2p-pairing.json", "p2p-pairing.lock"] {
            std::fs::remove_file(dir.join(name)).unwrap();
        }
        std::fs::remove_dir(&dir).unwrap();
    }
}
