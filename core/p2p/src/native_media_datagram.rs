//! Deadline-aware media datagrams. This opt-in transport component does not
//! admit peers, manage grants, create endpoints or bypass picture proofs.
//! The owning authenticated media session supplies all of those boundaries.

use std::collections::BTreeMap;

pub mod fec;
pub use crate::native_media_codec::{has_independent_access_unit, Codec};

const MAGIC: &[u8; 4] = b"SVD1";
const HEADER: usize = 40;
pub const MAX_UNIT: usize = 2 * 1024 * 1024 + 33;
const MAX_SHARDS: usize = 2048;
const MAX_CONCURRENT: usize = 4;
const MAX_REASSEMBLY_BYTES: usize = 4 * 1024 * 1024;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct FrameId {
    /// SCV2's sender PTS. Only comparable within the negotiated media flow.
    pub pts_us: u64,
    /// Consecutive emitted AUs, not raw captures or observed arrival order.
    pub ordinal: u32,
}

/// Public, non-authorizing marker of the generation bound by a successful
/// reliable media handshake. The actual grant is never read from a datagram.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct FlowTag([u8; 12]);

impl FlowTag {
    pub fn from_generation(generation: &crate::native_media_wire::MediaId) -> Self {
        let printable = crate::native_media_wire::media_trace_flow_tag(generation);
        let mut tag = [0; 12];
        for (i, byte) in tag.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&printable[i * 2..i * 2 + 2], 16)
                .expect("validated hex flow tag");
        }
        Self(tag)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
struct Descriptor {
    generation: FlowTag,
    id: FrameId,
    unit_size: usize,
    stride: usize,
    count: usize,
    independent_hint: bool,
    codec: Codec,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum FrameError {
    WrongGeneration,
    BadHeader,
    BadFragment,
    TooLarge,
    ConflictingDescriptor,
    ConflictingDuplicate,
    InvalidKeyframe,
}

/// A validated input packet for this already-authenticated transport flow.
/// The outer QUIC media generation is intentionally not taken from a datagram.
pub struct Fragment<'a> {
    desc: Descriptor,
    index: usize,
    data: &'a [u8],
}

impl<'a> Fragment<'a> {
    pub fn parse(data: &'a [u8]) -> Result<Self, FrameError> {
        if data.len() <= HEADER || data.get(..4) != Some(MAGIC) || data[4] > 1 || data[5] > 1 {
            return Err(FrameError::BadHeader);
        }
        let word = |from: usize| u16::from_be_bytes([data[from], data[from + 1]]) as usize;
        let index = word(6);
        let count = word(8);
        let stride = word(10);
        let ordinal = u32::from_be_bytes(data[12..16].try_into().unwrap());
        let pts_us = u64::from_be_bytes(data[16..24].try_into().unwrap());
        let unit_size = u32::from_be_bytes(data[24..28].try_into().unwrap()) as usize;
        if unit_size == 0 || unit_size > MAX_UNIT {
            return Err(FrameError::TooLarge);
        }
        if count == 0
            || count > MAX_SHARDS
            || index >= count
            || stride == 0
            || ordinal == 0
            || unit_size.div_ceil(stride) != count
        {
            return Err(FrameError::BadHeader);
        }
        let offset = index * stride;
        if (unit_size - offset).min(stride) != data.len() - HEADER {
            return Err(FrameError::BadFragment);
        }
        Ok(Self {
            desc: Descriptor {
                generation: FlowTag(data[28..HEADER].try_into().unwrap()),
                id: FrameId { ordinal, pts_us },
                unit_size,
                stride,
                count,
                independent_hint: data[4] == 1,
                codec: if data[5] == 0 {
                    Codec::Avc
                } else {
                    Codec::Hevc
                },
            },
            index,
            data: &data[HEADER..],
        })
    }
}

pub struct Packetizer<'a> {
    descriptor: Descriptor,
    bytes: &'a [u8],
    next: usize,
}

