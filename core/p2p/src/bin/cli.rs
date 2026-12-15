//! A tiny driver for the transport.
//!
//! user:“先打通两台设备之间的真实连接与远程会话，再完善设备管理和交互体验”+(这个
//! 命令就是"真实连接"的最小可验证入口：一台服务，一台连上去问一个问题)。

use std::io::BufRead;
use std::path::PathBuf;
use std::sync::Arc;

use anyhow::{bail, Context, Result};
use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use sunday_p2p::pair::{self, PairingGrants};
use sunday_p2p::{Client, Identity, PathKind, ServerLink, StatusEvent, TrustStore};
use sunday_p2p::link::ServerHandshake;
use tokio::sync::Mutex;

#[cfg(windows)]
mod windows_media_viewer;
#[cfg(windows)]
mod wallpaper_thumbnail;
#[cfg(all(target_os = "windows", target_arch = "x86_64"))]
mod crossdesk_owner;

#[tokio::main]
async fn main() -> Result<()> {
    let mut args = std::env::args().skip(1);
    match args.next().as_deref() {
        Some("serve") => serve(args.collect()).await,
        Some("call") => call(args.collect()).await,
        #[cfg(windows)]
        Some("windows-media-viewer") => {
            let flags = parse(args.collect())?;
            windows_media_viewer::view(&flags.dir).await.map_err(|_| anyhow::anyhow!("Windows native viewer ended"))
        }
        #[cfg(windows)]
        Some("windows-media-control") => {
            let flags = parse(args.collect())?;
            windows_media_viewer::control(&flags.dir).await.map_err(|_| anyhow::anyhow!("Windows native control failed"))
        }
        Some("qr") => qr(args.collect()),
        Some("scan") => scan(args.collect()),
        Some("devices") => devices(args.collect()),
        Some("pending") => pending(args.collect()),
        Some("confirm") => confirm(args.collect()),
        Some("reject") => reject(args.collect()),
        Some("revoke") => revoke(args.collect()),
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        Some("grant-remote-control") => grant_remote_control(args.collect()),
        Some("revoke-remote-control") => revoke_remote_control(args.collect()),
        Some("grant-clipboard") => change_remote_clipboard(args.collect(), true),
        Some("revoke-clipboard") => change_remote_clipboard(args.collect(), false),
        Some("grant-invite-share") => change_invite_share(args.collect(), true),
        Some("revoke-invite-share") => change_invite_share(args.collect(), false),
        Some("allow") => allow(args.collect()),
        Some("watch") => watch(args.collect()).await,
        Some("send") => send(args.collect()).await,
        Some("desktop-id") => {
            let flags = parse(args.collect())?;
            println!("{}", Identity::load_or_create(&flags.dir)?.secret().public());
            Ok(())
        }
        _ => {
            println!("{}", USAGE);
            Ok(())
        }
    }
}

// user:“验收：打印的 USAGE 里出现 qr 和 scan”+(帮助文本必须列出所有子命令，否则按帮助
// 判断二进制能力会得出"没有二维码功能"的错误结论)。
const USAGE: &str = "sunday-p2p serve --dir <dir> --name <name> [--receive <dir>]\n\
                     sunday-p2p send --dir <dir> --ticket <ticket> --file <path> [--as <filename>]\n\
                     sunday-p2p call --dir <dir> --name <name> --ticket <ticket> [--method ping] [--params '{}']\n\
                     sunday-p2p qr --ticket <ticket>\n\
                     sunday-p2p scan --file <image>\n\
                     sunday-p2p devices --dir <dir>\n\
                     sunday-p2p desktop-id --dir <dir>\n\
                     sunday-p2p revoke --dir <dir> --id <device>\n\
                     sunday-p2p watch --dir <dir> --ticket <ticket> [--core-port <port>] [--repeat <seconds>] [--attempts <n>]
                                        [--thread <id>] [--send-key <idempotency-key>] [--send-method ping] [--send-params '{}']";

/// 每条状态既打旧格式（别的脚本还在读），也打一条带版本前缀的结构化行。
///
/// user:“SESSION 依赖解析子进程 stdout 文本（弱契约）→ 改为结构化状态通道”+(宿主以后只
/// 认这一行：字段名固定、带版本号，加字段不会再变成「界面一直显示没连上」)。
fn status(event: StatusEvent) {
    use std::io::Write as _;
    print!("{}", event.render());
    let _ = std::io::stdout().flush();
}

struct Flags {
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    original_owner: Option<Arc<crossdesk_owner::WindowsBroker>>,
    dir: PathBuf,
    name: String,
    ticket: String,
    method: String,
    params: String,
    core_port: u16,
    core_token: String,
    watch: u64,
    /// 连上之后每隔一秒再调一次，用来验证撤权对活跃连接当场生效。
    repeat: u64,
    file: String,
    /// `revoke --id` 要移除的设备。
    id: String,
    request_id: String,
    allow_remote_control: bool,
    /// `watch` 最多重连几次。
    attempts: u32,
    /// `watch` 在看哪条会话（重连后按会话查日志）。
    thread: String,
    /// 待发写操作的幂等键；空表示不发。
    send_key: String,
    /// 待发写操作的方法与参数。
    send_method: String,
    send_params: String,
    /// 上次进程里没收到回执的写（重启后连上先查状态）。
    restore_pending: Vec<String>,
    /// 发送时给对端的文件名（空表示沿用本地文件名）。
    ///
    /// 与 `--name` 分开：`--name` 是这台设备的显示名（握手用），`--as` 是文件对端看到的名字。
    as_name: String,
    transfer_id: Option<String>,
    /// 收到的文件落在哪（空表示用 `<dir>/received`）。
    ///
    /// user:“桌面端收到文件后落盘到约定目录（例如 <lam_home>/received/<日期>/）”+(传输
    /// 进程自己决定不了 lam_home 在哪，宿主用这个参数指过来；不指就落在传输进程自己的
    /// 数据目录下，开发与测试都能直接看到)。
    receive: String,
}

fn parse(args: Vec<String>) -> Result<Flags> {
    let mut flags = Flags {
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        original_owner: None,
        dir: PathBuf::from("."),
        name: hostname(),
        ticket: String::new(),
        method: "ping".to_owned(),
        params: "{}".to_owned(),
        core_port: 0,
        core_token: String::new(),
        watch: 0,
        repeat: 0,
        file: String::new(),
        id: String::new(),
        request_id: String::new(),
        allow_remote_control: false,
        attempts: 20,
        thread: String::new(),
        send_key: String::new(),
        send_method: "ping".to_owned(),
        send_params: "{}".to_owned(),
        restore_pending: Vec::new(),
        receive: String::new(),
        as_name: String::new(),
        transfer_id: None,
    };
    let mut iter = args.into_iter();
    while let Some(flag) = iter.next() {
        let mut value = || iter.next().context(format!("{flag} needs a value"));
        match flag.as_str() {
            "--dir" => flags.dir = PathBuf::from(value()?),
            "--name" => flags.name = value()?,
            "--ticket" => flags.ticket = value()?,
            "--method" => flags.method = value()?,
            "--params" => flags.params = value()?,
            "--core-port" => flags.core_port = value()?.parse()?,
            "--core-token" => flags.core_token = value()?,
            "--watch" => flags.watch = value()?.parse()?,
            "--repeat" => flags.repeat = value()?.parse()?,
            "--file" => flags.file = value()?,
            "--id" => flags.id = value()?,
            "--request-id" => flags.request_id = value()?,
            // An old sidecar refuses this before touching persisted trust.
            "--receipt-v2" => (),
            "--allow-remote-control" => flags.allow_remote_control = true,
            "--attempts" => flags.attempts = value()?.parse()?,
            "--thread" => flags.thread = value()?,
            "--send-key" => flags.send_key = value()?,
            "--send-method" => flags.send_method = value()?,
            "--send-params" => flags.send_params = value()?,
            "--restore-pending" => flags.restore_pending.push(value()?),
            "--receive" => flags.receive = value()?,
            "--as" => flags.as_name = value()?,
            "--transfer-id" => flags.transfer_id = Some(value()?),
            other => bail!("unknown flag {other}"),
        }
    }
    anyhow::ensure!(!flags.method.starts_with("crossdesk/") && !flags.send_method.starts_with("crossdesk/"),
                    "Original remote commands belong to the paired native owner");
    Ok(flags)
}

fn hostname() -> String {
    std::env::var("COMPUTERNAME")
        .or_else(|_| std::env::var("HOSTNAME"))
        .unwrap_or_else(|_| "device".to_owned())
}

/// Prints the ticket as an SVG QR code.
///
/// The desktop host does not link this crate: iroh pulls windows crates that clash with the
/// app's own, so the host asks this same binary for the image instead of growing a second
/// QR implementation.
fn qr(args: Vec<String>) -> Result<()> {
    let flags = parse(args)?;
    if flags.ticket.trim().is_empty() {
        bail!("--ticket is required");
    }
    print!("{}", sunday_p2p::ticket_qr_svg(&flags.ticket)?);
    Ok(())
}
/// Decodes a QR photo into the ticket it carries.
fn scan(args: Vec<String>) -> Result<()> {
    let flags = parse(args)?;
    if flags.file.trim().is_empty() {
        bail!("--file is required");
    }
    let ticket = sunday_p2p::scan_qr_file(std::path::Path::new(&flags.file))?;
    println!("{ticket}");
    Ok(())
}

/// 传输进程自己的日志：宿主不读管道时，这里仍然留下对端连接和中继状态。
///
/// user:“手机端远控电脑连接不稳定，频繁断连”+(以前没有时间戳，PEER / PEER-CLOSED 只能
/// 看出「很多次」，看不出间隔是 2 秒还是 2 分钟，也就分不清「正在用的时候断」和「切后台
/// 回来重连」；现在每行都带 UTC 时间)。
fn diary(dir: &std::path::Path, line: &str) {
    use std::io::Write;
    let stamp = clock();
    if let Ok(mut file) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join("p2p.log"))
    {
        let _ = writeln!(file, "{stamp} {line}");
        let _ = file.flush();
    }
}

/// `YYYY-MM-DD HH:MM:SSZ`，只用于读日志，不参与任何判断。
fn clock() -> String {
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|elapsed| elapsed.as_secs())
        .unwrap_or(0);
    let days = secs / 86_400;
    let rest = secs % 86_400;
    let (hour, minute, second) = (rest / 3600, (rest % 3600) / 60, rest % 60);
    // 民间日期换算（Howard Hinnant 的 days_from_civil 逆运算），只覆盖 1970 年之后。
    let z = days as i64 + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let year = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = if month <= 2 { year + 1 } else { year };
    format!("{year:04}-{month:02}-{day:02} {hour:02}:{minute:02}:{second:02}Z")
}

