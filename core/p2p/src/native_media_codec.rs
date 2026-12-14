//! Bounded test for exact parameter dependencies in an independently-decodable
//! Annex-B AVC or HEVC access unit. This is not a successful decode or paint
//! receipt. The owning transport pins codec to trusted open metadata.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Codec {
    Avc = 0,
    Hevc = 1,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum IndependentAccessUnit<'a> {
    Avc {
        sps: &'a [u8],
        pps: &'a [u8],
    },
    Hevc {
        vps: &'a [u8],
        sps: &'a [u8],
        pps: &'a [u8],
    },
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct AvcParameterSets<'a> {
    /// NAL without the Annex-B start code.
    pub sps_nal: &'a [u8],
    pub pps_nal: &'a [u8],
    pub coded_width: u32,
    pub coded_height: u32,
    pub visible_width: u32,
    pub visible_height: u32,
}

const MAX_PREFIX: usize = 256;
const MAX_NALS: usize = 256;
const MAX_BYTES: usize = 2 * 1024 * 1024;

struct Bits {
    prefix: [u8; MAX_PREFIX],
    filled: usize,
    used: usize,
}
impl Bits {
    fn rbsp(nal: &[u8]) -> Option<Self> {
        let mut bits = Self {
            prefix: [0; MAX_PREFIX],
            filled: 0,
            used: 0,
        };
        let mut zero = 0;
        for (index, &byte) in nal.iter().enumerate() {
            if zero >= 2 && byte == 3 {
                if nal.get(index + 1).is_none_or(|v| *v > 3) {
                    return None;
                }
                zero = 0;
                continue;
            }
            if bits.filled == MAX_PREFIX {
                break;
            }
            bits.prefix[bits.filled] = byte;
            bits.filled += 1;
            zero = if byte == 0 { zero + 1 } else { 0 };
        }
        Some(bits)
    }

    fn next(&mut self) -> Option<bool> {
        let bit = self
            .prefix
            .get(self.used / 8)
            .filter(|_| self.used / 8 < self.filled)?
            & (0x80 >> (self.used % 8));
        self.used += 1;
        Some(bit != 0)
    }

    fn count(&mut self, n: usize) -> Option<u32> {
        if n > 32 {
            return None;
        }
        let mut k = 0;
        for _ in 0..n {
            k = (k << 1) | u32::from(self.next()?);
        }
        Some(k)
    }

    fn skip(&mut self, n: usize) -> Option<()> {
        let next = self.used.checked_add(n)?;
        if next > self.filled * 8 {
            return None;
        }
        self.used = next;
        Some(())
    }

    fn se(&mut self) -> Option<i32> {
        let val = self.ue()?;
        let mag = val.div_ceil(2) as i32;
        Some(if val % 2 == 0 { -mag } else { mag })
    }
    fn ue(&mut self) -> Option<usize> {
        let mut zeros = 0;
        while !self.next()? {
            zeros += 1;
            if zeros > 24 {
                return None;
            }
        }
        let low = self.count(zeros)? as usize;
        Some((1usize << zeros) - 1 + low)
    }
}

fn prefix_at(bytes: &[u8], from: usize) -> Option<(usize, usize)> {
    for i in from..bytes.len().saturating_sub(2) {
        if bytes[i..].starts_with(&[0, 0, 0, 1]) {
            return Some((i, 4));
        }
        if bytes[i..].starts_with(&[0, 0, 1]) {
            return Some((i, 3));
        }
    }
    None
}

fn hevc_sps_id(bits: &mut Bits) -> Option<(usize, usize)> {
    let vps = bits.count(4)? as usize;
    let sub_layers = bits.count(3)? as usize;
    if sub_layers > 6 {
        return None;
    }
    bits.skip(1 + 96)?; // temporal nesting, general profile_tier_level.
    let mut profile = [false; 7];
    let mut level = [false; 7];
    for i in 0..sub_layers {
        profile[i] = bits.next()?;
        level[i] = bits.next()?;
    }
    if sub_layers > 0 {
        for _ in sub_layers..8 {
            if bits.count(2)? != 0 {
                return None;
            }
        }
    }
    for i in 0..sub_layers {
        if profile[i] {
            bits.skip(88)?;
        }
        if level[i] {
            bits.skip(8)?;
        }
    }
    let sps = bits.ue()?;
    if sps >= 16 {
        return None;
    }
    Some((sps, vps))
}

