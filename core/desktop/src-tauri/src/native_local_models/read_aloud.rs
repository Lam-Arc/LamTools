// user:“做流式 TTS”+(已点击朗读的正文可边输出边读，仍只发往主窗口的本机语音服务)。
use super::http;
#[path = "wav_export.rs"]
mod wav_export;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc, LazyLock, Mutex,
};
use wav_export::export_wav_to;

static WAV_JOBS: LazyLock<Mutex<std::collections::HashMap<String, Arc<AtomicBool>>>> =
    LazyLock::new(|| Mutex::new(std::collections::HashMap::new()));
struct WavJob {
    id: String,
    cancelled: Arc<AtomicBool>,
}
impl WavJob {
    fn begin(id: &str) -> Result<Self, String> {
        let mut jobs = WAV_JOBS.lock().map_err(|_| "无法启动导出。")?;
        if jobs.contains_key(id) {
            return Err("导出已在进行。".into());
        }
        let cancelled = Arc::new(AtomicBool::new(false));
        jobs.insert(id.to_owned(), cancelled.clone());
        Ok(Self {
            id: id.to_owned(),
            cancelled,
        })
    }
    fn cancelled(&self) -> bool {
        self.cancelled.load(Ordering::Acquire)
    }
    fn cancel(id: &str) {
        if let Ok(jobs) = WAV_JOBS.lock() {
            if let Some(flag) = jobs.get(id) {
                flag.store(true, Ordering::Release);
            }
        }
    }
}
impl Drop for WavJob {
    fn drop(&mut self) {
        if let Ok(mut jobs) = WAV_JOBS.lock() {
            jobs.remove(&self.id);
        }
    }
}

#[derive(Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum ReadingRequest {
    WorkshopStart {
        name: String,
        examples: Vec<VoiceWorkshopExample>,
    },
    WorkshopStatus,
    WorkshopDownloadStatus,
    WorkshopDownloadPrepare,
    WorkshopCancelPrepare,
    WorkshopPrepare,
    WorkshopImportAssets {
        paths: Vec<String>,
        #[serde(rename = "copyTemporary")]
        copy_temporary: bool,
    },
    WorkshopImportVoice {
        paths: Vec<String>,
    },
    WorkshopCancel,
    WorkshopVoices,
    WorkshopApply {
        voice: String,
    },
    WorkshopTranscribe {
        path: String,
    },
    WorkshopTranscript {
        #[serde(rename = "transcriptJob")]
        transcript_job: String,
    },
    Status,
    PreferencesGet,
    PreferencesSet {
        preferences: Value,
        #[serde(default)]
        if_empty: bool,
    },
    Install {
        #[serde(default, skip_serializing_if = "Option::is_none")]
        pack: Option<String>,
    },
    CancelInstall,
    Start {
        id: String,
        text: String,
        voice: String,
        style: String,
        rate: f32,
        offset: u32,
    },
    ExportWav {
        id: String,
        text: String,
        voice: String,
        style: String,
        rate: f32,
    },
    StreamStart {
        id: String,
        voice: String,
        style: String,
        rate: f32,
    },
    StreamAppend {
        id: String,
        seq: u32,
        text: String,
        #[serde(
            default,
            rename = "playbackId",
            skip_serializing_if = "Option::is_none"
        )]
        playback_id: Option<String>,
        #[serde(
            default,
            rename = "replyEnded",
            skip_serializing_if = "Option::is_none"
        )]
        reply_ended: Option<bool>,
    },
    StreamFinish {
        id: String,
    },
    Next {
        id: String,
        seq: u32,
    },
    Stop {
        id: String,
    },
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct VoiceWorkshopExample {
    path: String,
    text: String,
}

#[derive(Serialize)]
pub struct PickedVoiceSample {
    path: String,
    name: String,
    text: String,
}

// Only read transcripts explicitly selected in the dialog.
#[tauri::command]
pub async fn native_pick_voice_samples(
    webview: tauri::Webview,
) -> Result<Vec<PickedVoiceSample>, String> {
    if webview.label() != "main" || !cfg!(target_os = "windows") {
        return Err("Voice training is available only in the Sunday desktop window.".into());
    }
    let Some(files) = rfd::AsyncFileDialog::new()
        .add_filter(
            "Audio and transcripts",
            &["wav", "mp3", "flac", "m4a", "opus", "ogg", "txt"],
        )
        .pick_files()
        .await
    else {
        return Ok(Vec::new());
    };
    if files.len() > 2000 {
        return Err("Too many files.".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        use std::io::Read;
        let mut scripts = std::collections::HashMap::new();
        let mut samples = Vec::new();
        let is_audio = |path: &std::path::Path| {
            matches!(
                path.extension()
                    .and_then(|x| x.to_str())
                    .unwrap_or("")
                    .to_ascii_lowercase()
                    .as_str(),
                "wav" | "mp3" | "flac" | "m4a" | "opus" | "ogg"
            )
        };
        let audio_keys: std::collections::HashSet<_> = files
            .iter()
            .filter(|f| is_audio(f.path()))
            .map(|f| f.path().with_extension(""))
            .collect();
        for file in &files {
            let p = file.path();
            if audio_keys.contains(&p.with_extension(""))
                && p.extension()
                    .and_then(|s| s.to_str())
                    .is_some_and(|s| s.eq_ignore_ascii_case("txt"))
            {
                let mut value = String::new();
                if let Ok(handle) = std::fs::File::open(p) {
                    if handle.take(16_385).read_to_string(&mut value).is_ok()
                        && value.len() <= 16_384
                    {
                        scripts.insert(
                            p.with_extension(""),
                            value.trim_start_matches('\u{feff}').trim().to_owned(),
                        );
                    }
                }
            }
        }
        for file in files {
            let p = file.path();
            if is_audio(p) {
                let Some(path) = p.to_str() else {
                    continue;
                };
                let Some(name) = p.file_name().and_then(|s| s.to_str()) else {
                    continue;
                };
                samples.push(PickedVoiceSample {
                    path: path.to_owned(),
                    name: name.to_owned(),
                    text: scripts.remove(&p.with_extension("")).unwrap_or_default(),
                });
            }
        }
        samples
    })
    .await
    .map_err(|_| "Could not load the selected samples.".into())
}

