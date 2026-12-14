pub(super) use self::stdio::{control, view};
mod stdio {
    use anyhow::{bail, Context, Result};
    use base64::{engine::general_purpose::STANDARD as B64, Engine};
    use serde::Deserialize;
    use serde_json::{json, Value};
    use std::{
        io::{self, BufRead, Write},
        path::Path,
        time::Duration,
    };
    use sunday_p2p::{
        decode_ticket,
        iroh::{EndpointAddr, EndpointId},
        native_media_wire::{MediaId, PaintReceipt, ViewerPipe},
        Client, Identity,
    };
    use tokio::time::timeout;

    const LIMIT: usize = 2 * 1024 * 1024 + 33;
    const MAX_LINE: usize = 28 * 1024;
    const DEADLINE: Duration = Duration::from_secs(8);
    const GATE: &str = "SUNDAY_ENABLE_NATIVE_MEDIA_CANDIDATE";

    #[derive(Deserialize)]
    struct Pinned {
        peer: String,
        ticket: String,
    }

    impl Pinned {
        fn address(&self) -> Result<EndpointAddr> {
            if !valid_peer(&self.peer)
                || !self.ticket.starts_with("sunday1:")
                || self.ticket.len() > 8192
            {
                bail!("invalid paired device");
            }
            let address = decode_ticket(&self.ticket).context("invalid paired device")?;
            if address.id.to_string() != self.peer {
                bail!("paired device changed");
            }
            Ok(address)
        }
    }

    #[derive(Deserialize)]
    struct ViewOpen {
        #[serde(flatten)]
        pinned: Pinned,
        session: String,
    }

    #[derive(Deserialize)]
    struct Control {
        #[serde(flatten)]
        pinned: Pinned,
        operation: String,
        session: String,
        generation: String,
        body: Vec<u8>,
    }

    #[derive(Deserialize)]
    #[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
    enum MediaCommand {
        Next,
        Close,
        Drawn { receipt: String },
    }

    fn valid_peer(value: &str) -> bool {
        value.len() == 64
            && value
                .bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    }

    fn identity(dir: &Path) -> Result<Identity> {
        if std::env::var(GATE).ok().as_deref() != Some("1") {
            bail!("native media disabled");
        }
        // This component may use the installed paired identity, but does not bootstrap one.
        let key = std::fs::read_to_string(dir.join("p2p-identity.key"))
            .context("pair this device first")?;
        if key.trim().len() != 64 || !key.trim().bytes().all(|b| b.is_ascii_hexdigit()) {
            bail!("invalid existing pairing identity");
        }
        Identity::load_or_create(dir)
    }

    fn receive<T: serde::de::DeserializeOwned>(reader: &mut impl BufRead) -> Result<Option<T>> {
        let mut raw = Vec::new();
        let count = std::io::Read::take(reader, MAX_LINE as u64 + 1).read_until(b'\n', &mut raw)?;
        if count == 0 {
            return Ok(None);
        }
        if count > MAX_LINE || raw.last() != Some(&b'\n') {
            bail!("invalid media command");
        }
        Ok(Some(serde_json::from_slice(&raw)?))
    }

    fn packet(writer: &mut impl Write, data: &[u8]) -> Result<()> {
        if data.len() > LIMIT {
            bail!("invalid media packet length");
        }
        writer.write_all(&(data.len() as u32).to_be_bytes())?;
        writer.write_all(data)?;
        writer.flush()?;
        Ok(())
    }

    fn result(writer: &mut impl Write, value: &Value) -> Result<()> {
        writeln!(writer, "SUNDAY_MEDIA_V2 {}", serde_json::to_string(value)?)?;
        writer.flush()?;
        Ok(())
    }

    pub(crate) async fn view(dir: &Path) -> Result<()> {
        let mut reader = io::stdin().lock();
        let open = receive::<ViewOpen>(&mut reader)?.context("missing viewer scope")?;
        let address = open.pinned.address()?;
        let peer: EndpointId = address.id;
        let session = MediaId::parse(&open.session).context("invalid viewer session")?;
        let endpoint = timeout(DEADLINE, identity(dir)?.endpoint()).await??;
        let mut pipe = timeout(
            DEADLINE,
            ViewerPipe::open(&endpoint, address, peer, session),
        )
        .await??;
        let mut writer = io::stdout().lock();
        result(
            &mut writer,
            &json!({ "peer": open.pinned.peer, "session": open.session, "generation": pipe.generation.as_str() }),
        )?;
        while let Some(command) = receive::<MediaCommand>(&mut reader)? {
            match command {
                MediaCommand::Next => {
                    match timeout(DEADLINE, pipe.next_frame()).await {
                        Ok(Ok(bytes)) => packet(&mut writer, &bytes)?,
                        Ok(Err(error)) if !error.is::<sunday_p2p::native_media_wire::MediaTransportInterrupted>() => return Err(error),
                        _ => {
                            packet(&mut writer, &[])?; // Explicit end-of-media boundary.
                            break;
                        }
                    }
                }
                MediaCommand::Close => {
                    packet(&mut writer, &[])?;
                    break;
                }
                MediaCommand::Drawn { receipt } => {
                    let receipt =
                        PaintReceipt::from_hex(&receipt).context("invalid paint receipt")?;
                    let accepted = timeout(DEADLINE, pipe.drawn(receipt)).await??;
                    packet(&mut writer, &[u8::from(accepted)])?;
                }
            }
        }
        Ok(())
    }