type OwnerDetached = Box<dyn FnOnce() + Send>;
#[derive(Clone, Copy, Eq, PartialEq)]
enum LocalPasswordAction { Read, Open, View }
type LocalPasswordSetup = Box<dyn Fn(u64, LocalPasswordAction) + Send>;
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum LocalCardVerb { Show, Refresh, Hide }
impl LocalCardVerb {
    fn as_str(self) -> &'static str {
        match self { Self::Show => "show", Self::Refresh => "refresh", Self::Hide => "hide" }
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
struct LocalCardRequest {
    is_editor: bool, roundtrip: u64, verb: LocalCardVerb, reveal: u64, owner_hwnd: u64,
    left: i32, top: i32, width: i32, height: i32,
}
fn parse_local_password_card(line: &str) -> Option<LocalCardRequest> { parse_local_password_plane(line,false) }
fn parse_local_password_plane(line: &str,is_editor:bool) -> Option<LocalCardRequest> {
    if line.len() > 160 || !line.is_ascii() { return None; }
    let mut s = line.split(' ');
    fn decimal<T: std::str::FromStr>(v: &str) -> Option<T> {
        if v.is_empty() || !v.bytes().all(|b| b.is_ascii_digit()) { return None; }
        v.parse().ok()
    }
    let roundtrip = decimal::<u64>(s.next()?)?;
    let verb=match (is_editor,s.next()?) {
        (false,"show")|(true,"edit")=>LocalCardVerb::Show,
        (_,"refresh")=>LocalCardVerb::Refresh,
        (false,"hide")|(true,"cancel")=>LocalCardVerb::Hide,
        _=>return None,
    };
    let reveal = decimal::<u64>(s.next()?)?;
    let owner_hwnd = decimal::<u64>(s.next()?)?;
    let left = decimal::<i32>(s.next()?)?;
    let top = decimal::<i32>(s.next()?)?;
    let width = decimal::<i32>(s.next()?)?;
    let height = decimal::<i32>(s.next()?)?;
    if s.next().is_some() || roundtrip == 0 || reveal == 0 { return None; }
    match verb {
        LocalCardVerb::Hide if owner_hwnd == 0 && left==0 && top==0 && width==0 && height==0 => {}
        LocalCardVerb::Show | LocalCardVerb::Refresh
            if owner_hwnd != 0 && left <= 4096 && top <= 4096 &&
                (if is_editor {(244..=640).contains(&width) && (144..=340).contains(&height)}
            else {(96..=560).contains(&width) && (24..=96).contains(&height)}) => {}
        _ => return None,
    }
    Some(LocalCardRequest { is_editor, roundtrip,verb,reveal,owner_hwnd,left,top,width,height})
}
type LocalPasswordCardAction = Box<dyn Fn(LocalCardRequest) + Send>;
type LocalWallpaperRead = Box<dyn Fn(u64) + Send>;

fn read_desktop_commands(
    input: impl BufRead,
    renew: tokio::sync::mpsc::Sender<bool>,
    cancel: Option<tokio::sync::mpsc::Sender<String>>,
    mut desktop: impl FnMut(u64, String, Option<String>),
    phone_files: Option<tokio::sync::mpsc::Sender<sunday_p2p_status::PhoneFileCommand>>,
    owner_detached: Option<OwnerDetached>,
    local_password_setup: Option<LocalPasswordSetup>,
    local_wallpaper_read: Option<LocalWallpaperRead>,
    local_password_card: Option<LocalPasswordCardAction>,
) {
    for line in input.lines().map_while(Result::ok) {
        if line == "renew-ticket" || line == "rotate-consumed-ticket" {
            let _ = renew.blocking_send(line == "renew-ticket");
        } else if let (Some(value), Some(cancel)) = (line.strip_prefix("cancel-receive "), &cancel)
        {
            if let Ok(id) = serde_json::from_str::<String>(value) {
                let _ = cancel.blocking_send(id);
            }
        } else if let (Some(command), Some(phone_files)) = (line.strip_prefix("ordinary-file-to-phone "), &phone_files) {
            if let Ok(job) = serde_json::from_str::<sunday_p2p_status::PhoneFileCommand>(command) {
                let _ = phone_files.blocking_send(job);
            }
        } else if let Some(command) = line.strip_prefix("crossdesk-local-password-v1 ") {
            // Desktop parent pipe only. No endpoint, password, identity, or
            // network RPC shares this vocabulary.
            if let Some(callback) = &local_password_setup {
                if let Some((action, id)) = command.split_once(' ') {
                    if let Ok(request) = id.parse::<u64>() {
                        if request == 0 { continue; }
                        let action = match action {
                            "read" => LocalPasswordAction::Read, "open" => LocalPasswordAction::Open,
                            "view" => LocalPasswordAction::View, _ => continue,
                        };
                        callback(request, action);
                    }
                }
            }
        } else if let Some(fields) = line.strip_prefix("crossdesk-local-password-card-v1 ") {
            if let Some(parsed) = parse_local_password_card(fields) {
                if let Some(callback) = &local_password_card { callback(parsed); }
                else { println!("CROSSDESK-PASSWORD-CARD-V1 {} unsupported",parsed.roundtrip); }
            }
        } else if let Some(fields) = line.strip_prefix("crossdesk-local-password-editor-v1 ") {
            if let Some(parsed) = parse_local_password_plane(fields, true) {
                if let Some(callback) = &local_password_card { callback(parsed); }
                else { println!("CROSSDESK-PASSWORD-EDITOR-V1 {} unsupported",parsed.roundtrip); }
            }
        } else if let Some(id) = line.strip_prefix("desktop-local-wallpaper-v1 ") {
            if let (Some(callback), Ok(request)) = (&local_wallpaper_read, id.parse::<u64>()) {
                if request != 0 { callback(request); }
            }
        } else if let Some(command) = line.strip_prefix("desktop-connect ") {
            if let Ok((request, peer, invite)) = serde_json::from_str::<(u64, String, Option<String>)>(command) {
                desktop(request, peer, invite);
            } else if let Ok((request, peer)) = serde_json::from_str::<(u64, String)>(command) {
                desktop(request, peer, None);
            }
        }
    }
    if let Some(close) = owner_detached { close(); }
}

#[cfg(test)]
#[test]
fn only_renew_commands_request_a_new_pairing_code() {
    // user:“三项全做”+(桌面的重新生成请求进入运行中的传输进程，其他输入不触发换码)。
    let (send, mut receive) = tokio::sync::mpsc::channel(2);
    read_desktop_commands(&b"other\r\nrenew-ticket\r\nrotate-consumed-ticket\r\n"[..], send, None, |_, _, _| {}, None, None, None, None, None);
    assert_eq!(receive.try_recv(), Ok(true));
    assert_eq!(receive.try_recv(), Ok(false));
    assert_eq!(
        receive.try_recv(),
        Err(tokio::sync::mpsc::error::TryRecvError::Disconnected)
    );
}

#[test]
fn remote_repair_desktop_cancel_command_preserves_the_transfer_id() {
    let (renew, _renew_requests) = tokio::sync::mpsc::channel(1);
    let (cancel, mut requests) = tokio::sync::mpsc::channel(2);
    read_desktop_commands(
        &b"cancel-receive broken\ncancel-receive \"original-id\"\n"[..],
        renew,
        Some(cancel),
        |_, _, _| {},
        None,
        None,
        None,
        None,
        None,
    );
    assert_eq!(requests.try_recv().unwrap(), "original-id");
    assert!(requests.try_recv().is_err());
}

#[test]
fn ordinary_file_command_keeps_the_phone_identity_and_selected_source() {
    use sunday_p2p_status::PhoneFileCommand;
    let (renew, _renew_rx) = tokio::sync::mpsc::channel(1);
    let (send, mut files) = tokio::sync::mpsc::channel(2);
    let choice = PhoneFileCommand::Send {
        id: "synthetic-job".into(), peer: "authenticated-phone".into(),
        source: PathBuf::from("C:/fixture/synthetic.bin"), name: "合成.bin".into(),
    };
    let encoded = serde_json::to_string(&choice).unwrap();
    let line = format!("ordinary-file-to-phone {encoded}\n");
    read_desktop_commands(line.as_bytes(), renew, None, |_,_,_| {}, Some(send), None, None, None, None);
    assert_eq!(files.try_recv().unwrap(), choice);
    assert!(files.try_recv().is_err());
}

#[test]
fn local_password_card_pipe_is_geometry_only_and_fails_closed() {
    let show=parse_local_password_card("1 show 2 3 24 25 180 36").unwrap();
    assert_eq!(show.verb.as_str(),"show");
    assert_eq!((show.roundtrip,show.reveal,show.owner_hwnd),(1,2,3));
    assert!(parse_local_password_card("2 hide 2 0 0 0 0 0").is_some());
    for bad in ["1 show 2 3 24 25 180 36 extra","1 show 2 3 -1 25 180 36",
        "1 show 2 3 24 25 5000 36","0 show 2 3 24 25 180 36","1 hide 2 3 0 0 0 0",
        "1 refresh 2 3 24 25 180 6","1 password 2 0 0 0 0 0","+1 show 2 3 24 25 180 36"] {
        assert!(parse_local_password_card(bad).is_none());
    }
}

#[test]
fn local_password_editor_uses_its_own_geometry_and_no_text() {
    let a=parse_local_password_plane("2 edit 7 4 3 4 244 144",true).unwrap();
    assert!(a.is_editor);
    assert_eq!(a.reveal,7);
    assert!(parse_local_password_plane("3 cancel 7 0 0 0 0 0",true).is_some());
    assert!(parse_local_password_plane("4 refresh 7 4 3 4 640 340",true).is_some());
    for bad in ["1 show 7 4 3 4 260 160","2 edit 7 4 3 4 243 144","3 edit 7 4 3 4 244 143",
                "1 edit 7 4 3 4 640 341","3 cancel 7 4 0 0 0 0","2 edit 7 4 3 4 244 144 extra"] {
        assert!(parse_local_password_plane(bad,true).is_none());
    }
    assert!(parse_local_password_card("2 edit 7 4 3 4 244 144").is_none());
}

mod ordinary_file_to_phone;

#[cfg(windows)]
mod native_media_host;

async fn serve(args: Vec<String>) -> Result<()> {
    #[allow(unused_mut)]
    let mut flags = parse(args)?;
    let original_backend = std::env::var("SUNDAY_REMOTE_BACKEND").as_deref() == Ok("crossdesk-original");
    #[cfg(not(all(target_os = "windows", target_arch = "x86_64")))]
    if original_backend { bail!("Original native host is not packaged on this platform"); }
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    if original_backend {
        // This qualification host must be explicitly launched by its local
        // owner with its own bundled receipt and a fresh project profile.
        let ((host, port), tunnel, deployment) = crossdesk_owner::project_endpoint()?;
        let profile = PathBuf::from(std::env::var_os("SUNDAY_CROSSDESK_PROFILE").context("Missing original host profile")?);
        anyhow::ensure!(flags.core_port != 0
            && std::env::var("SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN").is_ok_and(|v| !v.is_empty()),
            "CrossDesk requires the current private Core pairing bridge");
        let native = sunday_p2p::crossdesk_windows::CrossDeskWindowsHost::start_in_deployment(
            &profile, &host, port, deployment)?;
        flags.original_owner = Some(crossdesk_owner::WindowsBroker::start(native, flags.core_port, &flags.core_token,
            std::env::var("SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN").context("Missing local bridge")?, tunnel, deployment, flags.dir.clone())?);
    }
    let identity = Identity::load_or_create(&flags.dir)?;
    #[cfg(windows)]
    let native_media = !original_backend && native_media_host::enabled() && flags.core_port != 0
        && std::env::var("SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN").is_ok_and(|v| !v.is_empty());
    #[cfg(windows)]
    let bind = {
        let mut protocols = vec![sunday_p2p::ALPN.to_vec()];
        if native_media {
            protocols.push(sunday_p2p::native_media_wire::MEDIA_ALPN.to_vec());
        } else if !original_backend && !native_media_host::enabled() {
            protocols.push(sunday_p2p::remote_desktop::ALPN.to_vec());
        }
        identity.endpoint_with_protocols(protocols)
    };
    #[cfg(not(windows))]
    let bind = identity.endpoint();
    let startup = tokio::time::timeout(std::time::Duration::from_secs(15), bind)
        .await
        .context("传输端点初始化超时，请检查本机网络")
        .and_then(std::convert::identity);
    let endpoint = match startup {
        Ok(endpoint) => endpoint,
        Err(error) => {
            status(StatusEvent::StartupFailed { message: error.to_string() });
            return Err(error);
        }
    };
    // 出票前等中继就绪，否则票据里只有当时的局域网地址。
    let addr = sunday_p2p::dialable_addr(&endpoint, std::time::Duration::from_secs(10)).await;
    // user:“用过即失效”+(一次性记录和可信名单一样落在自己的目录里，进程重启也记得)。
    let (trust, grants, ticket) = {
        let _state = pair::state_lock(&flags.dir)?;
        let mut trust = TrustStore::load(&flags.dir)?;
        let mut grants = PairingGrants::load(&flags.dir)?;
        grants.finish_decisions(&mut trust)?;
        let ticket = grants.current_invitation(&addr, pair::now(), false)?;
        (Arc::new(Mutex::new(trust)), Arc::new(Mutex::new(grants)), ticket)
    };
    // This marker belongs only to a successfully started original owner.
    // No capability is inferred from installed files or legacy environment toggles.
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    if flags.original_owner.is_some() {
        println!("CROSSDESK-LOCAL-GRANT-V1");
    }
    println!("NAME {}", flags.name);
    println!("ID {}", endpoint.id());
    println!("TICKET {}", ticket.text);
    println!("EXPIRES {}", ticket.expires_at);
    status(StatusEvent::Ticket {
        ticket: ticket.text.clone(),
        expires_at: ticket.expires_at,
    });
    // A long-lived code is a local pairing credential, not a diagnostic value.
    diary(&flags.dir, "PAIRING INVITE READY");
    for line in sunday_p2p::relay_summary(&endpoint) {
        println!("RELAY {line}");
        status(StatusEvent::Relay {
            summary: line.clone(),
        });
        diary(&flags.dir, &format!("RELAY {line}"));
    }
    let receive_transfers = sunday_p2p::transfer::ReceiveTransfers::default();
    let phones = ordinary_file_to_phone::Phones::default();
    let (phone_files_pipe, mut phone_jobs) = tokio::sync::mpsc::channel(16);
    let outgoing = phones.clone();
    tokio::spawn(async move {
        while let Some(job) = phone_jobs.recv().await { outgoing.dispatch(job); }
    });
    let (cancel, mut cancel_requests) = tokio::sync::mpsc::channel::<String>(32);
    let cancellations = receive_transfers.clone();
    tokio::spawn(async move {
        while let Some(id) = cancel_requests.recv().await {
            let _ = cancellations.cancel_receiving(&id);
        }
    });
    // User-initiated replacement, or rotate after a committed single use.
    // Address changes don't invalidate a still-unused invitation.
    {
        let endpoint = endpoint.clone();
        let grants = Arc::clone(&grants);
        let mut current = ticket.text.clone();
        let (renew, mut renew_requests) = tokio::sync::mpsc::channel(4);
        #[cfg(windows)]
        let desktop = {
            let mut legacy = desktop_commands(endpoint.clone());
            move |request, peer, invite| if !original_backend { legacy(request, peer, invite); }
        };
        #[cfg(not(windows))]
        let desktop = |_: u64, _: String, _: Option<String>| {};
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        let owner_detached: Option<OwnerDetached> = flags.original_owner.clone().map(|owner|
            Box::new(move ||owner.close()) as OwnerDetached);
        #[cfg(not(all(target_os = "windows", target_arch = "x86_64")))]
        let owner_detached: Option<OwnerDetached> = None;
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        let local_password_setup: Option<LocalPasswordSetup> = flags.original_owner.clone().map(|owner|
            Box::new(move |request, action| owner.reply_to_local_password_setup(request, action)) as LocalPasswordSetup);
        #[cfg(not(all(target_os = "windows", target_arch = "x86_64")))]
        let local_password_setup: Option<LocalPasswordSetup> = None;
        #[cfg(windows)]
        let local_wallpaper_read: Option<LocalWallpaperRead> = {
            let runtime = tokio::runtime::Handle::current();
            Some(Box::new(move |request| {
                runtime.spawn(async move {
                    let reply = wallpaper_thumbnail::for_local_owner().await.unwrap_or(serde_json::Value::Null);
                    // Private reply: the desktop owner consumes this before log/status routing.
                    println!("DESKTOP-WALLPAPER-V1 {} {}", request, reply);
                });
            }))
        };
        #[cfg(not(windows))]
        let local_wallpaper_read: Option<LocalWallpaperRead> = None;
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        let local_password_card: Option<LocalPasswordCardAction> = flags.original_owner.clone().map(|owner|
            Box::new(move |action| owner.reply_to_local_password_card(action)) as LocalPasswordCardAction);
        #[cfg(not(all(target_os = "windows", target_arch = "x86_64")))]
        let local_password_card: Option<LocalPasswordCardAction> = None;
        std::thread::spawn(move || read_desktop_commands(std::io::stdin().lock(), renew,
            Some(cancel), desktop, Some(phone_files_pipe), owner_detached, local_password_setup, local_wallpaper_read, local_password_card));
        tokio::spawn(async move {
            while let Some(replace) = renew_requests.recv().await {
                let result = {
                    let mut guard = grants.lock().await;
                    (|| {
                        let _state = guard.directory().context("pairing state has no directory")
                            .and_then(pair::state_lock)?;
                        guard.reload_if_stale()?;
                        guard.current_invitation(&endpoint.addr(), pair::now(), replace)
                    })()
                };
                let fresh = match result {
                    Ok(fresh) => fresh,
                    Err(error) => {
                        eprintln!("[sunday-p2p] cannot refresh pairing invitation: {error}");
                        continue;
                    }
                };
                if fresh.text == current {
                    continue;
                }
                current = fresh.text.clone();
                println!("TICKET {}", fresh.text);
                println!("EXPIRES {}", fresh.expires_at);
                status(StatusEvent::Ticket { ticket: fresh.text, expires_at: fresh.expires_at });
            }
        });
    }
    println!("READY");

    let sweep_transfers = receive_transfers.clone();
    tokio::spawn(async move {
        let mut sweep = tokio::time::interval(std::time::Duration::from_secs(30));
        loop {
            sweep.tick().await;
            sweep_transfers.sweep_stale();
        }
    });
    let flags = Arc::new(flags);
    let handshake_slots = Arc::new(tokio::sync::Semaphore::new(16));
    #[cfg(windows)]
    let desktop_slots = Arc::new(tokio::sync::Semaphore::new(4));
    #[cfg(windows)]
    let native_media_slots = native_media_host::MediaSlots::default();
    #[cfg(windows)]
    let native_media_profile = if native_media {
        native_media_host::MediaProfile::configured(endpoint.id())
    } else {
        native_media_host::MediaProfile::Encoded
    };
    #[cfg(windows)]
    let native_media_admissions = Arc::new(tokio::sync::Semaphore::new(4));
    let peer_events = Arc::new(std::sync::Mutex::new(std::collections::HashMap::new()));
    loop {
        let permit = Arc::clone(&handshake_slots).acquire_owned().await?;
        let Some(incoming) = endpoint.accept().await else { return Ok(()) };
        let endpoint = endpoint.clone();
        let flags = Arc::clone(&flags);
        let trust = Arc::clone(&trust);
        let grants = Arc::clone(&grants);
        let transfers = receive_transfers.clone();
        let peer_events = Arc::clone(&peer_events);
        let phones = phones.clone();
        #[cfg(windows)]
        let desktop_slots = Arc::clone(&desktop_slots);
        #[cfg(windows)]
        let native_media_slots = native_media_slots.clone();
        #[cfg(windows)]
        let native_media_profile = native_media_profile.clone();
        #[cfg(windows)]
        let native_media_admissions = Arc::clone(&native_media_admissions);
        tokio::spawn(async move {
            // (远桌连接复用 Sunday M 的监听、中继和设备密钥)。
            let handshake = async {
                let connection = incoming.await.context("handshake failed")?;
                #[cfg(windows)]
                if native_media && connection.alpn() == sunday_p2p::native_media_wire::MEDIA_ALPN {
                    if let Ok(slot) = native_media_admissions.try_acquire_owned() {
                        let dir = flags.dir.clone();
                        let (port, token) = (flags.core_port, flags.core_token.clone());
                        let bridge = std::env::var("SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN").unwrap_or_default();
                        tokio::spawn(async move {
                            let _ = native_media_host::serve_profile(connection, &dir, port, &token, &bridge,
                                                              &native_media_slots, Some(slot), native_media_profile).await;
                        });
                    }
                    return Ok(None);
                }
                #[cfg(windows)]
                if connection.alpn() == sunday_p2p::remote_desktop::ALPN {
                    if !experimental_rdp_enabled() {
                        return Ok(None);
                    }
                    if let Ok(slot) = desktop_slots.try_acquire_owned() {
                        let dir = flags.dir.clone();
                        tokio::spawn(async move {
                            let _slot = slot;
                            let _ = sunday_p2p::remote_desktop::serve(connection, &dir).await;
                        });
                    }
                    return Ok(None);
                }
                let phase = ServerLink::handshake_with_approval(&endpoint, connection, trust, Arc::clone(&grants), &flags.name).await?;
                match phase {
                    ServerHandshake::Ready(link) if !link.trusted => {
                        // Rejected legacy links still drain under the original admission permit.
                        serve_peer(link, &endpoint, flags.clone(), transfers.clone(), peer_events.clone(), phones.clone(), Arc::clone(&grants)).await;
                        Ok(None)
                    }
                    phase => Ok(Some(phase)),
                }
            };
            match finish_handshake(permit, std::time::Duration::from_secs(12), handshake).await {
                Ok(Some(ServerHandshake::Ready(link))) => serve_peer(link, &endpoint, flags, transfers, peer_events, phones, grants).await,
                Ok(Some(ServerHandshake::Waiting(waiting))) => match waiting.finish().await {
                    Ok(link) => serve_peer(link, &endpoint, flags, transfers, peer_events, phones, grants).await,
                    Err(_) => {} // Expired/closed pre-admission streams cannot reach Core.
                },
                Ok(None) => {},
                Err(error) => {
                    let line = format!("ACCEPT ERROR {error:#}");
                    eprintln!("{line}");
                    diary(&flags.dir, &line);
                }
            }
        });
    }
}

#[cfg(windows)]
fn experimental_rdp_enabled() -> bool {
    std::env::var("SUNDAY_ENABLE_EXPERIMENTAL_RDP").ok().as_deref() == Some("1")
}

#[cfg(windows)]
fn desktop_commands(endpoint: sunday_p2p::iroh::Endpoint) -> impl FnMut(u64, String, Option<String>) {
    let tasks = Arc::new(tokio::sync::Semaphore::new(1));
    let runtime = tokio::runtime::Handle::current();
    move |request, peer, invite| {
        if !experimental_rdp_enabled() {
            status(StatusEvent::DesktopOpened {
                request, error: Some("Windows RDP 实验未启用".into()),
            });
            return;
        }
        let Ok(slot) = tasks.clone().try_acquire_owned() else {
            status(StatusEvent::DesktopOpened { request, error: Some("请先关闭当前远程桌面窗口".into()) });
            return;
        };
        let endpoint = endpoint.clone();
        runtime.spawn(async move {
            let _slot = slot;
            let result = match peer.parse() {
                Ok(peer) => sunday_p2p::remote_desktop::open(&endpoint, peer, invite.as_deref()).await,
                Err(_) => Err(anyhow::anyhow!("请输入有效的设备地址")),
            };
            match result {
                Ok(session) => {
                    status(StatusEvent::DesktopOpened { request, error: None });
                    let _ = session.await;
                }
                Err(error) => status(StatusEvent::DesktopOpened { request, error: Some(error.to_string()) }),
            }
        });
    }
}

// user:“全修”+(慢握手有截止时间，连接一旦完成握手便释放并发名额)。
async fn finish_handshake<T>(
    permit: tokio::sync::OwnedSemaphorePermit,
    timeout: std::time::Duration,
    handshake: impl std::future::Future<Output = Result<T>>,
) -> Result<T> {
    let result = tokio::time::timeout(timeout, handshake).await;
    drop(permit);
    result.context("设备握手超时")?
}

#[tokio::test]
async fn remote_repair_slow_handshake_does_not_block_another_device() {
    use std::time::Duration;
    let slots = Arc::new(tokio::sync::Semaphore::new(2));
    let slow = Arc::clone(&slots).acquire_owned().await.unwrap();
    let fast = Arc::clone(&slots).acquire_owned().await.unwrap();
    let slow = tokio::spawn(finish_handshake(
        slow,
        Duration::from_millis(60),
        std::future::pending::<Result<()>>(),
    ));
    assert_eq!(
        finish_handshake(fast, Duration::from_secs(1), async { Ok(42) })
            .await
            .unwrap(),
        42
    );
    assert!(slow.await.unwrap().is_err());
    assert_eq!(slots.available_permits(), 2);
}

#[tokio::test]
async fn invitation_preview_routes_the_same_single_invitation_on_authenticated_loopback() -> Result<()> {
    use sunday_p2p::iroh::{endpoint::presets, Endpoint, EndpointAddr, RelayMode};
    use std::{net::Ipv4Addr, time::Duration};
    tokio::time::timeout(Duration::from_secs(12), async {
        let dir = PathBuf::from(std::env::var_os("SUNDAY_INVITE_TEST_DIR")
            .context("explicit synthetic test directory required")?)
            .join(pair::new_nonce());
        std::fs::create_dir_all(&dir)?;
        let local = || {
            Endpoint::builder(presets::Minimal).relay_mode(RelayMode::Disabled)
                .clear_ip_transports().bind_addr((Ipv4Addr::LOCALHOST, 0))
        };
        let server = local()?.alpns(vec![sunday_p2p::ALPN.to_vec()]).bind().await?;
        let caller = local()?.bind().await?;
        let address = EndpointAddr::new(server.id()).with_ip_addr(server.bound_sockets()[0]);
        let server_id = server.id().to_string();
        let caller_id = caller.id().to_string();
        let mut store = TrustStore::load(&dir)?;
        store.trust(&caller_id, "Synthetic requesting tablet");
        assert!(store.set_remote_control(&caller_id, true)); // Explicitly not invite permission.
        store.save()?;
        let mut initial_grants = PairingGrants::load(&dir)?;
        let original = initial_grants.current_invitation(&address, pair::now(), false)?;
        let grants = Arc::new(Mutex::new(initial_grants));
        let admission = Arc::new(Mutex::new(store));
        let flags = Arc::new(parse(vec!["--dir".into(), dir.to_string_lossy().into_owned(),
            "--name".into(), "Synthetic issuing PC".into()])?);
        let accept_server = server.clone();
        let accept_grants = Arc::clone(&grants);
        let serve = tokio::spawn(async move {
            let link = ServerLink::accept(&accept_server, admission, Arc::clone(&accept_grants),
                "Synthetic issuing PC").await?.context("missing loopback link")?;
            if !link.trusted { bail!("expected authenticated loopback peer"); }
            serve_peer(link, &accept_server, flags, sunday_p2p::transfer::ReceiveTransfers::default(),
                PeerEvents::default(), ordinary_file_to_phone::Phones::default(), accept_grants).await;
            Ok::<_, anyhow::Error>(())
        });
        let resume = sunday_p2p::encode_ticket(&address)?;
        let client = Client::dial(&caller, &resume, "Synthetic requesting tablet").await?;
        let request = || client.call_with_timeout(pair::INVITE_SHARE_METHOD, serde_json::json!({}), Duration::from_secs(2));
        let permission = || vec!["--dir".into(), dir.to_string_lossy().into_owned(), "--id".into(), caller_id.clone()];

        let denied = request().await?;
        // Do not use assert_eq! with a possible ticket in either value.
        anyhow::ensure!(denied == serde_json::json!({"state":"permission_required"}), "remote-control-only access must be denied");
        change_invite_share(permission(), true)?;
        for _ in 0..2 {
            let round = request().await?;
            anyhow::ensure!(round["state"] == "ready"
                && round["issuer"].as_str() == Some(server_id.as_str())
                && round["ticket"].as_str() == Some(original.text.as_str())
                && round["expiresAt"].as_u64() == Some(original.expires_at), "preview must match the issuer's single local invitation");
        }
        anyhow::ensure!(client.call_with_timeout(pair::INVITE_SHARE_METHOD,
            serde_json::json!({"unexpected":true}), Duration::from_secs(2)).await.is_err(), "scope must be empty");
        {
            // Simulate the existing add-device confirmation after a third
            // synthetic device scans. Use exactly the production nonce/receipt.
            let mut state = grants.lock().await;
            let _disk = pair::state_lock(&dir)?;
            let mut trust = TrustStore::load(&dir)?;
            let joining_id = sunday_p2p::iroh::SecretKey::generate().public().to_string();
            let now = pair::now();
            assert_eq!(state.request(&original.nonce, &joining_id, "Synthetic new device", original.expires_at, now), pair::PairingRequest::Waiting);
            let decision = state.pending_for(&joining_id).context("missing confirmation")?.request_id.clone();
            anyhow::ensure!(state.decide(&mut trust, &joining_id, &decision, true, now)?.is_some(), "single confirmation must consume the published code");
        }
        let consumed = request().await?;
        anyhow::ensure!(consumed == serde_json::json!({"state":"not_ready"}), "consumed invitation must be absent");
        {
            let mut state = grants.lock().await;
            let _disk = pair::state_lock(&dir)?;
            let next = state.current_invitation(&address, pair::now(), false)?;
            anyhow::ensure!(next.text != original.text, "only the original consumer can rotate the shared code");
        }
        let rotated = request().await?;
        anyhow::ensure!(rotated["state"] == "ready" && rotated["ticket"].as_str() != Some(original.text.as_str()), "old code must never reappear");
        change_invite_share(permission(), false)?;
        let withdrawn = request().await?;
        anyhow::ensure!(withdrawn == serde_json::json!({"state":"permission_required"}), "withdrawal must take effect on the already-open link");
        serve.abort();
        caller.close().await;
        server.close().await;
        Ok(())
    }).await.context("synthetic invitation verification timeout")?
}

type ThreadState = Arc<std::sync::Mutex<sunday_p2p::events::ThreadCursors>>;
type PeerEvents = Arc<std::sync::Mutex<std::collections::HashMap<String, ThreadState>>>;
type CoreBridge = Arc<Mutex<Option<Arc<sunday_p2p::rpc::CoreRpc>>>>;

fn remember_thread(cursor: &ThreadState, params: &serde_json::Value, recover: bool) {
    let Some(thread) = params
        .get("thread_id")
        .or_else(|| params.get("threadId"))
        .and_then(|value| value.as_str())
    else {
        return;
    };
    let seq = params
        .get("last_seen_seq")
        .or_else(|| params.get("lastSeenSeq"))
        .and_then(|value| value.as_u64());
    let mut cursor = cursor.lock().unwrap_or_else(|error| error.into_inner());
    if recover && seq.is_some() {
        cursor.rewind(thread, seq.unwrap_or_default());
    } else {
        cursor.track(thread, seq.unwrap_or_default());
    }
}

async fn ensure_core_bridge(
    rpc: &CoreBridge,
    cursor: &ThreadState,
    core_port: u16,
    token: &str,
) -> Result<Arc<sunday_p2p::rpc::CoreRpc>> {
    if core_port == 0 {
        bail!("这台设备没有配置 Core 端口");
    }
    let mut current = rpc.lock().await;
    if let Some(bridge) = current.as_ref().filter(|bridge| !bridge.is_dead()) {
        return Ok(bridge.clone());
    }
    let thread = cursor
        .lock()
        .unwrap_or_else(|error| error.into_inner())
        .active()
        .map(str::to_owned);
    let bridge = tokio::time::timeout(
        std::time::Duration::from_secs(12),
        sunday_p2p::rpc::CoreRpc::connect_from(core_port, token, 0, thread.as_deref()),
    )
    .await
    .context("Core 握手超时")??;
    let bridge = Arc::new(bridge);
    *current = Some(bridge.clone());
    Ok(bridge)
}

// user:“全修”+(新连接和 Core 通道重建时逐会话补齐日志，发送成功后才更新位点)。
async fn forward_core_events(
    send: Arc<Mutex<iroh::endpoint::SendStream>>,
    closed: Arc<Mutex<bool>>,
    rpc: CoreBridge,
    cursor: ThreadState,
    mut ready: tokio::sync::watch::Receiver<bool>,
    port: u16,
    token: String,
) {
    use std::time::Duration;
    let tick = Duration::from_millis(500);
    while !*ready.borrow_and_update() {
        if ready.changed().await.is_err() {
            return;
        }
    }
    while !*closed.lock().await {
        let bridge = match ensure_core_bridge(&rpc, &cursor, port, &token).await {
            Ok(bridge) => bridge,
            Err(_) => {
                tokio::time::sleep(tick).await;
                continue;
            }
        };
        let mut events = bridge.subscribe_events();
        loop {
            let positions = cursor
                .lock()
                .unwrap_or_else(|error| error.into_inner())
                .positions();
            let mut retry_replay = false;
            // Core 的每个 WebSocket 只订阅一条会话。用独立的连接回放，避免把当前会话切走。
            let replay = if positions.is_empty() {
                None
            } else {
                match tokio::time::timeout(
                    Duration::from_secs(12),
                    sunday_p2p::rpc::CoreRpc::connect(port, &token),
                )
                .await
                {
                    Ok(Ok(replay)) => Some(replay),
                    _ => {
                        tokio::time::sleep(tick).await;
                        break;
                    }
                }
            };
            for (thread, seq) in positions {
                if *closed.lock().await {
                    return;
                }
                let replay = replay.as_ref().expect("positions require a replay bridge");
                let result = sunday_p2p::events::replay_thread(
                    &thread,
                    seq,
                    |query| replay.call("thread/resume", query),
                    |event| async {
                        let method = event
                            .get("method")
                            .and_then(|value| value.as_str())
                            .unwrap_or("core/event")
                            .to_owned();
                        forward_core_event(&send, &cursor, &method, event).await
                    },
                )
                .await;
                if let Err(error) = result {
                    if error.is::<EventWriteFailed>() {
                        return;
                    }
                    if error.to_string() != "thread not found" {
                        retry_replay = true;
                    }
                }
            }
            if retry_replay {
                tokio::time::sleep(tick).await;
                break;
            }
            drop(replay);
            loop {
                if *closed.lock().await {
                    return;
                }
                if bridge.is_dead() {
                    break;
                }
                match tokio::time::timeout(tick, events.recv()).await {
                    Err(_) => continue,
                    Ok(Err(tokio::sync::broadcast::error::RecvError::Lagged(_))) => break,
                    Ok(Err(tokio::sync::broadcast::error::RecvError::Closed)) => break,
                    Ok(Ok(event)) => {
                        let Some(method) = event.get("method").and_then(|value| value.as_str())
                        else {
                            continue;
                        };
                        let params = event["params"].clone();
                        if forward_core_event(&send, &cursor, method, params)
                            .await
                            .is_err()
                        {
                            return;
                        }
                    }
                }
            }
            if bridge.is_dead() {
                break;
            }
        }
    }
}

#[derive(Debug)]
struct EventWriteFailed;
impl std::fmt::Display for EventWriteFailed {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str("无法转发 Core 事件")
    }
}
impl std::error::Error for EventWriteFailed {}

