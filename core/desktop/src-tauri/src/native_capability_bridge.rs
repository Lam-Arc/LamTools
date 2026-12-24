use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    io::{Read, Write},
    net::{TcpListener, TcpStream},
    sync::{Mutex, OnceLock},
    time::Duration,
};
use tauri::Manager;

// Internal sidecar channel only. The sole public HTTP endpoint remains Core.
// Its unguessable, per-host capability is passed only to that child process.
const MAX_FRAME: usize = 1024 * 1024;
#[derive(Clone)]
pub(crate) struct Endpoint {
    pub port: u16,
    pub token: String,
}

#[derive(Clone, Deserialize)]
struct Request {
    token: String,
    operation: String,
    body: Value,
}
#[derive(Deserialize)]
struct SendBody {
    path: String,
    #[serde(default)]
    ticket: String,
    name: Option<String>,
    #[serde(rename = "expectedPeer")]
    expected_peer: Option<String>,
}

const PAIRING_TICKET_OPERATION: &str = "library.transfer.pairing_ticket";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PairingTicketBody {
    renew: Option<bool>,
}

#[derive(Deserialize)]
struct TransferBody {
    id: String,
}

#[derive(Serialize)]
struct Reply {
    result: Option<Value>,
    error: Option<String>,
}

fn read_frame(stream: &mut TcpStream) -> Result<Vec<u8>, String> {
    let mut size = [0; 4];
    stream.read_exact(&mut size).map_err(|e| e.to_string())?;
    let n = u32::from_be_bytes(size) as usize;
    if n == 0 || n > MAX_FRAME {
        return Err("Invalid native capability frame".into());
    }
    let mut bytes = vec![0; n];
    stream.read_exact(&mut bytes).map_err(|e| e.to_string())?;
    Ok(bytes)
}
fn reply(stream: &mut TcpStream, result: Result<Value, String>) -> Result<(), String> {
    let envelope = match result {
        Ok(v) => Reply { result: Some(v), error: None },
        Err(e) => Reply { result: None, error: Some(e) },
    };
    let bytes = serde_json::to_vec(&envelope).map_err(|e| e.to_string())?;
    if bytes.len() > MAX_FRAME { return Err("Native response too large".into()); }
    stream.write_all(&(bytes.len() as u32).to_be_bytes()).map_err(|e| e.to_string())?;
    stream.write_all(&bytes).map_err(|e| e.to_string())
}
fn authenticated(a: &str, b: &str) -> bool {
    if a.len() != b.len() { return false; }
    a.bytes().zip(b.bytes()).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}
fn execute(app: &tauri::AppHandle, request: Request, token: &str) -> Result<Value, String> {
    if !authenticated(&request.token, token) {
        return Err("Native capability authentication failed".into());
    }
    let state = app.state::<crate::p2p_host::P2pHostState>();
    match request.operation.as_str() {
        "library.transfer.status" => Ok(crate::p2p_host::snapshot_now(state.inner())),
        PAIRING_TICKET_OPERATION => {
            let body: PairingTicketBody = serde_json::from_value(request.body).map_err(|e| e.to_string())?;
            // Use the owning Core address, never an address supplied by the API caller.
            let base = crate::get_api_base(app.state::<crate::BackendState>())?;
            crate::p2p_host::pairing_ticket(&base, body.renew, state.inner())
        }
        "library.transfer.send" => {
            let b: SendBody = serde_json::from_value(request.body).map_err(|e| e.to_string())?;
            crate::p2p_host::p2p_send_file(state, b.path, b.ticket, b.name, b.expected_peer)
        }
        "library.transfer.retry" => {
            let b: TransferBody = serde_json::from_value(request.body).map_err(|e| e.to_string())?;
            crate::p2p_host::p2p_retry_transfer(state, b.id)
        }
        "library.transfer.cancel" => {
            let b: TransferBody = serde_json::from_value(request.body).map_err(|e| e.to_string())?;
            crate::p2p_host::p2p_cancel_transfer(state, b.id)
        }
        _ => Err("Native capability unavailable".into()),
    }
}

