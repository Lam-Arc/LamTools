// (真实 HTTP 验证仅发往本机私有路由，拒绝跨主机与重定向。)
#[path = "../src/native_local_models/http.rs"]
mod bridge;

use serde_json::json;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpListener;
use std::thread;

#[test]
fn only_trusted_core_roots_receive_the_desktop_token() {
    for url in [
        "http://localhost:1245",
        "https://provider.example",
        "http://127.0.0.1:1234@invalid",
        "http://127.0.0.1:1234/path",
        "http://127.0.0.1:1234?query",
    ] {
        assert_eq!(bridge::request(url, json!({})).unwrap_err(), "仅限本机服务");
    }
    assert_eq!(bridge::token().unwrap().len(), 64);
    assert_eq!(bridge::token(), bridge::token());
}

#[test]
fn roundtrip_uses_the_correct_route_and_stops_on_redirect() {
    for redirect in [false, true] {
        let server = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = server.local_addr().unwrap();
        let serve = thread::spawn(move || {
            let (mut stream, _) = server.accept().unwrap();
            let mut reader = BufReader::new(&stream);
            let mut line = String::new();
            reader.read_line(&mut line).unwrap();
            assert!(line.starts_with("POST /api/core/local-models HTTP/"));
            let mut verified = false;
            let mut length = 0;
            loop {
                line.clear();
                assert!(reader.read_line(&mut line).unwrap() > 0);
                if line.trim().is_empty() {
                    break;
                }
                let (name, value) = line.split_once(':').unwrap();
                if name.eq_ignore_ascii_case("X-Sunday-Models") {
                    verified = value.trim() == bridge::token().unwrap();
                }
                if name.eq_ignore_ascii_case("Content-Length") {
                    length = value.trim().parse::<usize>().unwrap();
                }
            }
            assert!(verified);
            if length > 0 {
                let mut body = vec![0; length];
                std::io::Read::read_exact(&mut reader, &mut body).unwrap();
                assert_eq!(
                    serde_json::from_slice::<serde_json::Value>(&body).unwrap(),
                    json!({"action":"status"})
                );
            }
            let body = r#"{"busy":false}"#;
            if redirect {
                write!(stream, "HTTP/1.1 307 Temporary Redirect\r\nLocation: http://{address}/redirect\r\nContent-Length: 0\r\nConnection: close\r\n\r\n").unwrap();
            } else {
                write!(stream, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len()).unwrap();
            }
        });
        let output = bridge::request(&format!("http://{address}"), json!({"action":"status"}));
        serve.join().unwrap();
        if redirect {
            assert!(output.is_err());
        } else {
            assert_eq!(output.unwrap(), json!({"busy":false}));
        }
    }
}

#[test]
fn status_transport_failure_is_reported_without_claiming_the_model_stopped() {
    use std::time::Duration;
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    let server = thread::spawn(move || {
        let (_stream, _) = listener.accept().unwrap();
        thread::sleep(Duration::from_millis(180));
    });
    let message = bridge::request_with_timeout(
        &format!("http://{address}"),
        json!({"action":"status"}),
        Duration::from_millis(40),
    )
    .unwrap_err();
    server.join().unwrap();
    assert!(message.contains("超时"), "{message}");
    assert!(!message.contains("重启"));
    assert!(!message.contains("已停止"));

    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    drop(listener);
    let message = bridge::request_with_timeout(
        &format!("http://{address}"),
        json!({"action":"status"}),
        Duration::from_secs(1),
    )
    .unwrap_err();
    // Windows may report a closed loopback port as a deadline instead of an immediate refusal.
    assert!(
        message.contains("连接") || message.contains("超时"),
        "{message}"
    );
    assert!(!message.contains("重启"));
}

#[test]
fn native_response_contract_errors_identify_operation_without_payload() {
    let test_cases = [
        (
            json!({"action":"library_transfer", "ref":"private-path"}),
            json!({"ref":"private-path"}),
            Some("library_transfer"),
            "missing",
        ),
        (
            json!({"action":"read_aloud", "request":{"kind":"preferences_get", "text":"private-text"}}),
            json!({"preferences":{}}),
            Some("read_aloud/preferences_get"),
            "missing",
        ),
        (
            json!({"action":"dictation", "request":{"kind":"feed", "pcm":"private-audio"}}),
            json!({"busy":null}),
            Some("dictation/feed"),
            "invalid",
        ),
        (
            json!({"action":"private-action", "request":{"kind":"private-kind"}}),
            json!({}),
            Some("unknown-operation"),
            "missing",
        ),
        (
            json!({"action":"read_aloud", "request":{"kind":"private-kind"}}),
            json!({}),
            Some("read_aloud/unknown-kind"),
            "missing",
        ),
        (
            json!({"action":"library_remove"}),
            json!({"error":"fixture domain error"}),
            None,
            "domain",
        ),
        (
            json!({"action":"library_connect"}),
            json!({"busy":false,"imported":["fixture-ref"]}),
            None,
            "valid",
        ),
    ];
    for (payload, reply, operation, tag) in test_cases {
        let server = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = server.local_addr().unwrap();
        let response = reply.to_string();
        let serve = thread::spawn(move || {
            let (mut stream, _) = server.accept().unwrap();
            let mut reader = BufReader::new(&stream);
            let mut length = 0;
            loop {
                let mut line = String::new();
                assert!(reader.read_line(&mut line).unwrap() > 0);
                if line.trim().is_empty() {
                    break;
                }
                if let Some((name, value)) = line.split_once(':') {
                    if name.eq_ignore_ascii_case("Content-Length") {
                        length = value.trim().parse::<usize>().unwrap();
                    }
                }
            }
            let mut body = vec![0; length];
            std::io::Read::read_exact(&mut reader, &mut body).unwrap();
            write!(stream, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{response}", response.len()).unwrap();
        });
        let result = bridge::request(&format!("http://{address}"), payload);
        serve.join().unwrap();
        if tag == "valid" {
            assert_eq!(result.unwrap(), reply);
            continue;
        }
        let error = result.unwrap_err();
        if let Some(label) = operation {
            assert!(error.contains(label), "{error}");
        }
        match tag {
            "missing" => assert!(error.contains("\u{7f3a}\u{5c11} busy"), "{error}"),
            "invalid" => assert!(
                error.contains("\u{7c7b}\u{578b}\u{65e0}\u{6548}"),
                "{error}"
            ),
            "domain" => assert_eq!(error, "fixture domain error"),
            _ => unreachable!(),
        }
        assert!(!error.contains("private-"), "{error}");
    }
}
