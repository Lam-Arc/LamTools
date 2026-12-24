use serde_json::{json, Value};

// The audio comes from the same existing Reader pull protocol as normal playback.
// Serialize only its PCM frames; no second engine or playback device is used.
const WAV_RATE: u32 = 24000;
fn wav_header(bytes: u32) -> [u8; 44] {
    let mut h = [0; 44];
    h[0..4].copy_from_slice(b"RIFF");
    h[4..8].copy_from_slice(&(bytes + 36).to_le_bytes());
    h[8..16].copy_from_slice(b"WAVEfmt ");
    h[16..20].copy_from_slice(&16u32.to_le_bytes());
    h[20..22].copy_from_slice(&1u16.to_le_bytes()); // linear PCM
    h[22..24].copy_from_slice(&1u16.to_le_bytes()); // mono
    h[24..28].copy_from_slice(&WAV_RATE.to_le_bytes());
    h[28..32].copy_from_slice(&(WAV_RATE * 2).to_le_bytes());
    h[32..34].copy_from_slice(&2u16.to_le_bytes());
    h[34..36].copy_from_slice(&16u16.to_le_bytes());
    h[36..40].copy_from_slice(b"data");
    h[40..44].copy_from_slice(&bytes.to_le_bytes());
    h
}

struct PartialWav(std::path::PathBuf);
impl Drop for PartialWav {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.0);
    }
}