impl<'a> Packetizer<'a> {
    /// The negotiated QUIC payload maximum may change. Use the current
    /// connection value at construction; do not enqueue a giant batch.
    pub fn new(
        bytes: &'a [u8],
        generation: FlowTag,
        id: FrameId,
        codec: Codec,
        independent: bool,
        max_datagram_size: usize,
    ) -> Result<Self, FrameError> {
        if bytes.is_empty() || bytes.len() > MAX_UNIT {
            return Err(FrameError::TooLarge);
        }
        let stride = max_datagram_size
            .checked_sub(HEADER)
            .filter(|value| (1..=u16::MAX as usize).contains(value))
            .ok_or(FrameError::BadHeader)?;
        let count = bytes.len().div_ceil(stride);
        if count > MAX_SHARDS || id.ordinal == 0 {
            return Err(FrameError::BadHeader);
        }
        Ok(Self {
            descriptor: Descriptor {
                generation,
                id,
                unit_size: bytes.len(),
                stride,
                count,
                independent_hint: independent,
                codec,
            },
            bytes,
            next: 0,
        })
    }

    pub fn len(&self) -> usize {
        self.descriptor.count
    }
    pub fn is_empty(&self) -> bool {
        self.next >= self.descriptor.count
    }
    /// Retrying a fragment does not force the caller to resequence other units.
    pub fn at(&self, index: usize) -> Option<Vec<u8>> {
        let d = self.descriptor;
        if index >= d.count {
            return None;
        }
        let from = index * d.stride;
        let section = &self.bytes[from..(from + d.stride).min(d.unit_size)];
        let mut out = Vec::with_capacity(HEADER + section.len());
        out.extend_from_slice(MAGIC);
        out.extend_from_slice(&[u8::from(d.independent_hint), d.codec as u8]);
        out.extend_from_slice(&(index as u16).to_be_bytes());
        out.extend_from_slice(&(d.count as u16).to_be_bytes());
        out.extend_from_slice(&(d.stride as u16).to_be_bytes());
        out.extend_from_slice(&d.id.ordinal.to_be_bytes());
        out.extend_from_slice(&d.id.pts_us.to_be_bytes());
        out.extend_from_slice(&(d.unit_size as u32).to_be_bytes());
        out.extend_from_slice(&d.generation.0);
        out.extend_from_slice(section);
        Some(out)
    }
}

impl Iterator for Packetizer<'_> {
    type Item = Vec<u8>;
    fn next(&mut self) -> Option<Self::Item> {
        let out = self.at(self.next)?;
        self.next += 1;
        Some(out)
    }
}

#[derive(Debug, Eq, PartialEq)]
pub struct CompleteUnit {
    pub id: FrameId,
    /// Hint only. The receiver still validates actual codec random access.
    pub independent_hint: bool,
    pub codec: Codec,
    pub bytes: Vec<u8>,
}

struct Assembly {
    desc: Descriptor,
    cutoff_us: u64,
    buffer: Vec<u8>,
    bits: Vec<bool>,
    filled: usize,
}

/// Bounds are negotiated and associated with an owning media connection.
/// This reassembler never knows the trusted peer, receipt, or an endpoint.
pub struct Reassembler {
    generation: FlowTag,
    retired: bool,
    buffer_bytes: usize,
    assemblies: BTreeMap<u32, Assembly>,
    floor: u32,
}

impl Reassembler {
    pub fn new(generation: FlowTag) -> Self {
        Self {
            generation,
            retired: false,
            buffer_bytes: 0,
            assemblies: BTreeMap::new(),
            floor: 0,
        }
    }
    /// Invoked by the owning, already authenticated transport on revocation or
    /// shutdown. This receiver cannot be re-armed even by a valid old shard.
    pub fn retire(&mut self) {
        self.retired = true;
        self.assemblies.clear();
        self.buffer_bytes = 0;
    }
    pub fn reserved_bytes(&self) -> usize {
        self.buffer_bytes
    }

    fn remove(&mut self, ordinal: u32) -> Option<Assembly> {
        let old = self.assemblies.remove(&ordinal)?;
        self.buffer_bytes -= old.desc.unit_size;
        Some(old)
    }

    pub fn expire(&mut self, now_us: u64) {
        self.assemblies.retain(|_, value| {
            let keep = now_us < value.cutoff_us;
            if !keep {
                self.buffer_bytes -= value.desc.unit_size;
            }
            keep
        });
    }

    /// After displaying an independent keyframe, an older incomplete unit can
    /// no longer become useful; free it immediately, not after retransmission.
    pub fn advance_floor(&mut self, ordinal: u32) {
        self.floor = self.floor.max(ordinal);
        self.assemblies.retain(|seq, value| {
            let keep = *seq > self.floor;
            if !keep {
                self.buffer_bytes -= value.desc.unit_size;
            }
            keep
        });
    }