pub(crate) fn start(app: tauri::AppHandle) -> Result<Endpoint, String> {
    static SLOT: OnceLock<Mutex<Option<Endpoint>>> = OnceLock::new();
    let mut slot = SLOT.get_or_init(|| Mutex::new(None)).lock().map_err(|_| "Bridge lock failed")?;
    if let Some(existing) = slot.as_ref() { return Ok(existing.clone()); }
    let listener = TcpListener::bind(("127.0.0.1", 0)).map_err(|e| e.to_string())?;
    let port = listener.local_addr().map_err(|e| e.to_string())?.port();
    let mut random = [0u8; 32];
    getrandom::fill(&mut random).map_err(|e| e.to_string())?;
    let token: String = random.iter().map(|b| format!("{b:02x}")).collect();
    let service_token = token.clone();
    std::thread::Builder::new().name("sunday-capability-bridge".into()).spawn(move || {
        for stream in listener.incoming() {
            let Ok(mut stream) = stream else { continue; };
            let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
            let _ = stream.set_write_timeout(Some(Duration::from_secs(5)));
            let request = read_frame(&mut stream)
                .and_then(|bytes| serde_json::from_slice::<Request>(&bytes).map_err(|e| e.to_string()));
            if let Ok(request) = &request {
                if request.operation == PAIRING_TICKET_OPERATION && authenticated(&request.token, &service_token) {
                    // A first start may take 30 seconds. Do not stall transfer status,
                    // cancel or send requests behind that same real P2P startup.
                    let app = app.clone();
                    let token = service_token.clone();
                    let request = request.clone();
                    let _ = std::thread::Builder::new().name("sunday-pairing-ticket".into()).spawn(move || {
                        let _ = reply(&mut stream, execute(&app, request, &token));
                    });
                    continue;
                }
            }
            let result = request.and_then(|request| execute(&app, request, &service_token));
            let _ = reply(&mut stream, result);
        }
    }).map_err(|e| e.to_string())?;
    let endpoint = Endpoint { port, token };
    *slot = Some(endpoint.clone());
    Ok(endpoint)
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pairing_ticket_request_defaults_and_renewal() {
        let current: PairingTicketBody = serde_json::from_value(serde_json::json!({})).unwrap();
        assert_eq!(current.renew, None);
        let renewal: PairingTicketBody = serde_json::from_value(serde_json::json!({"renew": true})).unwrap();
        assert_eq!(renewal.renew, Some(true));
        assert!(serde_json::from_value::<PairingTicketBody>(serde_json::json!({"renew":"yes"})).is_err());
        assert!(serde_json::from_value::<PairingTicketBody>(serde_json::json!({"apiBase":"http://127.0.0.1:1234"})).is_err());
    }

    #[test]
    fn native_bridge_frames_and_token_checks() {
        let token = "a".repeat(64);
        assert!(authenticated(&token, &token));
        assert!(!authenticated(&token, &"b".repeat(64)));
        assert!(!authenticated(&token, "a"));
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let address = listener.local_addr().unwrap();
        let worker = std::thread::spawn(move || {
            let (mut socket, _) = listener.accept().unwrap();
            let raw = read_frame(&mut socket).unwrap();
            let request: Request = serde_json::from_slice(&raw).unwrap();
            assert_eq!(request.operation, "library.transfer.status");
            // Exercise the real native transfer state, not a parallel book.
            let snapshot = crate::p2p_host::snapshot_now(&crate::p2p_host::P2pHostState::default());
            reply(&mut socket, Ok(snapshot)).unwrap();
        });
        let mut client = TcpStream::connect(address).unwrap();
        let raw = serde_json::to_vec(&serde_json::json!({
            "token": token, "operation": "library.transfer.status", "body": {}
        })).unwrap();
        client.write_all(&(raw.len() as u32).to_be_bytes()).unwrap();
        client.write_all(&raw).unwrap();
        let response: Value = serde_json::from_slice(&read_frame(&mut client).unwrap()).unwrap();
        assert!(response["result"]["transfers"].is_array());
        assert!(response["result"]["received"].is_array());
        worker.join().unwrap();
    }
}