pub(super) fn export_wav_to(
    destination: &std::path::Path,
    id: &str,
    start: Value,
    mut request: impl FnMut(Value) -> Result<Value, String>,
) -> Result<Value, String> {
    use base64::Engine as _;
    use std::io::{Seek, SeekFrom, Write};
    let result = (|| {
        let reply = request(start)?;
        if reply
            .get("issue")
            .and_then(Value::as_str)
            .is_some_and(|s| !s.is_empty())
        {
            return Ok(reply);
        }
        if reply.get("busy").and_then(Value::as_bool) != Some(false)
            || reply.get("total").and_then(Value::as_u64).unwrap_or(0) == 0
        {
            return Err("未能开始语音合成。".to_owned());
        }
        let parent = destination.parent().ok_or("无法确定 WAV 保存目录。")?;
        let temp_path = parent.join(format!(".sunday-tts-{id}.partial"));
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&temp_path)
            .map_err(|e| format!("无法创建语音文件：{e}"))?;
        // Declared after the file so errors explicitly close the handle before cleanup.
        let partial = PartialWav(temp_path);
        let write_result: Result<Value, String> = (|| {
            file.write_all(&wav_header(0)).map_err(|e| e.to_string())?;
            let mut seq = 0u32;
            let mut bytes = 0u32;
            loop {
                let reply = request(json!({"kind":"next", "id":id, "seq":seq}))?;
                if reply
                    .get("issue")
                    .and_then(Value::as_str)
                    .is_some_and(|s| !s.is_empty())
                {
                    return Ok(reply);
                }
                if reply["busy"] == true {
                    std::thread::sleep(std::time::Duration::from_millis(40));
                    continue;
                }
                let encoded = reply
                    .get("pcm")
                    .and_then(Value::as_str)
                    .ok_or("语音引擎未返回音频。")?;
                if reply.get("sampleRate").and_then(Value::as_u64) != Some(WAV_RATE as u64)
                    || encoded.len() > (WAV_RATE as usize * 2 * 45).div_ceil(3) * 4
                {
                    return Err("语音数据格式无效。".to_owned());
                }
                let pcm = base64::engine::general_purpose::STANDARD
                    .decode(encoded)
                    .map_err(|_| "语音数据格式无效。")?;
                if pcm.is_empty() || pcm.len() % 2 != 0 || pcm.len() > WAV_RATE as usize * 2 * 45 {
                    return Err("语音数据格式无效。".to_owned());
                }
                bytes = bytes
                    .checked_add(pcm.len() as u32)
                    .filter(|n| *n <= u32::MAX - 36)
                    .ok_or("音频超出 WAV 文件大小限制。")?;
                file.write_all(&pcm).map_err(|e| e.to_string())?;
                if reply["finished"] == true {
                    break;
                }
                seq = seq.checked_add(1).ok_or("语音序列超出限制。")?;
            }
            file.seek(SeekFrom::Start(0)).map_err(|e| e.to_string())?;
            file.write_all(&wav_header(bytes))
                .map_err(|e| e.to_string())?;
            file.sync_all().map_err(|e| e.to_string())?;
            Ok(
                json!({"busy":false,"bytes":bytes as u64+44,"durationSeconds":bytes as f64 / (WAV_RATE * 2) as f64}),
            )
        })();
        drop(file);
        let mut result = write_result?;
        if result.get("issue").is_some() {
            return Ok(result);
        }
        std::fs::rename(&partial.0, destination).map_err(|e| format!("无法保存 WAV：{e}"))?;
        result["path"] = json!(destination.to_string_lossy());
        Ok(result)
    })();
    // The ID is private to this export; a stale/cancelled export cannot stop a different reader.
    let _ = request(json!({"kind":"stop","id":id}));
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    fn folder() -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "sunday-wav-test-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir(&dir).unwrap();
        dir
    }
    #[test]
    fn combines_every_pcm_frame_in_order_and_patches_riff() {
        let dir = folder();
        let dest = dir.join("export.wav");
        let mut calls = 0;
        let result = export_wav_to(&dest, "test", json!({"kind":"export_start"}), |r| {
            calls += 1;
            Ok(match calls {
                1 => json!({"busy":false,"total":2}),
                2 => {
                    assert_eq!(r["seq"], 0);
                    json!({"busy":true})
                }
                3 => {
                    assert_eq!(r["seq"], 0);
                    json!({"busy":false,"pcm":"AAABAA==","sampleRate":24000,"finished":false})
                }
                4 => {
                    assert_eq!(r["seq"], 1);
                    json!({"busy":false,"pcm":"AgADAA==","sampleRate":24000,"finished":true})
                }
                5 => {
                    assert_eq!(r["kind"], "stop");
                    json!({})
                }
                _ => panic!("unexpected request"),
            })
        })
        .unwrap();
        let content = std::fs::read(&dest).unwrap();
        assert_eq!(&content[..44], &wav_header(8));
        assert_eq!(&content[44..], &[0, 0, 1, 0, 2, 0, 3, 0]);
        assert_eq!(result["bytes"], 52);
        assert_eq!(calls, 5);
        assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 1);
        std::fs::remove_file(dest).unwrap();
        std::fs::remove_dir(dir).unwrap();
    }
    #[test]
    fn interrupted_or_invalid_frame_never_replaces_a_previous_file() {
        for bad in [
            json!({"issue":"stale","busy":false}),
            json!({"pcm":"AA==","sampleRate":24000,"finished":true}),
            json!({"pcm":"AAA=","sampleRate":44100,"finished":true}),
        ] {
            let dir = folder();
            let dest = dir.join("previous.wav");
            std::fs::write(&dest, b"existing").unwrap();
            let mut calls = 0;
            let result = export_wav_to(&dest, "test", json!({"kind":"export_start"}), |r| {
                calls += 1;
                Ok(match calls {
                    1 => json!({"busy":false,"total":2}),
                    2 => json!({"pcm":"AAA=","sampleRate":24000,"finished":false}),
                    3 => bad.clone(),
                    4 => {
                        assert_eq!(r["kind"], "stop");
                        json!({})
                    }
                    _ => panic!(),
                })
            });
            assert!(result.is_err() || result.unwrap()["issue"] == "stale");
            assert_eq!(std::fs::read(&dest).unwrap(), b"existing");
            assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 1);
            std::fs::remove_file(dest).unwrap();
            std::fs::remove_dir(dir).unwrap();
        }
    }
}