    pub fn push(
        &mut self,
        packet: Fragment<'_>,
        now_us: u64,
        cutoff_us: u64,
    ) -> Result<Option<CompleteUnit>, FrameError> {
        if self.retired {
            return Ok(None);
        }
        if packet.desc.generation != self.generation {
            return Err(FrameError::WrongGeneration);
        }
        self.expire(now_us);
        let Fragment { desc, index, data } = packet;
        let ordinal = desc.id.ordinal;
        if ordinal <= self.floor || now_us >= cutoff_us {
            return Ok(None);
        }
        if self
            .assemblies
            .get(&ordinal)
            .is_some_and(|a| a.desc != desc)
        {
            self.remove(ordinal);
            return Err(FrameError::ConflictingDescriptor);
        }
        if !self.assemblies.contains_key(&ordinal) {
            while self.assemblies.len() >= MAX_CONCURRENT
                || self.buffer_bytes + desc.unit_size > MAX_REASSEMBLY_BYTES
            {
                let Some(&oldest) = self.assemblies.keys().next() else {
                    return Ok(None);
                };
                if oldest > ordinal {
                    return Ok(None);
                } // do not evict newer frames for an old shard
                self.remove(oldest);
            }
            self.buffer_bytes += desc.unit_size;
            self.assemblies.insert(
                ordinal,
                Assembly {
                    desc,
                    cutoff_us,
                    buffer: vec![0; desc.unit_size],
                    bits: vec![false; desc.count],
                    filled: 0,
                },
            );
        }
        let slot = self.assemblies.get_mut(&ordinal).unwrap();
        let start = index * desc.stride;
        let target = &mut slot.buffer[start..start + data.len()];
        if slot.bits[index] {
            if target == data {
                return Ok(None);
            }
            self.remove(ordinal);
            return Err(FrameError::ConflictingDuplicate);
        }
        target.copy_from_slice(data);
        slot.bits[index] = true;
        slot.filled += 1;
        if slot.filled != slot.desc.count {
            return Ok(None);
        }
        let full = self.remove(ordinal).unwrap();
        Ok(Some(CompleteUnit {
            id: desc.id,
            codec: desc.codec,
            independent_hint: desc.independent_hint,
            bytes: full.buffer,
        }))
    }
}

/// Bounded per-request retransmission candidate. It is never called for the
/// wrong grant: caller matches the acknowledged generation/ordinal first.
pub fn may_repair(now_us: u64, cutoff_us: u64, media_rtt_us: Option<u64>, margin_us: u64) -> bool {
    media_rtt_us.is_some_and(|rtt| now_us.saturating_add(rtt).saturating_add(margin_us) < cutoff_us)
}

/// AV C uses SPS/PPS before an IDR; HEVC also needs VPS. Annex-B parameters
/// and a random access NAL must be in the actual new access unit, not inferred
/// from local flags or a codec description cached from an abandoned generation.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Access {
    Independent,
    Dependent,
    HoldForEarlier,
    AwaitIndependent,
    Stale,
}

/// Verify dependency continuity independently from receipt possession. No
/// result from this type grants input, accepts an ACK, or renews a session.
#[derive(Default)]
pub struct DependencyGate {
    next_ordinal: Option<u32>,
    last_pts: Option<u64>,
    abandoned_through: u32,
    retired: bool,
}

impl DependencyGate {
    pub fn lost(&mut self, lost_ordinal: u32) {
        if self.next_ordinal.is_some_and(|v| v <= lost_ordinal) {
            self.next_ordinal = None;
            self.abandoned_through = self.abandoned_through.max(lost_ordinal);
        }
    }

    pub fn retire(&mut self) {
        self.retired = true;
        self.next_ordinal = None;
    }

    /// Declaring a pending AU lost must be done only after the real caller's
    /// bounded wait/NACK opportunity. A future dependent frame does not force
    /// an automatic loss, allowing bounded arrival reordering.
    pub fn decide(&mut self, unit: &CompleteUnit, annex_b: &[u8]) -> Access {
        let ordinal = unit.id.ordinal;
        if self.retired
            || ordinal <= self.abandoned_through
            || self.last_pts.is_some_and(|old| old >= unit.id.pts_us)
            || self.next_ordinal.is_some_and(|expected| ordinal < expected)
        {
            return Access::Stale;
        }
        let key = unit.independent_hint && has_independent_access_unit(unit.codec, annex_b);
        let decision = if key {
            Access::Independent
        } else {
            match self.next_ordinal {
                None => return Access::AwaitIndependent,
                Some(expected) if ordinal != expected => return Access::HoldForEarlier,
                Some(_) if unit.independent_hint => {
                    // An encoding transition that was flagged as independent
                    // without the actual parameters cannot bridge the chain.
                    self.lost(ordinal);
                    return Access::AwaitIndependent;
                }
                Some(_) => Access::Dependent,
            }
        };
        self.next_ordinal = ordinal.checked_add(1);
        self.last_pts = Some(unit.id.pts_us);
        decision
    }
}

