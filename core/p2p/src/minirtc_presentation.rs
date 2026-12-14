//! A bounded presentation receipt for the existing paired MiniRTC media connection.
//! Data is neither SDP nor data from the WebView. The SDK witness and an
//! outstanding Core grant are separate, required steps. This protocol is not a
//! visual attestation against a malicious device holding a valid pairing key.

use anyhow::{ensure, Context, Result};
use iroh::{
    endpoint::{Connection, RecvStream, SendStream},
    EndpointId,
};
use std::time::Duration;
use tokio::time::timeout;

use crate::native_media_wire::{MediaId, MEDIA_ALPN};

const MAGIC: [u8; 4] = *b"SRP1";
const DURABLE_MAGIC: [u8; 4] = *b"SRP2";
const SCOPE_LEN: usize = 4 + 22 + 22;
const BIND_LEN: usize = SCOPE_LEN + 8;
const NONCE_LEN: usize = 16;
const CHALLENGE: u8 = 1;
const PRESENTED: u8 = 2;
const READY: u8 = 3;
const PRESENTATION: u8 = 4;
const RENEWED: u8 = 5;
const DURABLE_READY_LEN: usize = 1 + 22 + 1 + 22;
const MEDIA_TIMEOUT: Duration = Duration::from_secs(5);
const WINDOW_TIMEOUT: Duration = Duration::from_secs(15);

#[derive(Clone, Copy, PartialEq, Eq)]
pub struct PresentationNonce([u8; NONCE_LEN]);

impl PresentationNonce {
    pub fn new(value: [u8; NONCE_LEN]) -> Option<Self> {
        value.iter().any(|&b| b != 0).then_some(Self(value))
    }

    pub fn bytes(self) -> [u8; NONCE_LEN] {
        self.0
    }
}

pub struct LivePresentationScope {
    connection: Connection,
    peer: EndpointId,
    session: MediaId,
    generation: MediaId,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum PresentationMode {
    View,
    Control,
}

impl PresentationMode {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::View => "view",
            Self::Control => "control",
        }
    }
    fn wire(self) -> u8 {
        match self {
            Self::View => 0,
            Self::Control => 1,
        }
    }
    fn from_wire(value: u8) -> Result<Self> {
        match value {
            0 => Ok(Self::View),
            1 => Ok(Self::Control),
            _ => anyhow::bail!("Invalid RTC presentation mode"),
        }
    }
}

#[derive(Clone, Copy)]
pub struct PresentationBinding {
    pub surface_epoch: u64,
    /// None is the original one-shot SRP1 handshake.
    pub mode: Option<PresentationMode>,
}

pub struct PresentationApproval {
    pub view: Option<MediaId>,
    pub input: Option<MediaId>,
}

/// Owns the one SRP2 stream. Dropping it ends that witness lane, not a
/// replacement transport. Only the native media owner supplies fresh frames.
pub struct ContinuousPresentation {
    scope: LivePresentationScope,
    send: SendStream,
    recv: RecvStream,
    input: Option<MediaId>,
    sequence: u64,
}

impl ContinuousPresentation {
    pub fn generation(&self) -> &MediaId {
        &self.scope.generation
    }
    pub fn input_generation(&self) -> Option<&MediaId> {
        self.input.as_ref()
    }

    pub async fn renew(
        &mut self,
        sequence: u64,
        present_is_current: impl Fn() -> bool,
    ) -> Result<()> {
        ensure!(present_is_current(), "RTC current Surface ended");
        self.scope.require_live()?;
        let record = encode_sequence(PRESENTATION, sequence, self.sequence)?;
        timeout(MEDIA_TIMEOUT, async {
            self.send.write_all(&record).await?;
            let mut reply = [0; 9];
            self.recv.read_exact(&mut reply).await?;
            ensure!(
                decode_sequence(RENEWED, reply, self.sequence)? == sequence,
                "RTC renewal belongs to another frame"
            );
            self.scope.require_live()?;
            ensure!(present_is_current(), "RTC current Surface ended");
            self.sequence = sequence;
            Ok(())
        })
        .await
        .context("RTC presentation renewal timed out")?
    }
}