async fn forward_core_event(
    send: &Arc<Mutex<iroh::endpoint::SendStream>>,
    cursor: &ThreadState,
    method: &str,
    params: serde_json::Value,
) -> Result<()> {
    // (远端的大快照通知降为补漏信号，不与正常消息争抢写入)。
    let (method, params) = if method == "thread/snapshot" && serde_json::to_vec(&params)?.len() > 512 * 1024 {
        ("thread/gap", serde_json::json!({
            "thread_id": params["thread_id"], "through_seq": params["snapshot_seq"], "reason": "large_snapshot",
        }))
    } else {
        (method, params)
    };
    if cursor
        .lock()
        .unwrap_or_else(|error| error.into_inner())
        .already_delivered(method, &params)
    {
        return Ok(());
    }
    if !matches!(
        tokio::time::timeout(
            std::time::Duration::from_secs(30),
            sunday_p2p::link::write_event(send, method, params.clone()),
        )
        .await,
        Ok(Ok(()))
    ) {
        let _ = send.lock().await.reset(0u32.into());
        return Err(EventWriteFailed.into());
    }
    cursor
        .lock()
        .unwrap_or_else(|error| error.into_inner())
        .delivered(method, &params);
    Ok(())
}

async fn serve_peer(
    link: ServerLink,
    _owned_endpoint: &iroh::Endpoint,
    flags: Arc<Flags>,
    receive_transfers: sunday_p2p::transfer::ReceiveTransfers,
    peer_events: PeerEvents,
    phones: ordinary_file_to_phone::Phones,
    invite_grants: Arc<Mutex<PairingGrants>>,
) {
    let invite_issuer = _owned_endpoint.id().to_string();
    // (状态日志逐条连接关联，包括同一设备重连时尚未收尾的连接)。
    use std::sync::atomic::{AtomicU64, Ordering};
    static NEXT_LINK: AtomicU64 = AtomicU64::new(1);
    let link_id = (u64::from(std::process::id()) << 32) + NEXT_LINK.fetch_add(1, Ordering::Relaxed);
    let path = link.path();
    println!(
        "PEER {} trusted={} path={}",
        link.peer,
        link.trusted,
        path.as_str()
    );
    diary(
        &flags.dir,
        &format!(
            "PEER {} trusted={} path={}",
            link.peer,
            link.trusted,
            path.as_str()
        ),
    );
    let target = link.file_push_target();
    let receives_ordinary_files = target.is_some();
    let _file_link = link.trusted.then(|| phones.add(link.peer.clone(), link_id, target));
    status(StatusEvent::Peer {
        peer: link.peer.clone(),
        link_id,
        name: link.peer_name.clone(),
        trusted: link.trusted,
        receives_ordinary_files,
        path: path.as_str().to_owned(),
    });
    // 打洞可能在握手之后几秒才成功，路径会变：用事件流报变化，不轮询。
    if link.trusted {
        let peer = link.peer.clone();
        let dir = flags.dir.clone();
        let log_dir = dir.clone();
        link.watch_path(move |kind: PathKind, rtt_ms: u64| {
            println!("PATH {} path={} rtt={}ms", peer, kind.as_str(), rtt_ms);
            let line = format!("PATH {} path={} rtt={}ms", peer, kind.as_str(), rtt_ms);
            status(StatusEvent::Path {
                peer: peer.clone(),
                link_id,
                path: kind.as_str().to_owned(),
                rtt_ms,
            });
            diary(&log_dir, &line);
        });
    }
    if !link.trusted {
        // (电脑仍需确认；
        // 正常结束本次握手，避免客户端丢失待确认或拒绝的提示，不继续提供任何远程方法)。
        println!("PEER-REJECTED {}", link.peer);
        diary(&flags.dir, &format!("PEER-REJECTED {}", link.peer));
        status(StatusEvent::PeerClosed {
            peer: link.peer.clone(),
            link_id,
            reason: "device_rejected".to_owned(),
        });
        link.finish_denial().await;
        return;
    }
    // 每来一台设备就起一条事件泵：Core 的通知按帧推回给对端。
    let log_dir = flags.dir.clone();
    let name = flags.name.clone();
    let core_port = flags.core_port;
    let core_token = flags.core_token.clone();
    let rpc = Arc::new(Mutex::new(None));
    // user:“桌面端收到文件后落盘到约定目录（例如 <lam_home>/received/<日期>/）”+
    // (宿主用 `--receive` 指过来；不指就放在传输进程自己的数据目录下)。
    let receive_root = if flags.receive.is_empty() {
        flags.dir.join("received")
    } else {
        PathBuf::from(&flags.receive)
    };
    let closed = Arc::new(Mutex::new(false));
    let cursor = peer_events.lock().unwrap_or_else(|error| error.into_inner())
        .entry(link.peer.clone()).or_default().clone();
    let (ready, initialized) = tokio::sync::watch::channel(false);
    if core_port != 0 {
        tokio::spawn(forward_core_events(
            link.sender(), closed.clone(), rpc.clone(), cursor.clone(),
            initialized, core_port, core_token.clone(),
        ));
    }
    // 处理闭包里也要写日记（桥重建），给它一份自己的目录，别把外层的搬走。
    let handler_dir = log_dir.clone();
    // serve 接管了连接的读半边，连接本身也随它结束；对端 id 先留一份给日志。
    let peer = link.peer.clone();
    // user:“只有业务真正可用才显示「已连接电脑」”+(真的完成 initialize 才说明
    // 手机能读写会话；宿主只认这一行证据，不再靠「有设备 + Core 通」猜)。
    let session_peer = peer.clone();
    // user:“发送与接收都要有可观察进度（百分比或已传字节）”+(进度走既有的 event 帧，
    // 不新开一条通道；同时打一行结构化状态给宿主，界面不必解析中文)。
    let progress_send = link.sender();
    let progress_dir = log_dir.clone();
    let progress_peer = peer.clone();
    let progress_from = link.peer_name.clone();
    let trusted_peer = link.trusted;
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    let original_owner = flags.original_owner.clone();
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    let _signal_worker = original_owner.as_ref().and_then(|owner| {
        let port = owner.signal_port()?;
        let owner = Arc::clone(owner);
        let peer = peer.clone();
        link.serve_crossdesk_signal(port, Arc::new(move |session| owner.permits_signal(&peer, session)))
    });
    let sink: sunday_p2p::transfer::ProgressSink =
        Arc::new(move |progress: sunday_p2p::transfer::Progress| {
            println!(
                "TRANSFER {} {} {}% {}/{}",
                progress.direction,
                progress.name,
                progress.percent,
                progress.transferred,
                progress.total
            );
            status(StatusEvent::Transfer {
                transfer_id: progress.transfer_id.clone(),
                direction: progress.direction.clone(),
                name: progress.name.clone(),
                total: progress.total,
                transferred: progress.transferred,
                percent: progress.percent,
                state: progress.state.clone(),
                code: progress.code.clone(),
                message: progress.message.clone(),
                path: progress.path.clone(),
            });
            let body = serde_json::to_value(&progress).unwrap_or(serde_json::Value::Null);
            let send = Arc::clone(&progress_send);
            tokio::spawn(async move {
                let _ = sunday_p2p::link::write_event(
                    &send,
                    sunday_p2p::transfer::PROGRESS_EVENT,
                    body,
                )
                .await;
            });
            // user:“收到文件后落盘、登记为 artifact 条目、给出打开预览/所在文件夹的入口”+
            // (宿主只认 `received` 这一条来登记资料库：它带绝对路径与来源设备)。
            if progress.direction == "receive"
                && progress.state == "completed"
                && !progress.path.is_empty()
            {
                println!("RECEIVED {} {}", progress.name, progress.path);
                status(StatusEvent::Received {
                    transfer_id: progress.transfer_id.clone(),
                    path: progress.path.clone(),
                    name: progress.name.clone(),
                    size: progress.total,
                    peer: progress_peer.clone(),
                    from: progress_from.clone(),
                });
                diary(
                    &progress_dir,
                    &format!(
                        "RECEIVED {} {} {}",
                        progress.name, progress.total, progress.path
                    ),
                );
            }
        });
    let receiver = sunday_p2p::transfer::Receiver::for_peer(
        receive_root,
        trusted_peer,
        sink,
        receive_transfers,
        peer.clone(),
    );
    let receiver = Arc::new(receiver.with_desktop_inbox(flags.dir.clone()));
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    let end_original_owner = original_owner.clone();
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    let recovery_scope = original_owner.as_ref().filter(|_| trusted_peer).map(|owner| {
        owner.control_relay_owner(session_peer.clone(), link_id)
    });
    let handler = move |method: String, mut params: serde_json::Value| {
            let name = name.clone();
            let core_token = core_token.clone();
            let rpc = rpc.clone();
            let dir = handler_dir.clone();
            let session_peer = session_peer.clone();
            #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
            let original_owner = original_owner.clone();
            let ready = ready.clone();
            let cursor = Arc::clone(&cursor);
            let receiver = Arc::clone(&receiver);
            let phones = phones.clone();
            let invite_grants = Arc::clone(&invite_grants);
            let invite_issuer = invite_issuer.clone();
            async move {
                // user:“只允许已信任设备互传”+(这条连接在 `serve` 里每条调用前都已经复核
                // 撤权；`Receiver` 再按握手结论兜一道，未授权时连 offer 都不落盘——拒绝
                // 必须发生在写盘之前，否则「被拒绝」也已经在用户目录里留下痕迹)。
                if sunday_p2p::transfer::is_transfer_method(&method) {
                    return match receiver.handle(&method, &params) {
                        Ok(result) => Ok(result),
                        Err(error) => Err(sunday_p2p::transfer::as_anyhow(error)),
                    };
                }
                match method.as_str() {
                    pair::INVITE_SHARE_METHOD => {
                        anyhow::ensure!(trusted_peer && params.as_object().is_some_and(|object| object.is_empty()),
                            "invalid invite preview request");
                        invite_preview_reply(&invite_grants, &invite_issuer, &session_peer).await
                    }
                    "file-library/send-project-file" | "file-library/send-host-file" => {
                        anyhow::ensure!(trusted_peer && core_port != 0 && phones.receives_on(&session_peer, link_id),
                            "这台配对设备没有准备好收件");
                        let id = params.get("id").and_then(serde_json::Value::as_str)
                            .filter(|id| id.len() == 32 && id.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)))
                            .ok_or_else(|| anyhow::anyhow!("传输编号无效"))?.to_owned();
                        let path = params.get("path").and_then(serde_json::Value::as_str)
                            .filter(|value| !value.is_empty() && value.len() <= 4096)
                            .ok_or_else(|| anyhow::anyhow!("缺少文件路径"))?;
                        let input = if method == "file-library/send-host-file" {
                            serde_json::json!({"scope":"host", "path":path})
                        } else {
                            let project = params.get("project_id").and_then(serde_json::Value::as_str)
                                .filter(|value| !value.is_empty() && value.len() <= 128)
                                .ok_or_else(|| anyhow::anyhow!("缺少原件项目"))?;
                            serde_json::json!({"project_id":project, "path":path})
                        };
                        let body = serde_json::to_vec(&input)?;
                        let proof = std::env::var("SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN")
                            .context("电脑文件传输宿主未就绪")?;
                        let (status, _, answer) = tokio::task::spawn_blocking(move || {
                            sunday_p2p::proxy::call_core_raw(
                                "127.0.0.1", core_port, &core_token, "POST",
                                "/api/core/file-library/native/transfer-source",
                                &[("X-Sunday-Local-Host".to_owned(), proof), ("Content-Type".to_owned(), "application/json".to_owned())],
                                Some(body),
                            )
                        }).await??;
                        if status != 200 {
                            let problem: serde_json::Value = serde_json::from_slice(&answer).unwrap_or_default();
                            bail!("{}", problem["detail"].as_str().unwrap_or("电脑找不到可发送的文件"));
                        }
                        let answer: serde_json::Value = serde_json::from_slice(&answer)?;
                        let source = PathBuf::from(answer["source"].as_str().ok_or_else(|| anyhow::anyhow!("无效的原件回执"))?);
                        anyhow::ensure!(source.is_absolute() && phones.receives_on(&session_peer, link_id),
                            "工作设备已切换，未发起传输");
                        anyhow::ensure!(phones.dispatch(sunday_p2p_status::PhoneFileCommand::Send {
                            id: id.clone(), peer: session_peer, source,
                            name: answer["name"].as_str().unwrap_or("").to_owned(),
                        }), "传输暂未开始：请检查手机在线状态或等待上一笔完成");
                        Ok(serde_json::json!({"id": id, "requested": true}))
                    }
                    #[cfg(windows)]
                    "remote-desktop/wallpaper-thumbnail" => {
                        if !trusted_peer || !(params.is_null() || params.as_object().is_some_and(|o| o.is_empty())) {
                            bail!("Wallpaper thumbnail unavailable");
                        }
                        wallpaper_thumbnail::for_authorized_peer(dir, session_peer).await
                    }
                    "ping" => Ok(serde_json::json!({ "pong": true })),
                    "whoami" => Ok(serde_json::json!({ "device": name })),
                    "echo" => Ok(params),
                    // 界面在每条连接上都会先发一次 initialize，重载之后再发一次。
                    // 桥已经替它介绍过自己，这里把同一份答复还回去，而不是让 Core
                    // 以「Already initialized」拒掉界面后面所有 RPC。
                    "initialize" => {
                        remember_thread(&cursor, &params, !*ready.borrow());
                        let bridge = ensure_core_bridge(&rpc, &cursor, core_port, &core_token).await?;
                        ready.send_replace(true);
                        println!("SESSION {}", session_peer);
                        diary(&dir, &format!("SESSION {session_peer}"));
                        status(StatusEvent::Session { peer: session_peer.clone(), link_id });
                        Ok(bridge.initialize_result())
                    }
                    // 介绍完成的确认通知：Core 那边早就不需要了。
                    "initialized" => Ok(serde_json::json!({})),
                    // (走已配对的原生隧道保存脱敏诊断)。
                    "diagnostics/mobile-connection" => {
                        if !trusted_peer || core_port == 0 {
                            bail!("手机诊断日志接收不可用");
                        }
                        let body = serde_json::to_vec(&params)?;
                        if body.len() > 16 * 1024 {
                            bail!("手机诊断日志超过单批大小");
                        }
                        let (status, _, reply) = tokio::task::spawn_blocking(move || {
                            sunday_p2p::proxy::call_core_raw(
                                "127.0.0.1", core_port, &core_token, "POST",
                                "/api/core/diagnostics/mobile-connection",
                                &[("Content-Type".to_owned(), "application/json".to_owned())], Some(body),
                            )
                        }).await??;
                        if status != 200 {
                            bail!("手机诊断日志保存失败（{status}）");
                        }
                        Ok(serde_json::from_slice(&reply)?)
                    }
                    // Only the four closed native RPCs exist. The peer here
                    // comes from the authenticated Iroh handshake, never JSON.
                    // No administrative endpoint has any generic RPC form.
                    namespace if namespace.starts_with("crossdesk/") => {
                        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
                        if let Some(owner) = original_owner {
                            return owner.rpc(trusted_peer, link_id, &session_peer, namespace, &params).await;
                        }
                        bail!("Current native owner unavailable")
                    }
                    // 远程的 Core 调用：把 method/path 原样转给本机 Core。
                    "core_http" => {
                        if core_port == 0 {
                            bail!("这台设备没有配置 Core 端口");
                        }
                        let http = params
                            .get("method")
                            .and_then(|value| value.as_str())
                            .unwrap_or("GET")
                            .to_owned();
                        let path = params
                            .get("path")
                            .and_then(|value| value.as_str())
                            .unwrap_or("/")
                            .to_owned();
                        // user:“连上电脑了之后也没有出现项目”+(界面用相对路径 /projects，
                        // 本机通道在宿主里补了 /api/core 前缀，这条远程转发以前没有补，
                        // 于是电脑上每个这样的请求都是 404)。
                        anyhow::ensure!(http.bytes().all(|b|b.is_ascii_uppercase()) && !http.is_empty()
                            && path.starts_with('/') && !path.starts_with("//")
                            && !path.bytes().any(|b|b <= 0x20 || b==0x7f || b==b'\\'),
                            "Invalid Core request");
                        let path = if path.starts_with("/api/") {
                            path
                        } else {
                            format!("/api/core{path}")
                        };
                        // user:“远程模式下附件发不出去、图片预览是坏的”+(以前这条只带
                        // JSON 文本，multipart 和图片字节全被当文本毁掉；现在头与字节原样
                        // 透传，回答也按字节带回去)。
                        let mut headers: Vec<(String, String)> = params
                            .get("headers")
                            .and_then(|value| value.as_object())
                            .map(|map| {
                                map.iter()
                                    .filter_map(|(name, value)| {
                                        if ["x-sunday-local-host", "x-sunday-remote-bridge", "x-sunday-remote-peer", "x-sunday-file-caller"]
                                            .iter()
                                            .any(|key| name.trim().eq_ignore_ascii_case(key)) {
                                            return None;
                                        }
                                        let text = value.as_str()?;
                                        if name.is_empty() || !name.bytes().all(|b|b.is_ascii_alphanumeric() || b"-_".contains(&b))
                                            || text.bytes().any(|b|b < 0x20 || b==0x7f) { return None; }
                                        Some((name.clone(), text.to_owned()))
                                    })
                                    .collect()
                            })
                            .unwrap_or_default();
                        headers.push(("X-Sunday-File-Caller".to_owned(), "paired".to_owned()));
                        // Only the transport, not the phone, supplies the authenticated peer for remote control.
                        if path.starts_with("/api/core/native-remote-desktop/") {
                            if !trusted_peer || !matches!(
                                (http.as_str(), path.as_str()),
                                ("POST", "/api/core/native-remote-desktop/request")
                                    | ("GET", "/api/core/native-remote-desktop/state")
                                    | ("GET", "/api/core/native-remote-desktop/frame")
                                    | ("POST", "/api/core/native-remote-desktop/click")
                                    | ("POST", "/api/core/native-remote-desktop/stop")
                            ) {
                                bail!("远程桌面接口需要受信任设备；授权只能在被控电脑操作");
                            }
                            let proof = std::env::var("SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN")
                                .context("这台电脑尚未启用 Sunday 原生远控")?;
                            headers.push(("X-Sunday-Remote-Bridge".to_owned(), proof));
                            headers.push(("X-Sunday-Remote-Peer".to_owned(), session_peer.clone()));
                        }
                        let body = match params.get("body_b64").and_then(|value| value.as_str()) {
                            Some(text) if !text.is_empty() => {
                                Some(B64.decode(text).context("请求体不是合法的 base64")?)
                            }
                            _ => None,
                        };
                        let token = core_token.clone();
                        // 阻塞的 TCP 读写要离开异步执行器，否则一条大附件会把别的 RPC 卡住。
                        let (status, headers, body) = tokio::task::spawn_blocking(move || {
                            sunday_p2p::proxy::call_core_raw(
                                "127.0.0.1",
                                core_port,
                                &token,
                                &http,
                                &path,
                                &headers,
                                body,
                            )
                        })
                        .await
                        .context("转发任务没有完成")??;
                        let headers: std::collections::HashMap<String, String> =
                            headers.into_iter().collect();
                        Ok(serde_json::json!({
                            "status": status,
                            "headers": headers,
                            "body_b64": B64.encode(body),
                        }))
                    }
                    // 其余一律当成 Core 的 JSON-RPC 方法原样转过去：
                    // 界面正是靠这条路拿项目、会话与工作台快照。
                    other => {
                        if core_port == 0 {
                            bail!("这台设备没有配置 Core 端口");
                        }
                        remember_thread(&cursor, &params, false);
                        let history = limit_remote_history(other, &mut params);
                        let bridge = ensure_core_bridge(&rpc, &cursor, core_port, &core_token).await?;
                        let response = bridge.call(other, params).await?;
                        if history && serde_json::to_vec(&response)?.len() > 1024 * 1024 {
                            bail!("这页会话内容过大，无法通过远程连接整页传输");
                        }
                        Ok(response)
                    }
                }
            }
        };
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    let result = match recovery_scope {
        Some(scope) => link.serve_with_control_relay_recovery(_owned_endpoint, scope, handler).await,
        None => link.serve(handler).await,
    };
    #[cfg(not(all(target_os = "windows", target_arch = "x86_64")))]
    let result = link.serve(handler).await;
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    if let Some(owner)=end_original_owner { owner.link_ended(&peer,link_id); }
    *closed.lock().await = true;
    match result {
        Ok(()) => {
            println!("PEER-CLOSED {}", peer);
            diary(&log_dir, &format!("PEER-CLOSED {}", peer));
            status(StatusEvent::PeerClosed {
                peer: peer.clone(),
                link_id,
                reason: "peer_closed_normally".to_owned(),
            });
        }
        Err(error) => {
            println!("PEER-ERROR {} {error:#}", peer);
            diary(&log_dir, &format!("PEER-ERROR {} {error:#}", peer));
            status(StatusEvent::PeerClosed {
                peer: peer.clone(),
                link_id,
                reason: format!("{error:#}"),
            });
        }
    }
}