/// Carrier selection input is only an opt-in offer. The existing Iroh/Core
/// authorization succeeds separately and may always deny or retire its scope.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum SelectedCarrier {
    ReliableScv2,
    DeadlineDatagramsV1,
}

pub fn select_carrier(
    explicit_dev_opt_in: bool,
    local_version: u8,
    peer_version: u8,
    quic_datagram_max: Option<usize>,
) -> SelectedCarrier {
    if explicit_dev_opt_in
        && local_version == 1
        && peer_version == 1
        && quic_datagram_max.is_some_and(|max| (HEADER + 256..=u16::MAX as usize).contains(&max))
    {
        SelectedCarrier::DeadlineDatagramsV1
    } else {
        SelectedCarrier::ReliableScv2
    }
}

/// This marker must travel on a separate authenticated *reliable* channel
/// owned by the same media grant. It is never included in datagram fragments
/// and cannot authorize input by itself.
#[derive(Clone, Copy)]
pub struct ReliableProofMarker {
    generation: FlowTag,
    id: FrameId,
    proof: [u8; 16],
}

impl ReliableProofMarker {
    pub const WIRE_LEN: usize = 44;

    /// Wire format is for a reliable stream of an active, authorized media
    /// connection only. Never put these bytes into a datagram or telemetry.
    pub fn encode_on_reliable(self) -> [u8; Self::WIRE_LEN] {
        let mut wire = [0; Self::WIRE_LEN];
        wire[..4].copy_from_slice(b"SDP1");
        wire[4..16].copy_from_slice(&self.generation.0);
        wire[16..20].copy_from_slice(&self.id.ordinal.to_be_bytes());
        wire[20..28].copy_from_slice(&self.id.pts_us.to_be_bytes());
        wire[28..].copy_from_slice(&self.proof);
        wire
    }

    pub fn decode_on_reliable(
        wire: &[u8; Self::WIRE_LEN],
        expected: FlowTag,
    ) -> Result<Self, FrameError> {
        if &wire[..4] != b"SDP1" || wire[28..].iter().all(|&byte| byte == 0) {
            return Err(FrameError::BadHeader);
        }
        if wire[4..16] != expected.0 {
            return Err(FrameError::WrongGeneration);
        }
        let ordinal = u32::from_be_bytes(wire[16..20].try_into().unwrap());
        if ordinal == 0 {
            return Err(FrameError::BadHeader);
        }
        Ok(Self {
            generation: expected,
            id: FrameId {
                ordinal,
                pts_us: u64::from_be_bytes(wire[20..28].try_into().unwrap()),
            },
            proof: wire[28..].try_into().unwrap(),
        })
    }
}
const SCV2_HEAD: usize = 33;
const SCV2_PROOF_FROM: usize = 17;
fn scv2_shape(id: FrameId, video: &[u8]) -> Result<(), FrameError> {
    if video.len() <= SCV2_HEAD
        || video.len() > MAX_UNIT
        || video.get(..4) != Some(b"SCV2")
        || video[16] > 1
        || u32::from_be_bytes(video[4..8].try_into().unwrap()) as usize != video.len() - SCV2_HEAD
        || u64::from_be_bytes(video[8..16].try_into().unwrap()) != id.pts_us
        || id.ordinal == 0
    {
        return Err(FrameError::BadHeader);
    }
    Ok(())
}

/// Preserve the existing complete SCV2 picture bytes, except for removal of
/// the receipt before any unreliable send. Call only on a Core-authorized
/// media flow. Existing packet validation still applies at the decoder.
pub fn split_unreliable_video(
    generation: FlowTag,
    id: FrameId,
    full: &[u8],
) -> Result<(Vec<u8>, Option<ReliableProofMarker>), FrameError> {
    scv2_shape(id, full)?;
    let mut video = full.to_vec();
    let marker = &full[SCV2_PROOF_FROM..SCV2_HEAD];
    let proof = if marker.iter().any(|&value| value != 0) {
        if full[16] != 1 {
            return Err(FrameError::BadHeader);
        }
        Some(ReliableProofMarker {
            generation,
            id,
            proof: marker.try_into().unwrap(),
        })
    } else {
        None
    };
    video[SCV2_PROOF_FROM..SCV2_HEAD].fill(0);
    Ok((video, proof))
}

