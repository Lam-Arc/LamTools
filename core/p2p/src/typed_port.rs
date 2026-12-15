//! Private password-card wire; nowhere in HTTP, normal invoke, stdout, or scripts.
//! Peer/foreground/owner attestations belong to the caller and are never parsed
//! as self-asserted bytes. A packet confers no authority by itself.
use std::time::{Duration, Instant};
pub const LEN: usize = 32;
const MAGIC: [u8; 4] = *b"SCP1";
const HEARTBEAT: Duration = Duration::from_millis(750);
const VIEW_LIMIT: Duration = Duration::from_secs(15);
const EDIT_LIMIT: Duration = Duration::from_secs(90);
const SAVE_LIMIT: Duration = Duration::from_secs(15);
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Op {
    View = 0x11,
    Edit = 0x12,
    Beat = 0x13,
    Paint = 0x14,
    Commit = 0x15,
    Cancel = 0x16,
    Pending = 0x31,
    PresentValue = 0x32,
    Editing = 0x33,
    Visible = 0x34,
    Saving = 0x35,
    Saved = 0x36,
    Canceled = 0x37,
    Unavailable = 0x38,
    Rejected = 0x39,
    Unknown = 0x3a,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Direction {
    ShellToOwner,
    OwnerToShell,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Invalid {
    Framing,
    Operation,
    Direction,
    Identity,
    Payload,
    State,
    Expired,
}
impl Op {
    pub fn parse(byte: u8) -> Option<Self> {
        use Op::*;
        Some(match byte {
            0x11 => View,
            0x12 => Edit,
            0x13 => Beat,
            0x14 => Paint,
            0x15 => Commit,
            0x16 => Cancel,
            0x31 => Pending,
            0x32 => PresentValue,
            0x33 => Editing,
            0x34 => Visible,
            0x35 => Saving,
            0x36 => Saved,
            0x37 => Canceled,
            0x38 => Unavailable,
            0x39 => Rejected,
            0x3a => Unknown,
            _ => return None,
        })
    }
    fn direction(self) -> Direction {
        if (self as u8) < 0x30 {
            Direction::ShellToOwner
        } else {
            Direction::OwnerToShell
        }
    }
    fn carries_value(self) -> bool {
        matches!(self, Self::Commit | Self::PresentValue)
    }
}
// Intentionally no Clone, Debug, or serialization trait.
pub struct Packet {
    bytes: [u8; LEN],
    op: Op,
    request: u64,
    generation: u64,
}
pub struct WipeOnDrop(pub [u8; LEN]);
impl Drop for WipeOnDrop {
    fn drop(&mut self) {
        wipe(&mut self.0);
    }
}
fn wipe(bytes: &mut [u8]) {
    for b in bytes {
        // SAFETY: b is uniquely borrowed and live for this one write.
        unsafe {
            std::ptr::write_volatile(b, 0);
        }
    }
    std::sync::atomic::compiler_fence(std::sync::atomic::Ordering::SeqCst);
}
impl Drop for Packet {
    fn drop(&mut self) {
        wipe(&mut self.bytes);
    }
}
impl Packet {
    pub fn parse(src: WipeOnDrop, direction: Direction) -> Result<Self, Invalid> {
        use Invalid::*;
        let b = &src.0;
        if b[0..4] != MAGIC || b[5..8] != [0; 3] || b[30..32] != [0; 2] {
            return Err(Framing);
        }
        let op = Op::parse(b[4]).ok_or(Operation)?;
        if op.direction() != direction {
            return Err(Direction);
        }
        let request = u64::from_le_bytes(b[8..16].try_into().map_err(|_| Framing)?);
        let generation = u64::from_le_bytes(b[16..24].try_into().map_err(|_| Framing)?);
        if request == 0 || generation == 0 {
            return Err(Identity);
        }
        let value = &b[24..30];
        let format_pass = match op {
            Op::Commit => value
                .iter()
                .all(|c| c.is_ascii_uppercase() || c.is_ascii_digit()),
            Op::PresentValue => value.iter().all(|c| c.is_ascii_alphanumeric()),
            _ => value == [0; 6],
        };
        if !format_pass {
            return Err(Payload);
        }
        Ok(Self {
            bytes: *b,
            op,
            request,
            generation,
        })
    }
    pub fn build(
        op: Op,
        request: u64,
        generation: u64,
        value: Option<&[u8; 6]>,
    ) -> Result<Self, Invalid> {
        if op.carries_value() != value.is_some() {
            return Err(Invalid::Payload);
        }
        let mut b = WipeOnDrop([0; LEN]);
        b.0[0..4].copy_from_slice(&MAGIC);
        b.0[4] = op as u8;
        b.0[8..16].copy_from_slice(&request.to_le_bytes());
        b.0[16..24].copy_from_slice(&generation.to_le_bytes());
        if let Some(v) = value {
            b.0[24..30].copy_from_slice(v);
        }
        Self::parse(b, op.direction())
    }
    pub fn as_bytes(&self) -> &[u8; LEN] {
        &self.bytes
    }
    pub fn op(&self) -> Op {
        self.op
    }
    pub fn request(&self) -> u64 {
        self.request
    }
    pub fn generation(&self) -> u64 {
        self.generation
    }
    pub fn consume_value_for_current_sink<T>(
        self,
        deliver: impl FnOnce(&[u8; 6]) -> T,
    ) -> Result<T, Invalid> {
        if !self.op.carries_value() {
            return Err(Invalid::Payload);
        }
        let value = self.bytes[24..30]
            .try_into()
            .map_err(|_| Invalid::Framing)?;
        Ok(deliver(value))
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Phase {
    Opening,
    WaitingForPaint,
    EditingWaitingForPaint,
    Visible,
    Editing,
    Saving,
}
#[derive(Clone, Copy)]
struct Active {
    request: u64,
    generation: u64,
    edit: bool,
    phase: Phase,
    opened: Instant,
    beat: Instant,
    submitted: Option<Instant>,
}
#[derive(Default)]
pub struct Lease {
    last: u64,
    active: Option<Active>,
}
impl Lease {
    pub fn start(
        &mut self,
        p: &Packet,
        owner_online: bool,
        known_generation: u64,
        now: Instant,
    ) -> Result<(), Invalid> {
        if !owner_online || known_generation != p.generation() || p.request() <= self.last {
            return Err(Invalid::Identity);
        }
        if self.active.is_some() || !matches!(p.op(), Op::View | Op::Edit) {
            return Err(Invalid::State);
        }
        self.last = p.request();
        self.active = Some(Active {
            request: p.request(),
            generation: p.generation(),
            edit: p.op() == Op::Edit,
            phase: Phase::Opening,
            opened: now,
            beat: now,
            submitted: None,
        });
        Ok(())
    }
    pub fn eligible(
        &self,
        p: &Packet,
        owner_online: bool,
        known_generation: u64,
        now: Instant,
    ) -> Result<(), Invalid> {
        let a = self.active.as_ref().ok_or(Invalid::State)?;
        if p.generation() != a.generation || p.request() != a.request {
            return Err(Invalid::Identity);
        }
        if a.phase == Phase::Saving {
            // Originating submission may cause the official SDK to close and
            // reopen its login. Only the same old receipt can cross that gap.
            if !matches!(
                p.op(),
                Op::Beat
                    | Op::Cancel
                    | Op::Saving
                    | Op::Saved
                    | Op::Rejected
                    | Op::Unknown
                    | Op::Unavailable
            ) {
                return Err(Invalid::State);
            }
            if a.submitted
                .is_none_or(|t| now.saturating_duration_since(t) >= SAVE_LIMIT)
            {
                return Err(Invalid::Expired);
            }
            return Ok(());
        }
        if !owner_online || known_generation != a.generation {
            return Err(Invalid::Identity);
        }
        if now.saturating_duration_since(a.beat) >= HEARTBEAT
            || now.saturating_duration_since(a.opened)
                >= if a.edit { EDIT_LIMIT } else { VIEW_LIMIT }
        {
            return Err(Invalid::Expired);
        }
        Ok(())
    }
    pub fn advance(
        &mut self,
        p: &Packet,
        owner_online: bool,
        known_generation: u64,
        now: Instant,
    ) -> Result<Option<Phase>, Invalid> {
        self.eligible(p, owner_online, known_generation, now)?;
        let a = self.active.as_mut().ok_or(Invalid::State)?;
        use Op::*;
        use Phase::*;
        match (a.phase, p.op()) {
            (Opening, Pending) => {}
            (Opening, PresentValue) if !a.edit => {
                a.phase = WaitingForPaint;
            }
            (Opening, Op::Editing) if a.edit => {
                a.phase = Phase::EditingWaitingForPaint;
            }
            (EditingWaitingForPaint, Paint) => {
                a.phase = Phase::Editing;
            }
            (WaitingForPaint, Paint) => {
                a.phase = Phase::Visible;
            }
            (Phase::Visible | Phase::Editing, Op::Visible) => {}
            (Phase::Editing, Commit) => {
                a.phase = Phase::Saving;
                a.submitted = Some(now);
            }
            (Phase::Saving, Op::Saving) => {}
            (Phase::Saving, Saved | Rejected | Unknown) => {
                self.active = None;
                return Ok(None);
            }
            (Phase::Saving, Cancel | Unavailable) => {
                return Ok(Some(Phase::Saving));
            } // do not assert a submitted change rolled back
            (_, Beat) => a.beat = now,
            (_, Cancel | Canceled | Unavailable) => {
                self.active = None;
                return Ok(None);
            }
            _ => return Err(Invalid::State),
        }
        Ok(Some(a.phase))
    }
    pub fn drop_generation(&mut self) {
        self.active = None;
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    const G: u64 = 12;
    fn p(o: Op, id: u64) -> Packet {
        Packet::build(o, id, G, None).ok().unwrap()
    }
    #[test]
    fn accepts_one_exact_packet_shape() {
        let valid = p(Op::View, 1);
        assert_eq!(
            valid.as_bytes()[..8],
            [b'S', b'C', b'P', b'1', 0x11, 0, 0, 0]
        );
        for i in [0usize, 5, 7, 25, 31] {
            let mut wrong = WipeOnDrop(*valid.as_bytes());
            wrong.0[i] = 255;
            assert!(Packet::parse(wrong, Direction::ShellToOwner).is_err());
        }
        assert_eq!(
            Packet::parse(WipeOnDrop(*valid.as_bytes()), Direction::OwnerToShell).err(),
            Some(Invalid::Direction)
        );
        assert_eq!(
            Packet::build(Op::Edit, 0, G, None).err(),
            Some(Invalid::Identity)
        );
        assert_eq!(
            Packet::build(Op::Cancel, 1, 0, None).err(),
            Some(Invalid::Identity)
        );
    }
    #[test]
    fn only_two_operations_can_carry_the_six() {
        assert!(Packet::build(Op::PresentValue, 1, G, Some(b"deMO42")).is_ok());
        assert!(Packet::build(Op::Commit, 1, G, Some(b"DEMO42")).is_ok());
        assert!(Packet::build(Op::Commit, 1, G, Some(b"deMO42")).is_err());
        assert!(Packet::build(Op::PresentValue, 1, G, Some(b"DEMO4!")).is_err());
        for op in [
            Op::Pending,
            Op::View,
            Op::Edit,
            Op::Saving,
            Op::Saved,
            Op::Unknown,
        ] {
            assert!(Packet::build(op, 1, G, Some(b"DEMO42")).is_err());
            assert!(
                p(op, 1)
                    .consume_value_for_current_sink(|_| panic!())
                    .is_err()
            );
        }
    }
    #[test]
    fn view_waits_for_same_generation_and_paint() {
        let now = Instant::now();
        let mut owner = Lease::default();
        assert!(owner.start(&p(Op::View, 1), false, G, now).is_err());
        owner.start(&p(Op::View, 1), true, G, now).unwrap();
        assert!(owner.advance(&p(Op::Paint, 1), true, G, now).is_err());
        let shown = Packet::build(Op::PresentValue, 1, G, Some(b"DEMO42"))
            .ok()
            .unwrap();
        assert_eq!(
            owner.advance(&shown, true, G, now),
            Ok(Some(Phase::WaitingForPaint))
        );
        assert!(owner.advance(&shown, true, G, now).is_err());
        assert!(owner.advance(&p(Op::Paint, 1), true, G + 1, now).is_err());
        assert_eq!(
            owner.advance(&p(Op::Paint, 1), true, G, now),
            Ok(Some(Phase::Visible))
        );
        assert_eq!(owner.advance(&p(Op::Cancel, 1), true, G, now), Ok(None));
        assert!(owner.start(&p(Op::View, 1), true, G, now).is_err());
    }
    #[test]
    fn edit_starts_empty_and_submits_at_most_once() {
        let now = Instant::now();
        let mut owner = Lease::default();
        owner.start(&p(Op::Edit, 1), true, G, now).unwrap();
        let submitted = Packet::build(Op::Commit, 1, G, Some(b"DEMO42"))
            .ok()
            .unwrap();
        assert!(owner.advance(&submitted, true, G, now).is_err());
        owner.advance(&p(Op::Editing, 1), true, G, now).unwrap();
        assert!(owner.advance(&submitted, true, G, now).is_err());
        owner.advance(&p(Op::Paint, 1), true, G, now).unwrap();
        assert_eq!(
            owner.advance(&submitted, true, G, now),
            Ok(Some(Phase::Saving))
        );
        assert!(owner.advance(&submitted, true, G, now).is_err());
        assert_eq!(
            owner.advance(&p(Op::Cancel, 1), true, G, now),
            Ok(Some(Phase::Saving))
        );
        assert_eq!(
            owner.advance(&p(Op::Beat, 1), false, G + 1, now),
            Ok(Some(Phase::Saving))
        );
        assert_eq!(
            owner.advance(&submitted, false, G + 1, now),
            Err(Invalid::State)
        );
        assert_eq!(owner.advance(&p(Op::Saved, 1), false, G + 1, now), Ok(None));
    }
    #[test]
    fn timeout_and_offline_fail_closed() {
        let now = Instant::now();
        let mut owner = Lease::default();
        owner.start(&p(Op::Edit, 4), true, G, now).unwrap();
        assert_eq!(
            owner.advance(&p(Op::Beat, 4), false, G, now),
            Err(Invalid::Identity)
        );
        assert_eq!(
            owner.advance(&p(Op::Beat, 4), true, G, now + HEARTBEAT),
            Err(Invalid::Expired)
        );
        owner.drop_generation();
        assert_eq!(
            owner.advance(&p(Op::Editing, 4), true, G, now),
            Err(Invalid::State)
        );
        assert!(owner.start(&p(Op::Edit, 4), true, G, now).is_err());
    }
}