    pub(crate) async fn control(dir: &Path) -> Result<()> {
        let mut reader = io::stdin().lock();
        let cmd = receive::<Control>(&mut reader)?.context("missing control command")?;
        cmd.pinned.address()?;
        let (method, path, headers) = controls(&cmd)?;
        let endpoint = timeout(DEADLINE, identity(dir)?.endpoint()).await??;
        let client = timeout(
            DEADLINE,
            Client::dial(&endpoint, &cmd.pinned.ticket, &super::super::hostname()),
        )
        .await??;
        if client.peer != cmd.pinned.peer {
            bail!("paired device changed");
        }
        let reply = timeout(DEADLINE, client.call("core_http", json!({
            "method": method, "path": path, "headers": headers, "body_b64": B64.encode(cmd.body),
        }))).await??;
        let status = reply["status"]
            .as_u64()
            .filter(|n| (100..=599).contains(n))
            .context("invalid control response")?;
        let encoded = reply["body_b64"]
            .as_str()
            .filter(|s| s.len() <= 8192)
            .context("invalid control response body")?;
        let data = B64.decode(encoded)?;
        result(&mut io::stdout(), &json!({"status": status, "body": data}))
    }

    fn controls(cmd: &Control) -> Result<(&'static str, &'static str, Value)> {
        let mut headers = json!({});
        if cmd.operation != "/request" {
            MediaId::parse(&cmd.session).context("invalid remote session")?;
            headers["X-Sunday-Remote-Session"] = json!(cmd.session);
        } else if !cmd.session.is_empty() {
            bail!("request must start without a recovered session");
        }
        if cmd.operation == "/click" {
            if cmd.body.is_empty() || cmd.body.len() > 4096 {
                bail!("invalid control body");
            }
            let data: Value = serde_json::from_slice(&cmd.body)?;
            let display = matches!(
                data.get("op").and_then(Value::as_str),
                Some("display" | "displays")
            );
            if !display || !cmd.generation.is_empty() {
                MediaId::parse(&cmd.generation).context("invalid media generation")?;
                headers["X-Sunday-Video-Generation"] = json!(cmd.generation);
            }
            headers["Content-Type"] = json!("application/json");
        } else if cmd.operation == "/stop" && cmd.generation.is_empty() && !cmd.body.is_empty() {
            if cmd.body.len() > 4096 {
                bail!("invalid diagnostic body");
            }
            headers["Content-Type"] = json!("application/json");
        } else if !cmd.generation.is_empty() || !cmd.body.is_empty() {
            bail!("unexpected control fields");
        }
        let (method, path) = match cmd.operation.as_str() {
            "/request" => ("POST", "/native-remote-desktop/request"),
            "/state" => ("GET", "/native-remote-desktop/state"),
            "/click" => ("POST", "/native-remote-desktop/click"),
            "/stop" => ("POST", "/native-remote-desktop/stop"),
            _ => bail!("unsupported remote control operation"),
        };
        Ok((method, path, headers))
    }

    #[cfg(test)]
    mod tests {
        use super::*;
        #[test]
        fn control_contract_only_addresses_existing_native_sessions() {
            let mut req = Control {
                pinned: Pinned {
                    peer: String::new(),
                    ticket: String::new(),
                },
                operation: "/request".into(),
                session: String::new(),
                generation: String::new(),
                body: vec![],
            };
            assert_eq!(controls(&req).unwrap().1, "/native-remote-desktop/request");
            req.operation = "/frame".into();
            req.session = "AAAAAAAAAAAAAAAAAAAAAA".into();
            assert!(controls(&req).is_err());
            req.operation = "/click".into();
            req.body = b"{}".to_vec();
            assert!(controls(&req).is_err());
            req.generation = "AQEBAQEBAQEBAQEBAQEBAQ".into();
            let (_, path, headers) = controls(&req).unwrap();
            assert_eq!(path, "/native-remote-desktop/click");
            assert_eq!(headers["X-Sunday-Remote-Session"], req.session);
            assert_eq!(headers["X-Sunday-Video-Generation"], req.generation);

            req.operation = "/stop".into();
            req.generation.clear();
            req.body = br#"{"reason":"closed","windows":[]}"#.to_vec();
            let (method, path, headers) = controls(&req).unwrap();
            assert_eq!((method, path), ("POST", "/native-remote-desktop/stop"));
            assert_eq!(headers["Content-Type"], "application/json");
            assert!(headers.get("X-Sunday-Video-Generation").is_none());
            req.body.resize(4097, 0);
            assert!(controls(&req).is_err());
        }
    }
}