impl LivePresentationScope {
    /// Construct from the accepted current media connection, not an arbitrary
    /// new connection or peer/address copied out of the UI.
    pub fn from_selected(
        connection: Connection,
        peer: EndpointId,
        session: MediaId,
        generation: MediaId,
    ) -> Result<Self> {
        let scope = Self {
            connection,
            peer,
            session,
            generation,
        };
        scope.require_live()?;
        Ok(scope)
    }

    fn require_live(&self) -> Result<()> {
        ensure!(
            self.connection.alpn() == MEDIA_ALPN
                && self.connection.close_reason().is_none()
                && self.connection.remote_id() == self.peer,
            "RTC presentation media connection has ended"
        );
        Ok(())
    }

    fn bind(&self, epoch: u64) -> [u8; BIND_LEN] {
        encode_bind(&self.session, &self.generation, epoch)
    }

    /// Invoked by the media owner only after its own current actual Surface
    /// OnFrameRendered witness. The closure is never filled by a Tauri
    /// command or the web UI. Check again after awaits to avoid a retired epoch.
    pub async fn acknowledge_presented(
        self,
        epoch: u64,
        present_is_current: impl Fn() -> bool,
    ) -> Result<(MediaId, MediaId)> {
        self.require_live()?;
        ensure!(epoch != 0 && present_is_current(), "RTC presentation ended");
        timeout(MEDIA_TIMEOUT, async {
            let (mut send, mut recv) = self.connection.open_bi().await?;
            send.write_all(&self.bind(epoch)).await?;
            let mut challenge = [0; 1 + NONCE_LEN];
            recv.read_exact(&mut challenge).await?;
            let nonce = decode_nonce(CHALLENGE, challenge)?;
            self.require_live()?;
            ensure!(present_is_current(), "RTC presentation ended");
            send.write_all(&encode_nonce(PRESENTED, nonce)).await?;
            send.finish()?;
            let mut ready = [0; 1 + 22];
            recv.read_exact(&mut ready).await?;
            let control = decode_ready(&self.generation, ready)?;
            self.require_live()?;
            ensure!(present_is_current(), "RTC presentation ended");
            Ok((control, self.generation.clone()))
        })
        .await
        .context("RTC presentation receipt timed out")?
    }

    pub async fn acknowledge_continuous(
        self,
        epoch: u64,
        mode: PresentationMode,
        present_is_current: impl Fn() -> bool,
    ) -> Result<ContinuousPresentation> {
        self.require_live()?;
        ensure!(
            (1..=i64::MAX as u64).contains(&epoch) && present_is_current(),
            "RTC presentation ended"
        );
        timeout(MEDIA_TIMEOUT, async {
            let (mut send, mut recv) = self.connection.open_bi().await?;
            let mut begin = [0; BIND_LEN + 1];
            begin[..BIND_LEN].copy_from_slice(&self.bind(epoch));
            begin[..4].copy_from_slice(&DURABLE_MAGIC);
            begin[BIND_LEN] = mode.wire();
            send.write_all(&begin).await?;
            let mut challenge = [0; 1 + NONCE_LEN];
            recv.read_exact(&mut challenge).await?;
            let nonce = decode_nonce(CHALLENGE, challenge)?;
            self.require_live()?;
            ensure!(present_is_current(), "RTC presentation ended");
            send.write_all(&encode_nonce(PRESENTED, nonce)).await?;
            let mut ready = [0; DURABLE_READY_LEN];
            recv.read_exact(&mut ready).await?;
            let approval = decode_durable_ready(&self.generation, mode, ready)?;
            self.require_live()?;
            ensure!(present_is_current(), "RTC presentation ended");
            Ok(ContinuousPresentation {
                scope: self,
                send,
                recv,
                input: approval.input,
                sequence: 1,
            })
        })
        .await
        .context("RTC presentation receipt timed out")?
    }