/// Minimal secure reconstruction facade. It cannot admit or re-authorize
/// peers. The P2P adapter owns the authenticated media connection and must
/// revoke this object along with its existing grab/lease/receipt state.
pub struct ScopedInbound {
    generation: FlowTag,
    codec: Codec,
    frames: Reassembler,
    dependency: DependencyGate,
    proof_marker: Option<ReliableProofMarker>,
    proof_floor: u32,
    retired: bool,
}
impl ScopedInbound {
    pub fn new(generation: FlowTag, codec: Codec) -> Self {
        Self {
            generation,
            codec,
            frames: Reassembler::new(generation),
            dependency: DependencyGate::default(),
            proof_marker: None,
            proof_floor: 0,
            retired: false,
        }
    }

    pub fn retire(&mut self) {
        self.retired = true;
        self.proof_marker = None;
        self.frames.retire();
        self.dependency.retire();
    }

    pub fn mark_missing_reference(&mut self, sequence: u32) {
        self.dependency.lost(sequence);
    }

    /// Validate scope and monotonic use. This accepts metadata only; calling
    /// it does not prove that a video frame was actually displayed.
    pub fn on_reliable_proof(&mut self, marker: ReliableProofMarker) -> bool {
        if self.retired
            || self.generation != marker.generation
            || marker.id.ordinal <= self.proof_floor
            || self
                .proof_marker
                .is_some_and(|old| marker.id.ordinal <= old.id.ordinal)
        {
            return false;
        }
        self.proof_marker = Some(marker);
        true
    }

    pub fn on_video(
        &mut self,
        datagram: &[u8],
        now_us: u64,
        deadline_us: u64,
    ) -> Result<Option<CompleteUnit>, FrameError> {
        if self.retired {
            return Ok(None);
        }
        let fragment = Fragment::parse(datagram)?;
        if fragment.desc.codec != self.codec {
            return Err(FrameError::BadHeader);
        }
        self.frames.push(fragment, now_us, deadline_us)
    }