fn limit_remote_history(method: &str, params: &mut serde_json::Value) -> bool {
    // (直连和中继统一用小历史页，旧手机也受保护)。
    if matches!(method, "thread/read" | "thread.read" | "thread/resume" | "thread.resume"
        | "thread/history" | "thread.history" | "thread/pageAround" | "thread.pageAround") {
        if let Some(values) = params.as_object_mut() {
            let bytes = values.get("page_bytes").or_else(|| values.get("pageBytes"))
                .and_then(serde_json::Value::as_u64).unwrap_or(256 * 1024).min(256 * 1024);
            values.insert("page_bytes".into(), serde_json::json!(bytes));
        }
        return true;
    }
    false
}

#[test]
fn remote_history_bounds_requested_and_default_pages() {
    let mut params = serde_json::json!({ "thread_id": "t", "pageBytes": 1_000_000_000 });
    assert!(limit_remote_history("thread/read", &mut params));
    assert_eq!(params["page_bytes"], 256 * 1024);
    let mut params = serde_json::json!({ "thread_id": "t" });
    assert!(limit_remote_history("thread.history", &mut params));
    assert_eq!(params["page_bytes"], 256 * 1024);
    assert!(!limit_remote_history("turn/start", &mut params));
}

/// 列出可信与被撤销的设备（和桌面宿主读的是同一份 `p2p-trust.json`）。
fn devices(args: Vec<String>) -> Result<()> {
    let flags = parse(args)?;
    let store = TrustStore::load(&flags.dir)?;
    for device in &store.devices {
        println!("DEVICE {} {}", device.id, device.name);
    }
    for device in &store.revoked {
        println!("REVOKED {} {}", device.id, device.name);
    }
    Ok(())
}