    /// Accept exactly one typed receipt stream from this already-established
    /// connected peer and active generation. No retry/rebind or new authority.
    /// Broker supplies the current Core nonce only after the scoped prefix;
    /// only Core returns a new, independently scoped input token.
    pub async fn accept_once<Mint, Minted, Acknowledge, Acknowledged>(
        self,
        mint: Mint,
        acknowledge: Acknowledge,
    ) -> Result<()>
    where
        Mint: FnOnce(u64) -> Minted,
        Minted: std::future::Future<Output = Result<PresentationNonce>>,
        Acknowledge: FnOnce(u64, PresentationNonce) -> Acknowledged,
        Acknowledged: std::future::Future<Output = Result<MediaId>>,
    {
        self.accept_receipts(
            move |binding| async move {
                ensure!(
                    binding.mode.is_none(),
                    "Continuous RTC presentation is not selected"
                );
                mint(binding.surface_epoch).await
            },
            move |binding, nonce| async move {
                let input = acknowledge(binding.surface_epoch, nonce).await?;
                Ok(PresentationApproval {
                    view: None,
                    input: Some(input),
                })
            },
            |_, _| async { anyhow::bail!("Continuous RTC presentation is not selected") },
        )
        .await
    }

    /// One proof lane, optionally kept by an SRP2 viewer. Neither transport
    /// traffic nor a repeated proof may renew: ask Core only after a new
    /// ordered witness delivered by that same authenticated native viewer.
    pub async fn accept_receipts<Mint, Minted, Acknowledge, Acknowledged, Renew, Renewed>(
        self,
        mint: Mint,
        acknowledge: Acknowledge,
        mut renew: Renew,
    ) -> Result<()>
    where
        Mint: FnOnce(PresentationBinding) -> Minted,
        Minted: std::future::Future<Output = Result<PresentationNonce>>,
        Acknowledge: FnOnce(PresentationBinding, PresentationNonce) -> Acknowledged,
        Acknowledged: std::future::Future<Output = Result<PresentationApproval>>,
        Renew: FnMut(MediaId, u64) -> Renewed,
        Renewed: std::future::Future<Output = Result<()>>,
    {
        self.require_live()?;
        let (mut send, mut recv) = timeout(WINDOW_TIMEOUT, self.connection.accept_bi())
            .await
            .context("RTC first presentation not observed")??;
        let continual = timeout(MEDIA_TIMEOUT, async {
            let mut bind = [0; BIND_LEN];
            recv.read_exact(&mut bind).await?;
            let durable = bind[..4] == DURABLE_MAGIC;
            if durable {
                bind[..4].copy_from_slice(&MAGIC);
            }
            let surface_epoch = read_bind(&self.session, &self.generation, bind)?;
            let mode = if durable {
                let mut value = [0];
                recv.read_exact(&mut value).await?;
                Some(PresentationMode::from_wire(value[0])?)
            } else {
                None
            };
            let binding = PresentationBinding {
                surface_epoch,
                mode,
            };
            self.require_live()?;
            let proof = mint(binding).await?;
            send.write_all(&encode_nonce(CHALLENGE, proof)).await?;
            let mut event = [0; 1 + NONCE_LEN];
            recv.read_exact(&mut event).await?;
            let received = decode_nonce(PRESENTED, event)?;
            // Core compares the nonce against the current scoped, expiring
            // lease and consumes it under the grant/geometry lock.
            self.require_live()?;
            ensure!(received == proof, "RTC presentation challenge differs");
            let ready = acknowledge(binding, received).await?;
            self.require_live()?;
            if let Some(mode) = binding.mode {
                let record = encode_durable_ready(&self.generation, mode, &ready)?;
                send.write_all(&record).await?;
                Ok::<_, anyhow::Error>(ready.view)
            } else {
                ensure!(ready.view.is_none(), "Unexpected RTC legacy preview token");
                let input = ready.input.context("Missing RTC control approval")?;
                send.write_all(&encode_ready(&self.generation, &input)?)
                    .await?;
                send.finish()?;
                Ok(None)
            }
        })
        .await
        .context("RTC presentation approval timed out")??;
        let Some(view) = continual else {
            return Ok(());
        };
        let mut last = 1;
        loop {
            self.require_live()?;
            let mut word = [0; 9];
            timeout(WINDOW_TIMEOUT, recv.read_exact(&mut word))
                .await
                .context("RTC current Surface did not present again")??;
            let sequence = decode_sequence(PRESENTATION, word, last)?;
            self.require_live()?;
            timeout(MEDIA_TIMEOUT, async {
                renew(view.clone(), sequence).await?;
                self.require_live()?;
                send.write_all(&encode_sequence(RENEWED, sequence, last)?)
                    .await?;
                Ok::<_, anyhow::Error>(())
            })
            .await
            .context("RTC presentation renewal acknowledgement timed out")??;
            last = sequence;
        }
    }
}

