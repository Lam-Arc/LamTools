use std::{fs, net::SocketAddr, path::Path, time::Duration};

use anyhow::{bail, Context, Result};
use iroh::{
    endpoint::{Connection, RecvStream, SendStream},
    Endpoint, EndpointAddr, EndpointId,
};
use tokio::{
    io::{self, AsyncWriteExt},
    net::{TcpListener, TcpStream},
    time::timeout,
};

// user:“跨网p2p吧？跟sundayM同一路径，也方便维护”+(同一个 Iroh 端点，远桌和 Core RPC 各自验权)。
pub const ALPN: &[u8] = b"sunday/remote-desktop/1";
const OPEN: u8 = 1;
const DENIED: u8 = 2;
const WINDOWS_UNAVAILABLE: u8 = 3;
const INVITE: u8 = 4;
const RDP_PORT: u16 = 3389;

pub async fn serve(connection: Connection, dir: &Path) -> Result<()> {
    serve_to(
        connection,
        &dir.join(sunday_p2p_status::DESKTOP_GRANTS_DIR),
        SocketAddr::from(([127, 0, 0, 1], RDP_PORT)),
    )
    .await
}

async fn serve_to(connection: Connection, grants: &Path, destination: SocketAddr) -> Result<()> {
    let allowed = grants.join(connection.remote_id().to_string());
    let (mut send, mut recv, invite) = timeout(Duration::from_secs(8), async {
        let (send, mut recv) = connection.accept_bi().await?;
        let mut hello = [0];
        recv.read_exact(&mut hello).await?;
        let invite = match hello[0] {
            OPEN => None,
            INVITE => {
                let mut bytes = [0; sunday_p2p_status::DESKTOP_INVITE_LENGTH];
                recv.read_exact(&mut bytes).await?;
                let token = std::str::from_utf8(&bytes)?;
                if !sunday_p2p_status::valid_desktop_invite(token) {
                    bail!("invalid desktop invitation");
                }
                Some(
                    grants
                        .with_file_name(sunday_p2p_status::DESKTOP_INVITES_DIR)
                        .join(token),
                )
            }
            _ => bail!("invalid desktop handshake"),
        };
        Ok::<_, anyhow::Error>((send, recv, invite))
    })
    .await??;

    let live_invite = invite
        .as_deref()
        .filter(|file| sunday_p2p_status::live_desktop_invite(file));
    if live_invite.is_none() && !is_granted(&allowed) {
        return reject(&mut send, DENIED).await;
    }
    let desktop = match timeout(Duration::from_secs(2), TcpStream::connect(destination)).await {
        Ok(Ok(socket)) => socket,
        _ => return reject(&mut send, WINDOWS_UNAVAILABLE).await,
    };
    // user:“最好是点一下自动连，这些还是太麻烦了”+(一次性邀请移动后成为当前设备的持久授权)。
    if let Some(file) = live_invite {
        let granted = fs::create_dir_all(grants).and_then(|_| fs::rename(file, &allowed));
        if granted.is_err() && !is_granted(&allowed) {
            return reject(&mut send, DENIED).await;
        }
    }
    send.write_all(&[OPEN]).await?;
    let revoked = async {
        while is_granted(&allowed) {
            tokio::time::sleep(Duration::from_millis(500)).await;
        }
    };
    tokio::select! {
        result = relay(desktop, &mut send, &mut recv) => result,
        () = revoked => {
            connection.close(0u8.into(), b"desktop grant revoked");
            Ok(())
        },
    }
}

fn is_granted(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|info| info.is_file())
}

async fn reject(send: &mut SendStream, reason: u8) -> Result<()> {
    send.write_all(&[reason]).await?;
    send.finish()?;
    let _ = timeout(Duration::from_secs(2), send.stopped()).await;
    Ok(())
}

#[cfg(test)]
async fn dial(
    endpoint: &Endpoint,
    target: EndpointAddr,
) -> Result<(Connection, SendStream, RecvStream)> {
    dial_with_invite(endpoint, target, None).await
}

async fn dial_with_invite(
    endpoint: &Endpoint,
    target: EndpointAddr,
    invite: Option<&str>,
) -> Result<(Connection, SendStream, RecvStream)> {
    timeout(Duration::from_secs(15), async {
        let connection = endpoint
            .connect(target, ALPN)
            .await
            .context("连不到被控电脑，请检查对方是否运行 Sunday")?;
        let (mut send, mut recv) = connection.open_bi().await?;
        if let Some(token) = invite {
            if !sunday_p2p_status::valid_desktop_invite(token) {
                bail!("远程桌面邀请无效");
            }
            send.write_all(&[INVITE]).await?;
            send.write_all(token.as_bytes()).await?;
        } else {
            send.write_all(&[OPEN]).await?;
        }
        let mut reply = [0];
        recv.read_exact(&mut reply).await?;
        match reply[0] {
            OPEN => Ok((connection, send, recv)),
            DENIED if invite.is_some() => bail!("远程桌面邀请已过期或已使用，请重新复制邀请"),
            DENIED => bail!("被控电脑尚未授权这台设备"),
            WINDOWS_UNAVAILABLE => bail!("被控电脑的 Windows 远程桌面不可用，请检查远程桌面设置"),
            _ => bail!("被控电脑返回了无效响应"),
        }
    })
    .await
    .context("连接被控电脑超时，请检查两台电脑的网络")?
}

async fn relay(socket: TcpStream, send: &mut SendStream, recv: &mut RecvStream) -> Result<()> {
    let (mut read, mut write) = socket.into_split();
    tokio::select! {
        result = io::copy(&mut read, send) => { result?; },
        result = io::copy(recv, &mut write) => { result?; },
    }
    send.shutdown().await?;
    write.shutdown().await?;
    Ok(())
}

#[cfg(windows)]
pub async fn open(
    endpoint: &Endpoint,
    peer: EndpointId,
    invite: Option<&str>,
) -> Result<impl std::future::Future<Output = Result<()>>> {
    if peer == endpoint.id() {
        bail!("请选择另一台电脑");
    }
    let (connection, mut send, mut recv) = dial_with_invite(endpoint, peer.into(), invite).await?;
    let listener = TcpListener::bind(("127.0.0.1", 0)).await?;
    let system_root = std::env::var_os("SystemRoot").context("找不到 Windows 系统目录")?;
    let client = std::path::PathBuf::from(system_root).join("System32/mstsc.exe");
    std::process::Command::new(client)
        .arg(format!("/v:{}", listener.local_addr()?))
        .spawn()
        .context("无法打开 Windows 远程桌面")?;
    Ok(async move {
        let _connection = connection;
        let (desktop, _) = timeout(Duration::from_secs(20), listener.accept()).await??;
        drop(listener);
        relay(desktop, &mut send, &mut recv).await
    })
}

#[cfg(test)]
#[path = "remote_desktop_tests.rs"]
mod tests;