/// 列出等待电脑确认的配对申请。
///
/// user:“电脑显示待确认设备，用户确认配对”+(扫码只登记申请；这里把申请摆给宿主/人看)。
fn pending(args: Vec<String>) -> Result<()> {
    let flags = parse(args)?;
    let grants = PairingGrants::load(&flags.dir)?;
    for device in grants.pending_devices() {
        println!("PENDING {} {} {}", device.id, device.name, device.expires_at);
    }
    Ok(())
}

fn confirm(args: Vec<String>) -> Result<()> {
    decide_pairing(args, true)
}

fn reject(args: Vec<String>) -> Result<()> {
    decide_pairing(args, false)
}

fn decide_pairing(args: Vec<String>, accepted: bool) -> Result<()> {
    let flags = parse(args)?;
    if flags.id.trim().is_empty() || flags.request_id.trim().is_empty() {
        bail!("缺少当前配对申请，请刷新设备列表");
    }
    let _state = pair::state_lock(&flags.dir)?;
    let mut store = TrustStore::load(&flags.dir)?;
    let mut grants = PairingGrants::load(&flags.dir)?;
    if grants.decide_with_remote_control(&mut store, flags.id.trim(), flags.request_id.trim(),
        accepted, accepted && flags.allow_remote_control, pair::now())?.is_none() {
        bail!("这条配对申请已失效，请刷新设备列表");
    }
    #[cfg(all(target_os="windows",target_arch="x86_64"))]
    if !accepted {
        crossdesk_owner::wait_for_withdrawal(&flags.dir,flags.id.trim())?;
    }
    println!("{}", if accepted { "CONFIRMED" } else { "REJECTED" });
    Ok(())
}