fn encode_bind(session: &MediaId, generation: &MediaId, epoch: u64) -> [u8; BIND_LEN] {
    let mut out = [0; BIND_LEN];
    out[..4].copy_from_slice(&MAGIC);
    out[4..26].copy_from_slice(session.as_str().as_bytes());
    out[26..SCOPE_LEN].copy_from_slice(generation.as_str().as_bytes());
    out[SCOPE_LEN..].copy_from_slice(&epoch.to_be_bytes());
    out
}

fn read_bind(session: &MediaId, generation: &MediaId, record: [u8; BIND_LEN]) -> Result<u64> {
    let epoch = u64::from_be_bytes(record[SCOPE_LEN..].try_into()?);
    // Kotlin SurfaceHolder epochs are positive Android signed long values.
    ensure!(
        epoch != 0 && epoch <= i64::MAX as u64 && record == encode_bind(session, generation, epoch),
        "RTC presentation media scope changed"
    );
    Ok(epoch)
}

fn encode_nonce(kind: u8, nonce: PresentationNonce) -> [u8; 1 + NONCE_LEN] {
    let mut out = [0; 1 + NONCE_LEN];
    out[0] = kind;
    out[1..].copy_from_slice(&nonce.0);
    out
}

fn decode_nonce(kind: u8, data: [u8; 1 + NONCE_LEN]) -> Result<PresentationNonce> {
    ensure!(data[0] == kind, "Unexpected RTC presentation event");
    PresentationNonce::new(data[1..].try_into()?).context("Invalid RTC presentation event")
}

fn encode_ready(generation: &MediaId, control: &MediaId) -> Result<[u8; 1 + 22]> {
    ensure!(
        control != generation,
        "RTC control token cannot be the video generation"
    );
    let mut out = [0; 1 + 22];
    out[0] = READY;
    out[1..].copy_from_slice(control.as_str().as_bytes());
    Ok(out)
}

fn decode_ready(generation: &MediaId, out: [u8; 1 + 22]) -> Result<MediaId> {
    ensure!(out[0] == READY, "Unexpected RTC authorization event");
    let received = MediaId::parse(std::str::from_utf8(&out[1..])?)?;
    ensure!(
        &received != generation,
        "RTC control token cannot be the video generation"
    );
    Ok(received)
}

fn encode_durable_ready(
    generation: &MediaId,
    mode: PresentationMode,
    approval: &PresentationApproval,
) -> Result<[u8; DURABLE_READY_LEN]> {
    let view = approval
        .view
        .as_ref()
        .context("Missing native preview approval")?;
    ensure!(
        view != generation,
        "RTC view token cannot be the media generation"
    );
    let mut out = [0; DURABLE_READY_LEN];
    out[0] = READY;
    out[1..23].copy_from_slice(view.as_str().as_bytes());
    out[23] = mode.wire();
    match (mode, &approval.input) {
        (PresentationMode::View, None) => (),
        (PresentationMode::Control, Some(input)) if input != view && input != generation => {
            out[24..].copy_from_slice(input.as_str().as_bytes());
        }
        _ => anyhow::bail!("RTC control approval changed mode or scope"),
    }
    Ok(out)
}

fn decode_durable_ready(
    generation: &MediaId,
    mode: PresentationMode,
    data: [u8; DURABLE_READY_LEN],
) -> Result<PresentationApproval> {
    ensure!(
        data[0] == READY && data[23] == mode.wire(),
        "Unexpected native presentation approval"
    );
    let approval = PresentationApproval {
        view: Some(MediaId::parse(std::str::from_utf8(&data[1..23])?)?),
        input: match mode {
            PresentationMode::View => None,
            PresentationMode::Control => Some(MediaId::parse(std::str::from_utf8(&data[24..])?)?),
        },
    };
    ensure!(
        data == encode_durable_ready(generation, mode, &approval)?,
        "Invalid native presentation approval"
    );
    Ok(approval)
}