#[tauri::command]
pub async fn native_read_aloud(
    webview: tauri::Webview,
    state: tauri::State<'_, crate::BackendState>,
    request: ReadingRequest,
) -> Result<Value, String> {
    if webview.label() != "main" {
        return Err("请在 Sunday 主窗口使用朗读。".into());
    }
    if matches!(
        &request,
        ReadingRequest::Start { text, .. } | ReadingRequest::StreamAppend { text, .. } | ReadingRequest::ExportWav { text, .. }
            if text.len() > 131_072
    ) {
        return Err("内容过长，无法朗读。".into());
    }
    if let ReadingRequest::WorkshopStart { name, examples } = &request {
        if name.len() > 256
            || examples.len() > 1000
            || examples
                .iter()
                .any(|row| row.text.len() > 16_384 || row.path.len() > 16_384)
            || examples
                .iter()
                .map(|row| row.path.len() + row.text.len())
                .sum::<usize>()
                > 2_000_000
        {
            return Err("录音或台词超出了单次训练的大小限制。".into());
        }
    }
    if let ReadingRequest::WorkshopImportAssets { paths, .. } = &request {
        if paths.is_empty() || paths.len() > 4 || paths.iter().any(|p| p.len() > 16_384) {
            return Err("请选择 1–4 个官方组件文件。".into());
        }
    }
    if let ReadingRequest::WorkshopImportVoice { paths } = &request {
        if paths.is_empty() || paths.len() > 3 || paths.iter().any(|p| p.len() > 16_384) {
            return Err("请选择音色清单，或 Adapter 与声纹文件。".into());
        }
    }
    if let ReadingRequest::Stop { id } = &request {
        WavJob::cancel(id);
    }
    let base = crate::get_api_base(state)?;
    if let ReadingRequest::ExportWav {
        id,
        text,
        voice,
        style,
        rate,
    } = request
    {
        if !cfg!(target_os = "windows")
            || id.len() != 32
            || !id
                .bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
            || text.trim().is_empty()
            || text.chars().count() > 32768
        {
            return Err("请输入有效的朗读文本。".into());
        }
        let job = WavJob::begin(&id)?;
        let Some(file) = rfd::AsyncFileDialog::new()
            .set_title("保存 WAV 语音")
            .add_filter("WAV 音频", &["wav"])
            .set_file_name("Sunday-TTS.wav")
            .save_file()
            .await
        else {
            return Ok(json!({"busy": false, "cancelled": true}));
        };
        if job.cancelled() {
            return Ok(json!({"cancelled":true}));
        }
        let mut destination = file.path().to_path_buf();
        match destination.extension().and_then(|ext| ext.to_str()) {
            Some(ext) if ext.eq_ignore_ascii_case("wav") => {}
            None => {
                destination.set_extension("wav");
                if destination.exists() {
                    return Err("目标 WAV 已存在，请重新选择文件名。".into());
                }
            }
            _ => return Err("请选择 .wav 文件名。".into()),
        }
        return tauri::async_runtime::spawn_blocking(move || {
            export_wav_to(
                &destination,
                &id,
                json!({
                    "kind": "export_start", "id": id, "text": text, "voice": voice,
                    "style": style, "rate": rate, "offset": 0
                }),
                |request| {
                    let stop = request["kind"] == "stop";
                    if !stop && job.cancelled() {
                        return Ok(json!({"issue":"stale"}));
                    }
                    let reply =
                        http::request(&base, json!({"action": "read_aloud", "request": request}));
                    if !stop && job.cancelled() {
                        return Ok(json!({"issue":"stale"}));
                    }
                    reply
                },
            )
        })
        .await
        .map_err(|_| "语音导出任务失败。".to_owned())?;
    }
    let payload = json!({"action": "read_aloud", "request": request});
    tauri::async_runtime::spawn_blocking(move || http::request(&base, payload))
        .await
        .map_err(|_| "无法连接本机语音服务。".to_owned())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stream_append_keeps_realtime_speech_metadata_within_existing_native_route() {
        let plain = json!({"kind":"stream_append","id":"session","seq":0,"text":"First reply"});
        let mut tagged = plain.clone();
        tagged["playbackId"] = json!("realtime-00000000000000000000000000000000");
        tagged["replyEnded"] = json!(true);
        for payload in [plain, tagged] {
            let request: ReadingRequest = serde_json::from_value(payload.clone()).unwrap();
            assert_eq!(serde_json::to_value(request).unwrap(), payload);
        }
    }

    #[test]
    fn workshop_import_voice_serializes_as_a_native_reading_request() {
        let payload = json!({"kind":"workshop_import_voice","paths":[r"C:\example\manifest.json"]});
        let request: ReadingRequest = serde_json::from_value(payload.clone()).unwrap();
        assert_eq!(serde_json::to_value(request).unwrap(), payload);
        assert!(serde_json::from_value::<ReadingRequest>(
            json!({"kind":"workshop_import_voice","paths":[],"voice":"unrelated"})
        )
        .is_err());
    }
}