pub fn inspect_independent_access_unit(
    codec: Codec,
    bytes: &[u8],
) -> Option<IndependentAccessUnit<'_>> {
    if bytes.is_empty() || bytes.len() > MAX_BYTES {
        return None;
    }
    let (start, width) = prefix_at(bytes, 0)?;
    if bytes[..start].iter().any(|&b| b != 0) {
        return None;
    }
    let mut after = start + width;
    let mut total = 0;
    let mut avc_sps: [Option<&[u8]>; 32] = [None; 32];
    let mut avc_pps: [Option<(usize, &[u8])>; 256] = [None; 256];
    let mut hevc_vps: [Option<&[u8]>; 16] = [None; 16];
    let mut hevc_sps: [Option<(usize, &[u8])>; 16] = [None; 16];
    let mut hevc_pps: [Option<(usize, &[u8])>; 64] = [None; 64];
    let mut first_picture_pps = None;
    let mut matched = None;
    loop {
        let next = prefix_at(bytes, after);
        let end = next.map_or(bytes.len(), |p| p.0);
        let nal = &bytes[after..end];
        total += 1;
        if nal.is_empty() || total > MAX_NALS {
            return None;
        }
        let lead = nal[0];
        if lead & 0x80 != 0 {
            return None;
        }
        match codec {
            Codec::Avc => {
                match lead & 0x1f {
                    7 => {
                        if first_picture_pps.is_some() {
                            return None;
                        }
                        let mut bits = Bits::rbsp(&nal[1..])?;
                        bits.skip(24)?; // profile, constraints, level.
                        if avc_sps.get_mut(bits.ue()?)?.replace(nal).is_some() {
                            return None;
                        }
                    }
                    8 => {
                        if first_picture_pps.is_some() {
                            return None;
                        }
                        let mut bits = Bits::rbsp(&nal[1..])?;
                        let pps = bits.ue()?;
                        let sps = bits.ue()?;
                        if sps >= avc_sps.len() {
                            return None;
                        }
                        if avc_pps.get_mut(pps)?.replace((sps, nal)).is_some() {
                            return None;
                        }
                    }
                    5 => {
                        let mut bits = Bits::rbsp(&nal[1..])?;
                        let first_mb = bits.ue()?;
                        let kind = bits.ue()?;
                        let pps = bits.ue()?;
                        if kind != 2 && kind != 7 {
                            return None;
                        }
                        let (sps_id, pps_nal) = avc_pps.get(pps)?.as_ref().copied()?;
                        let sps_nal = avc_sps[sps_id]?;
                        match first_picture_pps {
                            None if first_mb == 0 => {
                                first_picture_pps = Some(pps);
                                matched = Some(IndependentAccessUnit::Avc {
                                    sps: sps_nal,
                                    pps: pps_nal,
                                });
                            }
                            Some(old) if first_mb != 0 && old == pps => {}
                            _ => return None,
                        }
                    }
                    1..=4 | 19..=21 => return None, // unsupported picture/split layer, not an IDR.
                    _ => {}
                }
            }
            Codec::Hevc => {
                let second = *nal.get(1)?;
                if lead & 1 != 0 || second >> 3 != 0 || second & 7 == 0 {
                    return None;
                } // single layer, valid temporal id.
                match (lead >> 1) & 0x3f {
                    32 => {
                        if first_picture_pps.is_some() {
                            return None;
                        }
                        let mut bits = Bits::rbsp(&nal[2..])?;
                        if hevc_vps[bits.count(4)? as usize].replace(nal).is_some() {
                            return None;
                        }
                    }
                    33 => {
                        if first_picture_pps.is_some() {
                            return None;
                        }
                        let (sps, vps) = hevc_sps_id(&mut Bits::rbsp(&nal[2..])?)?;
                        if hevc_sps[sps].replace((vps, nal)).is_some() {
                            return None;
                        }
                    }
                    34 => {
                        if first_picture_pps.is_some() {
                            return None;
                        }
                        let mut bits = Bits::rbsp(&nal[2..])?;
                        let pps = bits.ue()?;
                        let sps = bits.ue()?;
                        if sps >= hevc_sps.len() {
                            return None;
                        }
                        if hevc_pps.get_mut(pps)?.replace((sps, nal)).is_some() {
                            return None;
                        }
                    }
                    19 | 20 => {
                        let mut bits = Bits::rbsp(&nal[2..])?;
                        let first = bits.next()?;
                        bits.skip(1)?; // no_output_of_prior_pics flag (IRAP).
                        let pps = bits.ue()?;
                        let (sps_id, pps_nal) = hevc_pps.get(pps)?.as_ref().copied()?;
                        let (vps_id, sps_nal) = hevc_sps[sps_id]?;
                        let vps_nal = hevc_vps[vps_id]?;
                        match first_picture_pps {
                            None if first => {
                                first_picture_pps = Some(pps);
                                matched = Some(IndependentAccessUnit::Hevc {
                                    vps: vps_nal,
                                    sps: sps_nal,
                                    pps: pps_nal,
                                });
                            }
                            Some(old) if !first && old == pps => {}
                            _ => return None,
                        }
                    }
                    0..=31 => return None, // includes CRA/BLA; require IDR.
                    _ => {}
                }
            }
        }
        match next {
            Some((at, width)) => after = at + width,
            None => break,
        }
    }
    matched
}