fn encode_sequence(kind: u8, sequence: u64, previous: u64) -> Result<[u8; 9]> {
    ensure!(
        sequence > previous && sequence <= i64::MAX as u64,
        "RTC presentation witness is not fresh"
    );
    let mut record = [0; 9];
    record[0] = kind;
    record[1..].copy_from_slice(&sequence.to_be_bytes());
    Ok(record)
}

fn decode_sequence(kind: u8, record: [u8; 9], previous: u64) -> Result<u64> {
    let counter = u64::from_be_bytes(record[1..].try_into()?);
    ensure!(
        encode_sequence(kind, counter, previous)? == record,
        "Unexpected RTC presentation renewal event"
    );
    Ok(counter)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn id(n: u8) -> MediaId {
        // 22-character URL-safe base64 of [n;16], with canonical unused bits.
        let value = match n {
            1 => "AQEBAQEBAQEBAQEBAQEBAQ",
            2 => "AgICAgICAgICAgICAgICAg",
            _ => "AwMDAwMDAwMDAwMDAwMDAw",
        };
        MediaId::parse(value).unwrap()
    }

    #[test]
    fn exact_scope_and_separate_control_token() {
        let bind = encode_bind(&id(1), &id(2), 17);
        assert_eq!(read_bind(&id(1), &id(2), bind).unwrap(), 17);
        assert!(read_bind(&id(1), &id(3), bind).is_err());
        assert!(read_bind(&id(2), &id(1), bind).is_err());
        assert!(read_bind(&id(3), &id(2), bind).is_err());
        assert!(read_bind(&id(1), &id(2), encode_bind(&id(1), &id(2), 0)).is_err());
        assert!(read_bind(&id(1), &id(2), encode_bind(&id(1), &id(2), u64::MAX)).is_err());
        assert!(encode_ready(&id(1), &id(1)).is_err());
        let encoded = encode_ready(&id(1), &id(2)).unwrap();
        assert_eq!(id(2), decode_ready(&id(1), encoded).unwrap());
        assert!(decode_ready(&id(2), encoded).is_err());
    }

    #[test]
    fn challenge_and_receipt_are_not_interchangeable() {
        assert!(PresentationNonce::new([0; 16]).is_none());
        assert!(decode_nonce(CHALLENGE, [CHALLENGE; 17]).is_ok());
        let nonce = PresentationNonce::new([7; 16]).unwrap();
        let presented = encode_nonce(PRESENTED, nonce);
        assert!(decode_nonce(CHALLENGE, presented).is_err());
        assert!(decode_nonce(PRESENTED, presented).is_ok_and(|value| value == nonce));
        let mut invalid = [0; 17];
        invalid[0] = PRESENTED;
        assert!(decode_nonce(PRESENTED, invalid).is_err());
    }

    #[test]
    fn durable_preview_token_is_never_an_input_token() {
        let pure_view = PresentationApproval {
            view: Some(id(2)),
            input: None,
        };
        let record = encode_durable_ready(&id(1), PresentationMode::View, &pure_view).unwrap();
        let approved = decode_durable_ready(&id(1), PresentationMode::View, record).unwrap();
        assert_eq!(approved.view, Some(id(2)));
        assert!(approved.input.is_none());
        assert!(decode_durable_ready(&id(1), PresentationMode::Control, record).is_err());
        let control = PresentationApproval {
            view: Some(id(2)),
            input: Some(id(3)),
        };
        assert!(encode_durable_ready(&id(2), PresentationMode::Control, &control).is_err());
        let record = encode_durable_ready(&id(1), PresentationMode::Control, &control).unwrap();
        assert_eq!(
            decode_durable_ready(&id(1), PresentationMode::Control, record)
                .unwrap()
                .input,
            Some(id(3))
        );
    }

    #[test]
    fn renewal_requires_a_fresh_witness_and_the_same_acknowledged_sequence() {
        assert!(encode_sequence(PRESENTATION, 1, 1).is_err());
        assert!(encode_sequence(PRESENTATION, u64::MAX, 1).is_err());
        let continued = encode_sequence(PRESENTATION, 2, 1).unwrap();
        assert_eq!(decode_sequence(PRESENTATION, continued, 1).unwrap(), 2);
        assert!(decode_sequence(PRESENTATION, continued, 2).is_err());
        assert!(decode_sequence(RENEWED, continued, 1).is_err());
    }
}
