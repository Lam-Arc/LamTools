use std::collections::HashMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::process::{ChildStdin, ChildStdout, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use super::{binary, data_dir, TransportProcess};

const PACKET_LIMIT: usize = 2 * 1024 * 1024 + 33;
const RESULT_LIMIT: usize = 40960;
const MAX_IDLE: Duration = Duration::from_secs(22);
const BAD_BRIDGE: &str = "Windows 原生视频桥接不可用，请确认开发组件版本";
type MediaResult<T> = Result<T, String>;

#[derive(Clone, Debug, Deserialize, PartialEq, Eq, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Scope {
    peer: String,
    session: String,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Lease {
    peer: String,
    session: String,
    generation: String,
    handle: u32,
}

#[derive(Deserialize)]
struct Ready {
    peer: String,
    session: String,
    generation: String,
}

struct Pipe {
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
}

struct Player {
    identity: Lease,
    pipe: Mutex<Pipe>,
    child: Mutex<TransportProcess>,
    touched: Mutex<Instant>,
}

impl Player {
    fn stop(&self) {
        // A reader may be inside a native IPC call; closing never waits for its pipe
        // lock. An idle child can close its QUIC stream cleanly first.
        let graceful =
            self.pipe.try_lock().ok().is_some_and(|mut pipe| {
                write_request(&mut pipe.stdin, &json!({"op":"close"})).is_ok()
            });
        if let Ok(mut child) = self.child.lock() {
            if graceful {
                let until = Instant::now() + Duration::from_millis(120);
                while Instant::now() < until {
                    if matches!(child.process.try_wait(), Ok(Some(_))) {
                        return;
                    }
                    std::thread::sleep(Duration::from_millis(12));
                }
            }
            let _ = child.process.kill();
            let _ = child.process.wait();
        }
    }

    fn read_reply(&self, command: Value) -> MediaResult<Vec<u8>> {
        *self.touched.lock().map_err(|_| BAD_BRIDGE)? = Instant::now();
        let mut pipe = self.pipe.lock().map_err(|_| BAD_BRIDGE)?;
        let Pipe { stdin, stdout } = &mut *pipe;
        write_request(stdin, &command)?;
        read_packet(stdout)
    }
}

impl Drop for Player {
    fn drop(&mut self) {
        self.stop();
    }
}

#[derive(Default)]
struct Players {
    active: HashMap<u32, Arc<Player>>,
    serial: u32,
}

#[derive(Clone, Default)]
pub(crate) struct WindowsMedia(Arc<Mutex<Players>>);

impl WindowsMedia {
    fn get(&self, lease: &Lease) -> MediaResult<Arc<Player>> {
        let players = self.0.lock().map_err(|_| BAD_BRIDGE)?;
        players
            .active
            .get(&lease.handle)
            .filter(|player| &player.identity == lease)
            .cloned()
            .ok_or_else(|| "此视频会话已结束".to_owned())
    }

    fn remove(&self, lease: &Lease) -> Option<Arc<Player>> {
        let mut players = self.0.lock().ok()?;
        if players
            .active
            .get(&lease.handle)
            .is_some_and(|p| &p.identity == lease)
        {
            players.active.remove(&lease.handle)
        } else {
            None
        }
    }

    fn sweep_after_idle(&self, lease: Lease) {
        let state = self.clone();
        std::thread::spawn(move || loop {
            std::thread::sleep(Duration::from_secs(2));
            let Ok(current) = state.get(&lease) else {
                break;
            };
            let expired = current
                .touched
                .lock()
                .map_or(true, |touched| touched.elapsed() >= MAX_IDLE);
            if expired {
                if let Some(player) = state.remove(&lease) {
                    player.stop();
                }
                break;
            }
        });
    }
}

fn gate() -> bool {
    cfg!(windows)
        && std::env::var("SUNDAY_ENABLE_NATIVE_MEDIA_CANDIDATE")
            .ok()
            .as_deref()
            == Some("1")
}

#[tauri::command]
pub(crate) fn windows_native_media_enabled() -> bool {
    gate()
}

fn require_gate() -> MediaResult<()> {
    if gate() {
        Ok(())
    } else {
        Err("未启用 Windows 原生媒体测试候选".to_owned())
    }
}

fn valid_id(value: &str) -> bool {
    value.len() == 22
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
}

fn display_only(body: &[u8]) -> bool {
    serde_json::from_slice::<Value>(body)
        .ok()
        .is_some_and(|data| {
            matches!(
                data.get("op").and_then(Value::as_str),
                Some("display" | "displays")
            )
        })
}

fn validate_target(peer: &str, ticket: &str) -> MediaResult<()> {
    if peer.len() != 64
        || !peer
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        || !ticket.starts_with("sunday1:")
        || ticket.len() > 8192
    {
        return Err("此设备没有有效的 Sunday 配对记录。".to_owned());
    }
    Ok(())
}

fn spawn(subcommand: &'static str) -> MediaResult<TransportProcess> {
    let mut command = Command::new(binary()?);
    command
        .arg(subcommand)
        .arg("--dir")
        .arg(data_dir())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(crate::CREATE_NO_WINDOW);
    }
    TransportProcess::spawn(&mut command).map_err(|_| BAD_BRIDGE.to_owned())
}

