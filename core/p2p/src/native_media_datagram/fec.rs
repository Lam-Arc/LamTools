//! Small systematic two-parity Reed-Solomon stripes for opt-in frame shards.
//! This module never carries a media grant/receipt and does not transmit.
const MAX_SHARDS: usize = 8;
const MAX_BYTES: usize = 2048;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum FecError {
    Bounds,
    MissingParity,
    NotRecoverable,
}

fn mul(mut a: u8, mut b: u8) -> u8 {
    let mut value = 0u8;
    while b != 0 {
        if b & 1 != 0 {
            value ^= a;
        }
        let reduce = a & 0x80 != 0;
        a <<= 1;
        if reduce {
            a ^= 0x1d;
        } // GF(256), primitive polynomial x^8+x^4+x^3+x^2+1.
        b >>= 1;
    }
    value
}

fn recip(mut base: u8) -> u8 {
    debug_assert_ne!(base, 0);
    let mut exponent = 254u8;
    let mut out = 1;
    while exponent != 0 {
        if exponent & 1 != 0 {
            out = mul(out, base);
        }
        base = mul(base, base);
        exponent >>= 1;
    }
    out
}

fn coeff(row: usize, index: usize) -> u8 {
    if row == 0 {
        1
    } else {
        (index + 1) as u8
    }
}

fn bounds(k: usize, bytes: usize) -> Result<(), FecError> {
    if (2..=MAX_SHARDS).contains(&k) && (1..=MAX_BYTES).contains(&bytes) {
        Ok(())
    } else {
        Err(FecError::Bounds)
    }
}

/// Data shards are of a predetermined, equal width; packetizer pads the last
/// shard and sends the true AU size as authenticated media metadata.
pub fn encode(data: &[&[u8]], parity_count: usize) -> Result<Vec<Vec<u8>>, FecError> {
    let width = data.first().map_or(0, |x| x.len());
    bounds(data.len(), width)?;
    if parity_count > 2 || data.iter().any(|x| x.len() != width) {
        return Err(FecError::Bounds);
    }
    let mut parity = vec![vec![0; width]; parity_count];
    for (row, out) in parity.iter_mut().enumerate() {
        for (index, shard) in data.iter().enumerate() {
            let c = coeff(row, index);
            for (value, &byte) in out.iter_mut().zip(*shard) {
                *value ^= mul(c, byte);
            }
        }
    }
    Ok(parity)
}

/// Returns corrected shards with their original data indices. Any two rows
/// form an invertible erasure system because the second-row coefficients are
/// different and nonzero. No integrity or peer authorization is provided;
/// the owning QUIC media association already authenticates transport data.
pub fn recover(
    data: &[Option<&[u8]>],
    parity: [Option<&[u8]>; 2],
) -> Result<Vec<(usize, Vec<u8>)>, FecError> {
    let Some(width) = data
        .iter()
        .flatten()
        .next()
        .map(|x| x.len())
        .or_else(|| parity.iter().flatten().next().map(|x| x.len()))
    else {
        return Err(FecError::Bounds);
    };
    bounds(data.len(), width)?;
    if data
        .iter()
        .flatten()
        .chain(parity.iter().flatten())
        .any(|s| s.len() != width)
    {
        return Err(FecError::Bounds);
    }
    let missing: Vec<usize> = data
        .iter()
        .enumerate()
        .filter_map(|(i, s)| s.is_none().then_some(i))
        .collect();
    if missing.is_empty() {
        return Ok(Vec::new());
    }
    if missing.len() > 2 {
        return Err(FecError::NotRecoverable);
    }
    let mut residual: [Option<Vec<u8>>; 2] = [None, None];
    for (row, input) in parity.iter().enumerate() {
        let Some(input) = input else {
            continue;
        };
        let mut remain = input.to_vec();
        for (i, shard) in data.iter().enumerate() {
            let Some(shard) = shard else {
                continue;
            };
            let c = coeff(row, i);
            for (target, &value) in remain.iter_mut().zip(*shard) {
                *target ^= mul(c, value);
            }
        }
        residual[row] = Some(remain);
    }
    if let [i] = missing.as_slice() {
        let (row, remaining) = residual
            .into_iter()
            .enumerate()
            .find_map(|(r, v)| v.map(|v| (r, v)))
            .ok_or(FecError::MissingParity)?;
        let divisor = recip(coeff(row, *i));
        return Ok(vec![(
            *i,
            remaining.into_iter().map(|x| mul(x, divisor)).collect(),
        )]);
    }
    let [Some(p0), Some(p1)] = residual else {
        return Err(FecError::MissingParity);
    };
    let a = missing[0];
    let b = missing[1];
    let ca = coeff(1, a);
    let cb = coeff(1, b);
    let divisor = recip(ca ^ cb);
    let recovered_a: Vec<u8> = p0
        .iter()
        .zip(&p1)
        .map(|(&sum, &weighted)| mul(weighted ^ mul(cb, sum), divisor))
        .collect();
    let recovered_b: Vec<u8> = p0
        .iter()
        .zip(&recovered_a)
        .map(|(&sum, &known)| sum ^ known)
        .collect();
    Ok(vec![(a, recovered_a), (b, recovered_b)])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn recovers_two_erased_shards_in_every_pair_and_single_from_second_parity() {
        let data: Vec<Vec<u8>> = (0..8)
            .map(|n| (0..173).map(|x| ((x * 17 + n * 37) % 256) as u8).collect())
            .collect();
        let refs: Vec<&[u8]> = data.iter().map(Vec::as_slice).collect();
        let parity = encode(&refs, 2).unwrap();
        for a in 0..data.len() {
            let mut parts: Vec<Option<&[u8]>> = refs.iter().map(|s| Some(*s)).collect();
            parts[a] = None;
            assert_eq!(
                recover(&parts, [None, Some(&parity[1])]).unwrap(),
                vec![(a, data[a].clone())]
            );
            for b in a + 1..data.len() {
                parts[b] = None;
                assert_eq!(
                    recover(&parts, [Some(&parity[0]), Some(&parity[1])]).unwrap(),
                    vec![(a, data[a].clone()), (b, data[b].clone())]
                );
                parts[b] = Some(&data[b]);
            }
        }
    }

    #[test]
    fn uninteresting_or_unbounded_repairs_are_rejected() {
        assert_eq!(encode(&[&[1, 2, 3], &[9]], 2), Err(FecError::Bounds));
        assert_eq!(
            recover(&[None, None, None, Some(&[7])], [Some(&[1]), Some(&[2])]),
            Err(FecError::NotRecoverable)
        );
        assert_eq!(
            recover(&[None, None, Some(&[7])], [Some(&[1]), None]),
            Err(FecError::MissingParity)
        );
    }
}
