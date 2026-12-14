#![cfg(target_os = "android")]

use crate::remote_video_surface::{self as output, PaintProof, SurfaceSink};
use crate::video_bridge::Selected;
use serde_json::{json, Value};
use std::sync::{
    atomic::{AtomicU64, Ordering},
    Arc,
};
use std::time::Duration;
use sunday_p2p::native_media_codec::avc_parameter_sets;
use sunday_p2p::native_media_wire::PaintReceipt;
use tauri::Emitter;
use tokio::time::{timeout, Instant};

const HEADER: usize = 33;
const EVENT: &str = "sunday-remote-surface";

pub(crate) struct SurfaceRun {
    pub selected: Arc<Selected>,
    pub sink: Arc<SurfaceSink>,
    pub activity: Arc<AtomicU64>,
    pub app: tauri::AppHandle,
}

impl SurfaceRun {
    fn alive(&self) -> bool {
        self.activity.load(Ordering::SeqCst) == self.selected.epoch && self.sink.epoch().is_ok()
    }

    fn send(&self, event: Value) {
        let _ = self.app.emit_to("main", EVENT, event);
    }

    fn ended(&self, code: &'static str) {
        if self.sink.finish() {
            output::unbind(self.sink.lease);
            self.selected.control.close();
            self.send(json!({"handle":self.sink.lease,"kind":"terminal","code":code}));
        }
    }

    pub(crate) fn start(self) {
        // A cancellation-select around next_frame could discard part of an SCV2
        // record. One receive task owns the reader; paint ACK runs separately on
        // the existing acknowledgment stream of the same authenticated connection.
        let run = Arc::new(self);
        let reader = Arc::clone(&run);
        tauri::async_runtime::spawn(async move {
            if let Err(code) = reader.receive().await {
                reader.ended(code);
            }
        });
        tauri::async_runtime::spawn(async move {
            if let Err(code) = run.paint_acknowledgments().await {
                run.ended(code);
            }
        });
    }