fn write_request(writer: &mut impl Write, value: &Value) -> MediaResult<()> {
    writer
        .write_all(
            serde_json::to_string(value)
                .map_err(|_| BAD_BRIDGE)?
                .as_bytes(),
        )
        .and_then(|_| writer.write_all(b"\n"))
        .and_then(|_| writer.flush())
        .map_err(|_| BAD_BRIDGE.to_owned())
}

fn read_result<T: serde::de::DeserializeOwned>(reader: &mut impl BufRead) -> MediaResult<T> {
    // Identity can print a single legacy custom relay status before media handshake.
    // Treat it as an exact preamble, never as binary frame data or arbitrary logs.
    for i in 0..2 {
        let mut line = Vec::new();
        reader
            .take(RESULT_LIMIT as u64 + 1)
            .read_until(b'\n', &mut line)
            .map_err(|_| BAD_BRIDGE)?;
        if line.len() > RESULT_LIMIT || line.last() != Some(&b'\n') {
            break;
        }
        if let Some(json) = line.strip_prefix(b"SUNDAY_MEDIA_V2 ") {
            return serde_json::from_slice(json).map_err(|_| BAD_BRIDGE.to_owned());
        }
        if i == 0 && relay_preamble(&line) {
            continue;
        }
        break;
    }
    Err(BAD_BRIDGE.to_owned())
}

fn relay_preamble(line: &[u8]) -> bool {
    line.strip_prefix(b"[sunday-p2p] using ")
        .and_then(|rest| {
            rest.strip_suffix(b" custom relay(s)\n")
                .or_else(|| rest.strip_suffix(b" custom relay(s)\r\n"))
        })
        .is_some_and(|digits| {
            !digits.is_empty() && digits.len() <= 4 && digits.iter().all(u8::is_ascii_digit)
        })
}

fn read_packet(reader: &mut impl Read) -> MediaResult<Vec<u8>> {
    let mut four = [0; 4];
    reader.read_exact(&mut four).map_err(|_| BAD_BRIDGE)?;
    let len = u32::from_be_bytes(four) as usize;
    if len > PACKET_LIMIT {
        return Err(BAD_BRIDGE.to_owned());
    }
    let mut packet = vec![0; len];
    reader.read_exact(&mut packet).map_err(|_| BAD_BRIDGE)?;
    Ok(packet)
}

fn stop_child(child: &mut TransportProcess) {
    let _ = child.process.kill();
    let _ = child.process.wait();
}

#[tauri::command]
pub(crate) async fn windows_native_media_open(
    state: tauri::State<'_, WindowsMedia>,
    ticket: String,
    scope: Scope,
) -> MediaResult<Lease> {
    require_gate()?;
    validate_target(&scope.peer, &ticket)?;
    if !valid_id(&scope.session) {
        return Err("此视频会话已结束".to_owned());
    }
    let state = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut child = spawn("windows-media-viewer")?;
        let open = (|| -> MediaResult<_> {
            let mut stdin = child.process.stdin.take().ok_or(BAD_BRIDGE)?;
            let mut stdout = BufReader::new(child.process.stdout.take().ok_or(BAD_BRIDGE)?);
            write_request(
                &mut stdin,
                &json!({ "ticket": ticket, "peer": scope.peer, "session": scope.session }),
            )?;
            let opened: Ready = read_result(&mut stdout)?;
            if opened.peer != scope.peer
                || opened.session != scope.session
                || !valid_id(&opened.generation)
            {
                return Err("连接已切换到其他设备".to_owned());
            }
            let mut players = state.0.lock().map_err(|_| BAD_BRIDGE)?;
            if players.active.len() >= 4 {
                return Err("已有视频会话正在关闭，请稍后重试。".to_owned());
            }
            loop {
                players.serial = players.serial.wrapping_add(1).max(1);
                if !players.active.contains_key(&players.serial) {
                    break;
                }
            }
            Ok((players, stdin, stdout, opened))
        })();
        let (mut players, stdin, stdout, ready) = match open {
            Ok(parts) => parts,
            Err(error) => {
                stop_child(&mut child);
                return Err(error);
            }
        };
        let lease = Lease {
            peer: ready.peer,
            session: ready.session,
            generation: ready.generation,
            handle: players.serial,
        };
        players.active.insert(
            lease.handle,
            Arc::new(Player {
                identity: lease.clone(),
                child: Mutex::new(child),
                pipe: Mutex::new(Pipe { stdin, stdout }),
                touched: Mutex::new(Instant::now()),
            }),
        );
        drop(players);
        state.sweep_after_idle(lease.clone());
        Ok(lease)
    })
    .await
    .map_err(|_| BAD_BRIDGE.to_owned())?
}