pub fn has_independent_access_unit(codec: Codec, bytes: &[u8]) -> bool {
    inspect_independent_access_unit(codec, bytes).is_some()
}

fn avc_dimensions(sps: &[u8]) -> Option<(u32, u32, u32, u32)> {
    let mut r = Bits::rbsp(sps.get(1..)?)?;
    let profile = r.count(8)?;
    r.skip(16)?;
    r.ue()?;
    let mut chroma = 1;
    if matches!(
        profile,
        44 | 83 | 86 | 100 | 110 | 118 | 122 | 128 | 134 | 135 | 138 | 139 | 144 | 244
    ) {
        chroma = r.ue()?;
        if chroma > 3 {
            return None;
        }
        let separate = chroma == 3 && r.next()?;
        if r.ue()? > 6 || r.ue()? > 6 {
            return None;
        }
        r.skip(1)?;
        if r.next()? {
            for i in 0..if chroma == 3 { 12 } else { 8 } {
                if r.next()? {
                    let mut last = 8;
                    let mut next = 8;
                    for _ in 0..if i < 6 { 16 } else { 64 } {
                        if next != 0 {
                            next = (last + r.se()?).rem_euclid(256);
                        }
                        if next != 0 {
                            last = next;
                        }
                    }
                }
            }
        }
        if separate {
            chroma = 0;
        }
    }
    if r.ue()? > 12 {
        return None;
    }
    match r.ue()? {
        0 => {
            if r.ue()? > 12 {
                return None;
            }
        }
        1 => {
            r.skip(1)?;
            r.se()?;
            r.se()?;
            let n = r.ue()?;
            if n > 255 {
                return None;
            }
            for _ in 0..n {
                r.se()?;
            }
        }
        2 => {}
        _ => return None,
    }
    r.ue()?;
    r.skip(1)?;
    let cols = r.ue()?.checked_add(1)?;
    let rows = r.ue()?.checked_add(1)?;
    let frame_only = r.next()?;
    let factor = if frame_only { 1 } else { 2 };
    if !frame_only {
        r.skip(1)?;
    }
    r.skip(1)?;
    let coded_width = cols.checked_mul(16)?;
    let coded_height = rows.checked_mul(16 * factor)?;
    if coded_width > 16384 || coded_height > 16384 {
        return None;
    }
    let (sx, sy) = match chroma {
        1 => (2, 2),
        2 => (2, 1),
        _ => (1, 1),
    };
    let (left, right, top, bottom) = if r.next()? {
        (r.ue()?, r.ue()?, r.ue()?, r.ue()?)
    } else {
        (0, 0, 0, 0)
    };
    let visible_width = coded_width.checked_sub(left.checked_add(right)?.checked_mul(sx)?)?;
    let visible_height =
        coded_height.checked_sub(top.checked_add(bottom)?.checked_mul(sy * factor)?)?;
    if visible_width == 0 || visible_height == 0 {
        return None;
    }
    Some((
        coded_width as u32,
        coded_height as u32,
        visible_width as u32,
        visible_height as u32,
    ))
}

/// Active PPS/SPS exactly selected by the AU's first IDR slice. The raw NAL
/// bytes carry no start code. MediaCodec may need that prefix reconstructed.
pub fn avc_parameter_sets(annex_b: &[u8]) -> Option<AvcParameterSets<'_>> {
    let IndependentAccessUnit::Avc { sps, pps } =
        inspect_independent_access_unit(Codec::Avc, annex_b)?
    else {
        return None;
    };
    let (coded_width, coded_height, visible_width, visible_height) = avc_dimensions(sps)?;
    Some(AvcParameterSets {
        sps_nal: sps,
        pps_nal: pps,
        coded_width,
        coded_height,
        visible_width,
        visible_height,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn avc_config_must_link_the_actual_first_i_slice() {
        let good = [
            0, 0, 1, 0x67, 0x42, 0x20, 0x1e, 0x80, 0, 0, 1, 0x68, 0xc0, 0, 0, 1, 0x65, 0xb8,
        ];
        assert!(has_independent_access_unit(Codec::Avc, &good));
        let mut wrong_pps = good;
        wrong_pps[17] = 0xb4; // PPS id 1 in the slice; only PPS 0 exists.
        assert!(!has_independent_access_unit(Codec::Avc, &wrong_pps));
        let mut delta = good.to_vec();
        delta.extend_from_slice(&[0, 0, 1, 0x61, 0xb8]);
        assert!(!has_independent_access_unit(Codec::Avc, &delta));
        let mut misleading = good.to_vec();
        misleading.extend_from_slice(&[0, 0, 1, 0x68, 0xc0]);
        assert!(!has_independent_access_unit(Codec::Avc, &misleading));
    }
}