// Only the CLI sidecar has a local mutation entry; no network RPC calls this.
#[cfg(all(target_os = "windows", target_arch = "x86_64"))]
fn grant_remote_control(args: Vec<String>) -> Result<()> {
    let [dir_flag, dir, id_flag, id, version] = args.as_slice() else {
        bail!("Expected an explicit local device and receipt version");
    };
    anyhow::ensure!(dir_flag == "--dir" && id_flag == "--id" && version == "--receipt-v2"
        && std::path::Path::new(dir).is_absolute(), "Invalid local grant request");
    anyhow::ensure!(std::env::var("SUNDAY_REMOTE_BACKEND").as_deref() == Ok("crossdesk-original"),
        "CrossDesk original host is required");
    crossdesk_owner::project_endpoint()?;
    persist_existing_control_grant(std::path::Path::new(dir), id)?;
    println!("REMOTE CONTROL GRANTED {id}");
    Ok(())
}

#[cfg(any(test, all(target_os = "windows", target_arch = "x86_64")))]
fn persist_existing_control_grant(dir: &std::path::Path, id: &str) -> Result<()> {
    anyhow::ensure!(id.len() == 64 && id.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)),
        "Invalid device id");
    let _state = pair::state_lock(dir)?;
    let mut store = TrustStore::load(dir)?;
    PairingGrants::load(dir)?.finish_decisions(&mut store)?;
    anyhow::ensure!(store.devices.iter().filter(|d| d.id == id).count() == 1 && !store.is_revoked(id),
        "Device is no longer uniquely paired");
    if !store.allows_remote_control(id) {
        anyhow::ensure!(store.set_remote_control(id, true), "Device is no longer paired");
        store.save()?;
    }
    // No receipt for a failed or unobserved commit. Hold the canonical
    // pairing lock through verification so revocation remains ordered.
    anyhow::ensure!(TrustStore::load(dir)?.allows_remote_control(id), "Remote control grant did not persist");
    Ok(())
}