#[tauri::command]
pub(crate) async fn windows_native_media_next(
    state: tauri::State<'_, WindowsMedia>,
    lease: Lease,
) -> MediaResult<tauri::ipc::Response> {
    let player = state.get(&lease)?;
    tauri::async_runtime::spawn_blocking(move || {
        player
            .read_reply(json!({"op":"next"}))
            .map(tauri::ipc::Response::new)
    })
    .await
    .map_err(|_| BAD_BRIDGE.to_owned())?
}

#[tauri::command]
pub(crate) async fn windows_native_media_drawn(
    state: tauri::State<'_, WindowsMedia>,
    lease: Lease,
    receipt: String,
) -> MediaResult<bool> {
    let player = state.get(&lease)?;
    if receipt.len() != 32
        || !receipt
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    {
        return Ok(false);
    }
    tauri::async_runtime::spawn_blocking(move || {
        match player
            .read_reply(json!({"op":"drawn","receipt":receipt}))?
            .as_slice()
        {
            [1] => Ok(true),
            [0] => Ok(false),
            _ => Err(BAD_BRIDGE.to_owned()),
        }
    })
    .await
    .map_err(|_| BAD_BRIDGE.to_owned())?
}

#[tauri::command]
pub(crate) async fn windows_native_media_close(
    state: tauri::State<'_, WindowsMedia>,
    lease: Lease,
) -> MediaResult<()> {
    if let Some(player) = state.remove(&lease) {
        tauri::async_runtime::spawn_blocking(move || player.stop())
            .await
            .map_err(|_| BAD_BRIDGE)?;
    }
    Ok(())
}

#[tauri::command]
pub(crate) async fn windows_native_media_control(
    ticket: String,
    peer: String,
    operation: String,
    session: String,
    generation: String,
    body: Vec<u8>,
) -> MediaResult<Value> {
    require_gate()?;
    validate_target(&peer, &ticket)?;
    match operation.as_str() {
        "/request" if session.is_empty() && generation.is_empty() && body.is_empty() => {}
        "/state" if valid_id(&session) && generation.is_empty() && body.is_empty() => {}
        // user:“断连或结束时向电脑更新日志”+(测试会话可在停止请求中附带一份小型报告)。
        "/stop" if valid_id(&session) && generation.is_empty() && body.len() <= 4096 => {}
        "/click"
            if valid_id(&session)
                && (1..=4096).contains(&body.len())
                && (valid_id(&generation) || (generation.is_empty() && display_only(&body))) => {}
        _ => return Err("无效的远控请求".to_owned()),
    }
    tauri::async_runtime::spawn_blocking(move || {
        let mut child = spawn("windows-media-control")?;
        let request = (|| -> MediaResult<Value> {
            let mut stdin = child.process.stdin.take().ok_or(BAD_BRIDGE)?;
            write_request(
                &mut stdin,
                &json!({ "ticket": ticket, "peer": peer, "operation": operation,
                "session": session, "generation": generation, "body": body }),
            )?;
            drop(stdin);
            let stdout = child.process.stdout.take().ok_or(BAD_BRIDGE)?;
            read_result(&mut BufReader::new(stdout))
        })();
        stop_child(&mut child);
        request
    })
    .await
    .map_err(|_| BAD_BRIDGE.to_owned())?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn handles_binary_and_bounds_without_accepting_logs_as_a_frame() {
        let handshake = b"[sunday-p2p] using 2 custom relay(s)\r\nSUNDAY_MEDIA_V2 {\"ok\":true}\n";
        assert_eq!(
            read_result::<Value>(&mut &handshake[..]).unwrap()["ok"],
            true
        );
        assert!(read_result::<Value>(&mut &b"bad\nSUNDAY_MEDIA_V2 {}\n"[..]).is_err());
        assert_eq!(
            read_packet(&mut &b"\x00\x00\x00\x04SCV2"[..]).unwrap(),
            b"SCV2"
        );
        assert_eq!(read_packet(&mut &b"\x00\x00\x00\x00"[..]).unwrap(), b"");
        assert!(read_packet(&mut &b"\xff\xff\xff\xff"[..]).is_err());
        assert!(read_packet(&mut &b"\x00\x00\x00\x06no"[..]).is_err());
    }
}