    async fn ready_epoch(&self) -> Result<u64, &'static str> {
        let end = Instant::now() + Duration::from_millis(1500);
        loop {
            if !self.alive() { return Err("surface_scope_changed"); }
            if let Some(epoch) = self.sink.epoch()? { return Ok(epoch); }
            if Instant::now() >= end { return Err("surface_not_ready"); }
            let _ = timeout(Duration::from_millis(40), self.sink.changed.notified()).await;
        }
    }

    async fn receive(&self) -> Result<(), &'static str> {
        let epoch = self.ready_epoch().await?;
        let mut configured = false;
        let mut current_bounds: Option<(u32, u32)> = None;
        while self.alive() && self.sink.epoch()? == Some(epoch) {
            // release reader guard promptly after a complete, already validated frame.
            let frame = {
                let mut reader = self.selected.video.try_lock().map_err(|_| "surface_reader_busy")?;
                let frame = reader.next_frame().await.map_err(|_| "surface_transport_ended")?;
                frame
            };
            if !self.alive() || self.sink.epoch()? != Some(epoch) {
                return Err("surface_scope_changed");
            }
            let pts = u64::from_be_bytes(frame[8..16].try_into().map_err(|_| "surface_packet_invalid")?);
            let key = frame[16] == 1;
            let payload = &frame[HEADER..];
            let proof = match frame[17..HEADER].iter().any(|byte| *byte != 0) {
                true => {
                    if !key { return Err("surface_key_proof_invalid"); }
                    Some(PaintReceipt::from_hex(&hex(&frame[17..HEADER]))
                        .map_err(|_| "surface_key_proof_invalid")?)
                }
                false => None,
            };
            if !configured || proof.is_some() {
                if !key { return Err("surface_waiting_for_idr"); }
                let avc = avc_parameter_sets(payload).ok_or("surface_key_config_invalid")?;
                let width = u16::try_from(avc.coded_width).map_err(|_| "surface_size_invalid")?;
                let height = u16::try_from(avc.coded_height).map_err(|_| "surface_size_invalid")?;
                if !output::configure(&self.sink, epoch, width, height, avc.sps_nal, avc.pps_nal)? {
                    return Err("surface_decoder_unavailable");
                }
                configured = true;
                let visible = (avc.visible_width, avc.visible_height);
                if current_bounds != Some(visible) {
                    current_bounds = Some(visible);
                    self.send(json!({"handle":self.sink.lease,"kind":"format","codec":"avc",
                        "width":visible.0,"height":visible.1}));
                }
            }

            if !self.sink.before_offer(epoch, pts, proof) { return Err("surface_backpressure"); }
            match output::offer(&self.sink, epoch, pts, key, payload) {
                Ok(1) => {}
                Ok(0) => {
                    // A short wait can absorb a single decoder scheduling slice, not
                    // an unbounded queue. Do not silently drop an AVC reference frame.
                    tokio::time::sleep(Duration::from_millis(12)).await;
                    if !self.alive() || output::offer(&self.sink, epoch, pts, key, payload)? != 1 {
                        self.sink.cancel_offer(pts);
                        return Err("surface_backpressure");
                    }
                }
                _ => {
                    self.sink.cancel_offer(pts);
                    return Err("surface_decoder_unavailable");
                }
            }
        }
        Err("surface_scope_changed")
    }

    async fn paint_acknowledgments(&self) -> Result<(), &'static str> {
        let epoch = self.ready_epoch().await?;
        let first_deadline = Instant::now() + Duration::from_millis(3200);
        let mut last: Option<PaintProof> = None;
        let mut heartbeat = first_deadline;
        let mut previous_status = Instant::now();
        let mut reported_count = 0;
        while self.alive() && self.sink.epoch()? == Some(epoch) {
            if let Some(paint) = self.sink.take_paint_proof() {
                if last.as_ref().is_some_and(|old| old.receipt.hex() == paint.receipt.hex()) {
                    continue;
                }
                let initial = last.is_none();
                if !self.selected.control.drawn(paint.receipt.clone()).await
                    .map_err(|_| "surface_ack_ended")? {
                    return Err("surface_ack_rejected");
                }
                if !self.alive() || self.sink.epoch()? != Some(epoch) {
                    return Err("surface_scope_changed");
                }
                let proof = if initial {
                    self.selected.generation.clone()
                } else {
                    input_token(&paint.receipt.hex())?
                };
                self.send(json!({"handle":self.sink.lease,"kind":"control-ready",
                    "ptsUs":paint.pts_us,"controlProof":proof}));
                last = Some(paint);
                heartbeat = Instant::now() + Duration::from_secs(5);
            }
            if Instant::now() >= heartbeat {
                let Some(paint) = &last else { return Err("surface_first_render_timeout"); };
                if !self.selected.control.drawn(paint.receipt.clone()).await
                    .map_err(|_| "surface_ack_ended")? {
                    return Err("surface_ack_rejected");
                }
                heartbeat = Instant::now() + Duration::from_secs(5);
            }
            if previous_status.elapsed() >= Duration::from_millis(250) {
                previous_status = Instant::now();
                if let Some((pts, frames)) = self.sink.latest_frame() {
                    if frames != reported_count {
                        reported_count = frames;
                        self.send(json!({"handle":self.sink.lease,"kind":"display","ptsUs":pts,"frames":frames}));
                    }
                }
            }
            let _ = timeout(Duration::from_millis(40), self.sink.changed.notified()).await;
        }
        Err("surface_scope_changed")
    }
}

fn hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 15) as usize] as char);
    }
    out
}

fn input_token(hex: &str) -> Result<String, &'static str> {
    const BASE64: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    let mut bytes = [0_u8; 16];
    if hex.len() != 32 { return Err("surface_key_proof_invalid"); }
    for (i, byte) in bytes.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&hex[i * 2..i * 2 + 2], 16)
            .map_err(|_| "surface_key_proof_invalid")?;
    }
    let mut out = String::with_capacity(22);
    for group in bytes.chunks(3) {
        let v = (group[0] as usize) << 16 | (group.get(1).copied().unwrap_or(0) as usize) << 8
            | group.get(2).copied().unwrap_or(0) as usize;
        for i in 0..=group.len() {
            out.push(BASE64[(v >> (18 - i * 6)) & 63] as char);
        }
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn surface_repair_uses_existing_unpadded_control_token() {
        assert_eq!(input_token("000102030405060708090a0b0c0d0e0f").unwrap(),
                   "AAECAwQFBgcICQoLDA0ODw");
        assert!(input_token("invalid").is_err());
    }
}