#[cfg(test)]
mod existing_device_grant_tests {
    use super::*;
    struct Isolated(std::path::PathBuf);
    impl Isolated {
        fn create(label: &str) -> Self {
            let root = std::env::temp_dir().join(format!("sunday-local-grant-{label}-{}-{}",
                std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
            std::fs::create_dir(&root).unwrap();
            Self(root)
        }
    }
    impl Drop for Isolated {
        fn drop(&mut self) { let _ = std::fs::remove_dir_all(&self.0); }
    }

    #[test]
    fn exact_pair_only_persists_without_expanding_other_capabilities() {
        let tmp = Isolated::create("scope");
        let (id, other) = ("a".repeat(64), "b".repeat(64));
        let mut store = TrustStore::load(&tmp.0).unwrap();
        store.trust(&id, "controller");
        store.trust(&other, "other");
        store.set_pairing_invite_share(&other, true);
        store.save().unwrap();
        for _ in 0..2 { persist_existing_control_grant(&tmp.0, &id).unwrap(); }
        let store = TrustStore::load(&tmp.0).unwrap();
        assert_eq!(store.devices.len(), 2);
        assert!(store.allows_remote_control(&id));
        assert!(!store.allows_remote_clipboard(&id) && !store.allows_pairing_invite_share(&id));
        assert!(!store.allows_remote_control(&other) && store.allows_pairing_invite_share(&other));
        revoke_remote_control(vec!["--dir".into(), tmp.0.to_str().unwrap().into(), "--id".into(), id.clone(), "--receipt-v2".into()]).unwrap();
        let after = TrustStore::load(&tmp.0).unwrap();
        assert!(after.is_trusted(&id) && !after.allows_remote_control(&id));
    }

    #[test]
    fn rejects_unknown_revoked_duplicate_and_noncanonical_ids() {
        let tmp = Isolated::create("negative");
        let id = "c".repeat(64);
        let mut store = TrustStore::load(&tmp.0).unwrap();
        store.trust(&id, "one");
        store.save().unwrap();
        for invalid in [id.to_uppercase(), format!(" {id}"), "d".repeat(64), String::new()] {
            assert!(persist_existing_control_grant(&tmp.0, &invalid).is_err());
        }
        let row = store.devices[0].clone();
        store.devices.push(row.clone());
        store.save().unwrap();
        assert!(persist_existing_control_grant(&tmp.0, &id).is_err());
        store.revoke(&id);
        store.devices = vec![row];
        store.save().unwrap();
        assert!(persist_existing_control_grant(&tmp.0, &id).is_err());
        assert!(!TrustStore::load(&tmp.0).unwrap().allows_remote_control(&id));
    }

    #[test]
    fn failed_atomic_save_never_confirms_or_mutates_original() {
        let tmp = Isolated::create("write");
        let id = "a".repeat(64);
        let mut store = TrustStore::load(&tmp.0).unwrap();
        store.trust(&id, "one");
        store.save().unwrap();
        std::fs::create_dir(tmp.0.join("p2p-trust.tmp")).unwrap();
        assert!(persist_existing_control_grant(&tmp.0, &id).is_err());
        assert!(!TrustStore::load(&tmp.0).unwrap().allows_remote_control(&id));
    }
}


fn revoke_remote_control(args: Vec<String>) -> Result<()> {
    let flags = parse(args)?;
    let id = flags.id.trim();
    if id.is_empty() { bail!("--id is required"); }
    let _state = pair::state_lock(&flags.dir)?;
    let mut store = TrustStore::load(&flags.dir)?;
    let mut grants = PairingGrants::load(&flags.dir)?;
    grants.finish_decisions(&mut store)?;
    if store.allows_remote_control(id) {
        store.set_remote_control(id, false);
        store.save()?;
    }
    #[cfg(all(target_os="windows",target_arch="x86_64"))]
    crossdesk_owner::wait_for_withdrawal(&flags.dir,id)?;
    println!("REMOTE CONTROL REVOKED");
    Ok(())
}

async fn invite_preview_reply(
    grants: &Mutex<PairingGrants>, issuer: &str, authenticated_peer: &str,
) -> Result<serde_json::Value> {
    // Serialize the reply while holding the same live worker's grants version.
    // No invite text goes through stdout, the diary, or the Core proxy.
    let preview = grants.lock().await.preview_share_invitation(issuer, authenticated_peer, pair::now())?;
    Ok(match preview {
        pair::InvitePreview::Ready(ticket) => serde_json::json!({
            "state": "ready", "issuer": issuer, "ticket": ticket.text, "expiresAt": ticket.expires_at,
        }),
        pair::InvitePreview::PermissionRequired => serde_json::json!({ "state": "permission_required" }),
        pair::InvitePreview::NotReady => serde_json::json!({ "state": "not_ready" }),
    })
}

fn change_invite_share(args: Vec<String>, allowed: bool) -> Result<()> {
    let flags = parse(args)?;
    let id = flags.id.trim();
    let _state = pair::state_lock(&flags.dir)?;
    let mut store = TrustStore::load(&flags.dir)?;
    PairingGrants::load(&flags.dir)?.finish_decisions(&mut store)?;
    if !store.set_pairing_invite_share(id, allowed) {
        bail!("这台设备已不在配对列表中");
    }
    store.save()?;
    println!("INVITE SHARE {}", if allowed { "on" } else { "off" });
    Ok(())
}

fn change_remote_clipboard(args: Vec<String>, allowed: bool) -> Result<()> {
    let flags = parse(args)?;
    let id = flags.id.trim();
    if id.is_empty() { bail!("--id is required"); }
    let _state = pair::state_lock(&flags.dir)?;
    let mut store = TrustStore::load(&flags.dir)?;
    PairingGrants::load(&flags.dir)?.finish_decisions(&mut store)?;
    if !store.set_remote_clipboard(id, allowed) {
        bail!("设备未获远控权限，或已取消配对");
    }
    store.save()?;
    println!("CLIPBOARD {}", if allowed { "on" } else { "off" });
    Ok(())
}

fn revoke(args: Vec<String>) -> Result<()> {
    let flags = parse(args)?;
    let id = flags.id.trim();
    if id.is_empty() {
        bail!("--id is required");
    }
    let _state = pair::state_lock(&flags.dir)?;
    let mut store = TrustStore::load(&flags.dir)?;
    let mut grants = PairingGrants::load(&flags.dir)?;
    grants.finish_decisions(&mut store)?;
    let removed = store.is_trusted(id);
    let was_revoked = store.is_revoked(id);
    let changed = store.revoke(id);
    store.save()?;
    #[cfg(all(target_os="windows",target_arch="x86_64"))]
    crossdesk_owner::wait_for_withdrawal(&flags.dir,id)?;
    println!("REVOKED {} {}", id, if changed { "yes" } else { "no" });
    println!("REMOVED {}", if removed { "yes" } else { "no" });
    println!("KNOWN {}", if removed || was_revoked { "yes" } else { "no" });
    Ok(())
}

fn allow(args: Vec<String>) -> Result<()> {
    let flags = parse(args)?;
    let id = flags.id.trim();
    if id.is_empty() {
        bail!("--id is required");
    }
    let _state = pair::state_lock(&flags.dir)?;
    let mut store = TrustStore::load(&flags.dir)?;
    let mut grants = PairingGrants::load(&flags.dir)?;
    grants.finish_decisions(&mut store)?;
    let allowed = store.allow(id);
    if allowed {
        store.save()?;
    }
    println!("ALLOWED {}", if allowed { "yes" } else { "no" });
    Ok(())
}

/// 看护这条连接：断线自动重连、Core 挂了当场降级。
///
/// user:“智能自动恢复/消除假在线”+(实现全在 `sunday_p2p::watch`，宿主与脚本共用一份；
/// 这里只负责把命令行参数交过去)。
async fn watch(args: Vec<String>) -> Result<()> {
    let flags = parse(args)?;
    if flags.ticket.trim().is_empty() {
        bail!("--ticket is required");
    }
    let identity = Identity::load_or_create(&flags.dir)?;
    let endpoint = identity.endpoint().await?;
    let mut options = sunday_p2p::watch::WatchOptions::new(&flags.ticket, &flags.name);
    options.core_port = flags.core_port;
    // user:“不确定送达时先查询状态，不盲目重发”+(看护这条连接的是宿主，账本也在它手里：
    // 给了会话就按会话查日志，给了键就在每次连上之后先查再谈重发)。
    if !flags.thread.trim().is_empty() {
        options.thread = Some(flags.thread.trim().to_owned());
    }
    if !flags.send_key.trim().is_empty() {
        let params: serde_json::Value =
            serde_json::from_str(&flags.send_params).context("--send-params must be JSON")?;
        options.send = Some(sunday_p2p::PendingSend {
            key: flags.send_key.trim().to_owned(),
            method: flags.send_method.clone(),
            params,
        });
    }
    // user:“不确定送达时先查询状态，不盲目重发”+(宿主重启后把悬着的写交回来，先查再谈重发)。
    options.restore = flags.restore_pending.clone();
    options.total = std::time::Duration::from_secs(flags.repeat.max(60));
    options.attempts = flags.attempts.max(1);
    let result = sunday_p2p::watch::run(&endpoint, options).await;
    endpoint.close().await;
    result
}

async fn call(args: Vec<String>) -> Result<()> {
    let flags = parse(args)?;
    if flags.ticket.trim().is_empty() {
        bail!("--ticket is required");
    }
    let identity = Identity::load_or_create(&flags.dir)?;
    let endpoint = identity.endpoint().await?;
    let params: serde_json::Value =
        serde_json::from_str(&flags.params).context("--params must be JSON")?;
    // 给脚本一个稳定的 ASCII 标记，中文原因接在后面给。人看的还是那句话。
    let client = match Client::dial(&endpoint, &flags.ticket, &flags.name).await {
        Ok(client) => client,
        Err(error) => {
            println!("DIAL FAILED {error:#}");
            return Err(error);
        }
    };
    let result = client.call(&flags.method, params).await?;
    println!("PEER {}", client.peer);
    println!("RESULT {}", serde_json::to_string(&result)?);
    // user:“已授权设备后续能自动重连，不要求每次重新扫”+(把地址票存起来，
    // 下次拿它直连；它只说明往哪连，授权仍然由可信名单判定)。
    println!("RESUME {}", client.resume_ticket()?);
    // user:“用户移除设备后，当前已建立的连接立刻失去操作权限”+(脚本验收用：连上之后每隔一秒发一次真实调用，撤销后应当当场拿到
    // `device_revoked`，而不是继续成功)。
    if flags.repeat > 0 {
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(flags.repeat);
        while std::time::Instant::now() < deadline {
            tokio::time::sleep(std::time::Duration::from_secs(1)).await;
            match client.call("ping", serde_json::json!({})).await {
                Ok(value) => println!("REPEAT OK {}", serde_json::to_string(&value)?),
                Err(error) => {
                    println!("REPEAT FAIL {error:#}");
                    break;
                }
            }
        }
    }
    if flags.watch > 0 {
        let mut events = client.subscribe();
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(flags.watch);
        loop {
            let left = deadline.saturating_duration_since(std::time::Instant::now());
            if left.is_zero() {
                break;
            }
            match tokio::time::timeout(left, events.recv()).await {
                Ok(Ok(event)) => println!(
                    "EVENT {} {}",
                    event.method,
                    serde_json::to_string(&event.params)?
                ),
                Ok(Err(_)) => break,
                Err(_) => break,
            }
        }
    }
    client.close();
    endpoint.close().await;
    Ok(())
}

/// user:“发送：在文件树/资料库/预览器里对某个文件「发送到设备」→ 选择已信任设备 → 走 p2p
/// 传过去；大文件分块、可取消、有进度”+(拨号方负责发、接收方负责落盘，两端共用同一份
/// `transfer` 实现；桌面宿主与手机宿主将来都走这一条入口，不各写一套)。
async fn send(args: Vec<String>) -> Result<()> {
    let flags = parse(args)?;
    if flags.ticket.trim().is_empty() {
        bail!("--ticket is required");
    }
    if flags.file.trim().is_empty() {
        bail!("--file is required");
    }
    let path = PathBuf::from(flags.file.trim());
    let identity = Identity::load_or_create(&flags.dir)?;
    let endpoint = identity.endpoint().await?;
    let client = match Client::dial(&endpoint, &flags.ticket, &flags.name).await {
        Ok(client) => client,
        Err(error) => {
            // 给脚本一个稳定的 ASCII 标记；原因照旧打出来给人看。
            println!("DIAL FAILED {error:#}");
            endpoint.close().await;
            return Err(error);
        }
    };
    println!("PEER {}", client.peer);
    // 进度打两行：一行给人看，一行是宿主与脚本认的结构化状态。
    let sink: sunday_p2p::transfer::ProgressSink =
        Arc::new(|progress: sunday_p2p::transfer::Progress| {
            println!(
                "TRANSFER {} {} {}% {}/{}",
                progress.direction,
                progress.name,
                progress.percent,
                progress.transferred,
                progress.total
            );
            status(StatusEvent::Transfer {
                transfer_id: progress.transfer_id.clone(),
                direction: progress.direction.clone(),
                name: progress.name.clone(),
                total: progress.total,
                transferred: progress.transferred,
                percent: progress.percent,
                state: progress.state.clone(),
                code: progress.code.clone(),
                message: progress.message.clone(),
                path: progress.path.clone(),
            });
        });
    let resume = client.resume_ticket()?;
    let clients = Arc::new(Mutex::new(Some(client)));
    let caller = Arc::clone(&clients);
    let send_endpoint = endpoint.clone();
    let send_name = flags.name.clone();
    // 互传只认「一次调用」这件事：谁提供它都行（宿主以后用 ask 帧或自己的桥都可以）。
    let call = move |method: String, params: serde_json::Value| {
        let caller = Arc::clone(&caller);
        let endpoint = send_endpoint.clone();
        let ticket = resume.clone();
        let name = send_name.clone();
        async move {
            use sunday_p2p::transfer::InterruptedCall;
            let mut current = caller.lock().await;
            if current.is_none() {
                let retry = tokio::time::timeout(std::time::Duration::from_secs(12), Client::dial(&endpoint, &ticket, &name))
                    .await.map_err(|error| InterruptedCall(error.into()))?
                    .map_err(InterruptedCall)?;
                *current = Some(retry);
            }
            let client = current.as_ref().expect("transfer connection was established");
            let id = params.get("id").and_then(|value| value.as_str()).unwrap_or("").to_owned();
            let mut events = client.subscribe();
            let response = tokio::select! {
                biased;
                _ = wait_for_receiver_cancel(&mut events, &id) => {
                    client.close();
                    return Err(anyhow::anyhow!("[file_cancelled] 接收方取消了传输"));
                }
                result = tokio::time::timeout(std::time::Duration::from_secs(25), client.call(&method, params)) => result,
            };
            let result = match response {
                Ok(Ok(value)) => return Ok(value),
                Ok(Err(error)) if client.is_alive() => return Err(error),
                Ok(Err(error)) => error,
                Err(error) => error.into(),
            };
            if let Some(client) = current.take() { client.close(); }
            Err(InterruptedCall(result).into())
        }
    };
    let as_name = if flags.as_name.trim().is_empty() {
        None
    } else {
        Some(flags.as_name.trim())
    };
    let result = sunday_p2p::transfer::send_file_with_id(call, &path, as_name, flags.transfer_id.as_deref(), &sink).await;
    let current = clients.lock().await.take();
    let resume = current.as_ref().and_then(|client| client.resume_ticket().ok());
    if let Some(client) = current { client.close(); }
    endpoint.close().await;
    match result {
        Ok(sent) => {
            println!(
                "SENT name={} bytes={} chunks={} path={}",
                sent.name, sent.bytes, sent.chunks, sent.remote_path
            );
            if let Some(ticket) = resume {
                println!("RESUME {ticket}");
            }
            Ok(())
        }
        Err(error) if error.code() == sunday_p2p::transfer::CODE_CANCELLED => {
            println!("SEND CANCELLED {error}");
            Ok(())
        }
        Err(error) => {
            println!("SEND FAILED {error}");
            bail!("{error}")
        }
    }
}

async fn wait_for_receiver_cancel(
    events: &mut tokio::sync::broadcast::Receiver<sunday_p2p::link::Event>,
    id: &str,
) {
    loop {
        match events.recv().await {
            Ok(event)
                if event.method == sunday_p2p::transfer::PROGRESS_EVENT
                    && event.params["transfer_id"].as_str() == Some(id)
                    && event.params["state"] == "cancelled" =>
            {
                return
            }
            Ok(_) | Err(tokio::sync::broadcast::error::RecvError::Lagged(_)) => {}
            Err(tokio::sync::broadcast::error::RecvError::Closed) => {
                std::future::pending::<()>().await
            }
        }
    }
}

#[tokio::test]
async fn remote_repair_receiver_cancel_notice_matches_only_the_current_transfer() {
    use sunday_p2p::link::Event;
    let (send, mut events) = tokio::sync::broadcast::channel(4);
    send.send(Event {
        method: sunday_p2p::transfer::PROGRESS_EVENT.into(),
        params: serde_json::json!({"transfer_id":"other","state":"cancelled"}),
    })
    .unwrap();
    let mut notice = std::pin::pin!(wait_for_receiver_cancel(&mut events, "active"));
    assert!(futures_util::poll!(&mut notice).is_pending());
    send.send(Event {
        method: sunday_p2p::transfer::PROGRESS_EVENT.into(),
        params: serde_json::json!({"transfer_id":"active","state":"cancelled"}),
    })
    .unwrap();
    notice.await;
}