    /// Called only at the final existing picture handoff. A driver may hold
    /// fully reassembled future units while their prior ordinal can still
    /// arrive; once that deadline expires, call mark_missing_reference.
    pub fn approve_picture(&mut self, unit: &mut CompleteUnit) -> Result<Access, FrameError> {
        if self.retired {
            return Ok(Access::Stale);
        }
        if unit.codec != self.codec {
            return Err(FrameError::BadHeader);
        }
        scv2_shape(unit.id, &unit.bytes)?;
        // A peer must not smuggle a grant receipt through an unreliable AU.
        if unit.bytes[SCV2_PROOF_FROM..SCV2_HEAD]
            .iter()
            .any(|&v| v != 0)
            || (unit.bytes[16] == 1) != unit.independent_hint
        {
            return Err(FrameError::BadHeader);
        }
        let matched = self.proof_marker.filter(|mark| mark.id == unit.id);
        if matched.is_some()
            && (!unit.independent_hint
                || !has_independent_access_unit(unit.codec, &unit.bytes[SCV2_HEAD..]))
        {
            return Err(FrameError::InvalidKeyframe);
        }
        let access = self.dependency.decide(unit, &unit.bytes[SCV2_HEAD..]);
        if access == Access::Independent {
            self.frames.advance_floor(unit.id.ordinal);
            if let Some(proof) = matched {
                unit.bytes[SCV2_PROOF_FROM..SCV2_HEAD].copy_from_slice(&proof.proof);
                self.proof_marker = None;
            }
            self.proof_floor = self.proof_floor.max(unit.id.ordinal);
        }
        Ok(access)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct SendSlot {
    pub start_us: u64,
    pub finish_us: u64,
}

/// Local send reservations on a single media connection. Rate comes only
/// from authorized delivery/transport policy, not any impairment fixture.
pub struct DeadlinePacer {
    rate_bps: u64,
    next_us: u64,
    max_locally_queued_us: u64,
}

impl DeadlinePacer {
    pub fn new(rate_bps: u64, max_locally_queued_us: u64) -> Option<Self> {
        if rate_bps == 0 || max_locally_queued_us == 0 {
            return None;
        }
        Some(Self {
            rate_bps,
            next_us: 0,
            max_locally_queued_us,
        })
    }

    pub fn update_measured_rate(&mut self, usable_rate_bps: u64) {
        if usable_rate_bps != 0 {
            self.rate_bps = usable_rate_bps;
        }
    }

    pub fn reserve(&mut self, now_us: u64, bytes: usize, expiry_us: u64) -> Option<SendSlot> {
        if bytes == 0 || bytes > MAX_UNIT {
            return None;
        }
        let start_us = now_us.max(self.next_us);
        if start_us.saturating_sub(now_us) >= self.max_locally_queued_us {
            return None;
        }
        let service_us: u64 = ((bytes as u128) * 8_000_000)
            .div_ceil(self.rate_bps.into())
            .try_into()
            .ok()?;
        let finish_us = start_us.checked_add(service_us)?;
        if finish_us >= expiry_us {
            return None;
        }
        self.next_us = finish_us;
        Some(SendSlot {
            start_us,
            finish_us,
        })
    }

    /// Forget only *local* future reservations when pruning an overdue
    /// chain, never claim to clear datagrams already in the network.
    pub fn discard_local_reservations(&mut self, now_us: u64) {
        self.next_us = now_us;
    }
}

/// Share explicit measured spare bytes with repair, and only under a
/// negotiated protection capability and a relevant valid loss observation.
pub fn fec_parity_budget(
    negotiated: bool,
    observed_loss: bool,
    now_us: u64,
    expiry_us: u64,
    anticipated_send_us: u64,
    spare_bytes: usize,
    stripe_width: usize,
    requested_rows: usize,
) -> usize {
    if !negotiated
        || !observed_loss
        || stripe_width == 0
        || now_us.saturating_add(anticipated_send_us) >= expiry_us
    {
        return 0;
    }
    requested_rows.min(2).min(spare_bytes / stripe_width)
}

#[cfg(test)]
mod tests {
    use super::*;

    const GENERATION: FlowTag = FlowTag([1; 12]);
    const GOOD: &[u8] = &[
        0, 0, 1, 0x67, 0x42, 0x20, 0x1e, 0x80, 0, 0, 1, 0x68, 0xc0, 0, 0, 1, 0x65, 0xb8,
    ];

    #[test]
    fn incomplete_old_access_unit_never_heads_new_keyframe() {
        let old = Packetizer::new(
            &[1; 17],
            GENERATION,
            FrameId {
                pts_us: 33_000,
                ordinal: 1,
            },
            Codec::Avc,
            false,
            46,
        )
        .unwrap();
        let new = Packetizer::new(
            GOOD,
            GENERATION,
            FrameId {
                pts_us: 66_000,
                ordinal: 2,
            },
            Codec::Avc,
            true,
            46,
        )
        .unwrap();
        let mut receive = Reassembler::new(GENERATION);
        assert!(receive
            .push(Fragment::parse(&old.at(0).unwrap()).unwrap(), 10, 100)
            .unwrap()
            .is_none());
        let mut out = None;
        for index in (0..new.len()).rev() {
            out = receive
                .push(Fragment::parse(&new.at(index).unwrap()).unwrap(), 20, 100)
                .unwrap();
        }
        let assembled = out.unwrap();
        assert_eq!(assembled.id.ordinal, 2);
        assert_eq!(assembled.bytes, GOOD);
        assert!(has_independent_access_unit(
            assembled.codec,
            &assembled.bytes
        ));
        receive.advance_floor(2);
        assert_eq!(receive.reserved_bytes(), 0);
        assert!(receive
            .push(Fragment::parse(&old.at(1).unwrap()).unwrap(), 30, 100)
            .unwrap()
            .is_none());
    }

    #[test]
    fn old_units_cannot_be_completed_late_even_by_retransmit() {
        let packet = Packetizer::new(
            GOOD,
            GENERATION,
            FrameId {
                pts_us: 5,
                ordinal: 1,
            },
            Codec::Avc,
            true,
            47,
        )
        .unwrap();
        let mut receive = Reassembler::new(GENERATION);
        let first = packet.at(0).unwrap();
        assert!(receive
            .push(Fragment::parse(&first).unwrap(), 10, 20)
            .unwrap()
            .is_none());
        let old = packet.at(1).unwrap();
        assert!(receive
            .push(Fragment::parse(&old).unwrap(), 20, 20)
            .unwrap()
            .is_none());
        assert_eq!(receive.reserved_bytes(), 0);
        assert!(!may_repair(5, 20, Some(14), 1));
        assert!(!may_repair(5, 20, None, 1));
        assert!(may_repair(5, 20, Some(13), 1));
    }

    #[test]
    fn hints_cannot_replace_required_codec_headers() {
        assert!(!has_independent_access_unit(
            Codec::Avc,
            &[0, 0, 1, 0x65, 10]
        ));
        assert!(has_independent_access_unit(Codec::Avc, GOOD));
        assert!(!has_independent_access_unit(
            Codec::Hevc,
            &[0, 0, 1, 66, 1, 9, 0, 0, 1, 68, 1, 9, 0, 0, 1, 38, 1, 9]
        ));
    }
    fn scv2(ordinal: u32, pts_us: u64, payload: &[u8], key: bool, proof: [u8; 16]) -> CompleteUnit {
        let id = FrameId { ordinal, pts_us };
        let mut bytes = Vec::with_capacity(SCV2_HEAD + payload.len());
        bytes.extend_from_slice(b"SCV2");
        bytes.extend_from_slice(&(payload.len() as u32).to_be_bytes());
        bytes.extend_from_slice(&pts_us.to_be_bytes());
        bytes.push(u8::from(key));
        bytes.extend_from_slice(&proof);
        bytes.extend_from_slice(payload);
        CompleteUnit {
            id,
            bytes,
            codec: Codec::Avc,
            independent_hint: key,
        }
    }

    #[test]
    fn recovery_requires_configuration_with_independent_picture_after_a_lost_reference() {
        let mut receiver = ScopedInbound::new(GENERATION, Codec::Avc);
        assert_eq!(
            receiver.approve_picture(&mut scv2(1, 1, GOOD, true, [0; 16])),
            Ok(Access::Independent)
        );
        let delta = [0, 0, 1, 0x61, 9];
        assert_eq!(
            receiver.approve_picture(&mut scv2(3, 3, &delta, false, [0; 16])),
            Ok(Access::HoldForEarlier)
        );
        receiver.mark_missing_reference(2);
        assert_eq!(
            receiver.approve_picture(&mut scv2(3, 3, &delta, false, [0; 16])),
            Ok(Access::AwaitIndependent)
        );
        assert_eq!(
            receiver.approve_picture(&mut scv2(4, 4, &[0, 0, 1, 0x65, 10], true, [0; 16])),
            Ok(Access::AwaitIndependent)
        );
        assert_eq!(
            receiver.approve_picture(&mut scv2(5, 5, GOOD, true, [0; 16])),
            Ok(Access::Independent)
        );
        assert_eq!(
            receiver.approve_picture(&mut scv2(6, 6, &delta, false, [0; 16])),
            Ok(Access::Dependent)
        );
    }

    #[test]
    fn unreliable_payload_never_grants_proof_and_retiring_discards_old_token() {
        let mut full = scv2(1, 7, GOOD, true, [77; 16]);
        let (picture, proof) = split_unreliable_video(GENERATION, full.id, &full.bytes).unwrap();
        let mut fresh = ScopedInbound::new(GENERATION, Codec::Avc);
        assert_eq!(fresh.approve_picture(&mut full), Err(FrameError::BadHeader));
        assert!(picture[SCV2_PROOF_FROM..SCV2_HEAD].iter().all(|b| *b == 0));
        let exact = proof.unwrap();
        assert!(!fresh.on_reliable_proof(ReliableProofMarker {
            generation: FlowTag([2; 12]),
            ..exact
        }));
        assert!(fresh.on_reliable_proof(exact));
        assert!(!fresh.on_reliable_proof(exact));
        full.bytes = picture;
        assert_eq!(fresh.approve_picture(&mut full), Ok(Access::Independent));
        assert_eq!(&full.bytes[SCV2_PROOF_FROM..SCV2_HEAD], &[77; 16]);
        assert!(!fresh.on_reliable_proof(exact));
        fresh.retire();
        assert!(!fresh.on_reliable_proof(exact));
        let fragment = Packetizer::new(
            GOOD,
            GENERATION,
            FrameId {
                ordinal: 2,
                pts_us: 8,
            },
            Codec::Avc,
            true,
            60,
        )
        .unwrap()
        .at(0)
        .unwrap();
        assert_eq!(fresh.on_video(&fragment, 10, 20), Ok(None));
    }

    #[test]
    fn validates_generation_size_duplicate_mapping_and_bounded_memory() {
        let mut host = Reassembler::new(GENERATION);
        let expected = Packetizer::new(
            GOOD,
            GENERATION,
            FrameId {
                ordinal: 1,
                pts_us: 1,
            },
            Codec::Avc,
            true,
            48,
        )
        .unwrap();
        let full = expected.at(0).unwrap();
        let foreign = Packetizer::new(
            GOOD,
            FlowTag([2; 12]),
            FrameId {
                ordinal: 1,
                pts_us: 1,
            },
            Codec::Avc,
            true,
            48,
        )
        .unwrap()
        .at(0)
        .unwrap();
        assert!(matches!(
            host.push(Fragment::parse(&foreign).unwrap(), 1, 100),
            Err(FrameError::WrongGeneration)
        ));
        assert_eq!(host.reserved_bytes(), 0);
        assert!(host
            .push(Fragment::parse(&full).unwrap(), 2, 100)
            .unwrap()
            .is_none());
        assert!(host
            .push(Fragment::parse(&full).unwrap(), 3, 100)
            .unwrap()
            .is_none());
        let mut changed = full.clone();
        changed[HEADER] ^= 1;
        assert_eq!(
            host.push(Fragment::parse(&changed).unwrap(), 3, 100),
            Err(FrameError::ConflictingDuplicate)
        );
        let mut too_big = full.clone();
        too_big[24..28].copy_from_slice(&((MAX_UNIT + 1) as u32).to_be_bytes());
        assert!(matches!(
            Fragment::parse(&too_big),
            Err(FrameError::TooLarge)
        ));
        assert!(host
            .push(Fragment::parse(&full).unwrap(), 4, 100)
            .unwrap()
            .is_none());
        let mut pts_conflict = full.clone();
        pts_conflict[16..24].copy_from_slice(&2u64.to_be_bytes());
        assert_eq!(
            host.push(Fragment::parse(&pts_conflict).unwrap(), 4, 100),
            Err(FrameError::ConflictingDescriptor)
        );
        let large = vec![0u8; MAX_UNIT];
        for ordinal in 2..30 {
            let p = Packetizer::new(
                &large,
                GENERATION,
                FrameId {
                    ordinal,
                    pts_us: ordinal as u64,
                },
                Codec::Avc,
                false,
                1200,
            )
            .unwrap()
            .at(0)
            .unwrap();
            assert!(host
                .push(Fragment::parse(&p).unwrap(), 5, 100)
                .unwrap()
                .is_none());
            assert!(host.reserved_bytes() <= MAX_REASSEMBLY_BYTES);
        }
        host.expire(100);
        assert_eq!(host.reserved_bytes(), 0);
        assert_eq!(
            select_carrier(false, 1, 1, Some(1200)),
            SelectedCarrier::ReliableScv2
        );
        assert_eq!(
            select_carrier(true, 1, 0, Some(1200)),
            SelectedCarrier::ReliableScv2
        );
        assert_eq!(
            select_carrier(true, 1, 1, None),
            SelectedCarrier::ReliableScv2
        );
        assert_eq!(
            select_carrier(true, 1, 1, Some(1200)),
            SelectedCarrier::DeadlineDatagramsV1
        );
    }
    #[test]
    fn deadlines_gate_sender_and_unhelpful_protection() {
        let mut schedule = DeadlinePacer::new(8_000_000, 10000).unwrap();
        assert_eq!(
            schedule.reserve(0, 1000, 1001),
            Some(SendSlot {
                start_us: 0,
                finish_us: 1000
            })
        );
        assert_eq!(schedule.reserve(1, 1000, 2000), None);
        assert_eq!(
            schedule.reserve(1, 1000, 2001),
            Some(SendSlot {
                start_us: 1000,
                finish_us: 2000
            })
        );
        schedule.discard_local_reservations(9);
        assert_eq!(
            schedule.reserve(9, 1000, 1100),
            Some(SendSlot {
                start_us: 9,
                finish_us: 1009
            })
        );
        assert_eq!(fec_parity_budget(false, true, 10, 50, 20, 500, 100, 2), 0);
        assert_eq!(fec_parity_budget(true, false, 10, 50, 20, 500, 100, 2), 0);
        assert_eq!(fec_parity_budget(true, true, 10, 30, 20, 500, 100, 2), 0);
        assert_eq!(fec_parity_budget(true, true, 10, 31, 20, 150, 100, 2), 1);
    }
}
