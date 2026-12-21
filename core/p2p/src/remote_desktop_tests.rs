use super::*;
use iroh::{endpoint::presets, RelayMode};
use tokio::io::AsyncReadExt;

// user:“最好是点一下自动连，这些还是太麻烦了”+(邀请只绑定第一台设备，此后它可以直接重连)。
#[tokio::test]
async fn desktop_invite_grants_one_device_and_allows_reconnect() -> Result<()> {
    let build = || {
        Endpoint::builder(presets::Minimal)
            .clear_ip_transports()
            .bind_addr((std::net::Ipv4Addr::LOCALHOST, 0))
    };
    let server = build()?.alpns(vec![ALPN.to_vec()]).bind().await?;
    let first = build()?.bind().await?;
    let second = build()?.bind().await?;
    let address = EndpointAddr::from(server.id()).with_ip_addr(server.bound_sockets()[0]);
    let dir = std::env::temp_dir().join(format!("sunday-desktop-invite-test-{}", first.id()));
    let grants = dir.join(sunday_p2p_status::DESKTOP_GRANTS_DIR);
    let invites = dir.join(sunday_p2p_status::DESKTOP_INVITES_DIR);
    let token = "a".repeat(sunday_p2p_status::DESKTOP_INVITE_LENGTH);
    fs::create_dir_all(&invites)?;
    fs::File::create(invites.join(&token))?;
    let listener = TcpListener::bind(("127.0.0.1", 0)).await?;
    let destination = listener.local_addr()?;
    let acceptor = server.clone();
    let grant_dir = grants.clone();
    let worker = tokio::spawn(async move {
        for _ in 0..3 {
            let connection = acceptor.accept().await.context("listener closed")?.await?;
            let grants = grant_dir.clone();
            tokio::spawn(async move {
                let _ = serve_to(connection, &grants, destination).await;
            });
        }
        Ok::<_, anyhow::Error>(())
    });
    let session = dial_with_invite(&first, address.clone(), Some(&token)).await?;
    let socket = listener.accept().await?;
    assert!(grants.join(first.id().to_string()).is_file());
    assert!(!invites.join(&token).exists());
    assert!(dial_with_invite(&second, address.clone(), Some(&token))
        .await
        .is_err());
    let reconnect = dial(&first, address).await?;
    drop((session, socket, reconnect));
    worker.await??;
    first.close().await;
    second.close().await;
    server.close().await;
    fs::remove_file(grants.join(first.id().to_string()))?;
    fs::remove_dir(grants)?;
    fs::remove_dir(invites)?;
    fs::remove_dir(dir)?;
    Ok(())
}

// user:“跨网p2p吧？跟sundayM同一路径，也方便维护”+(用真实 Iroh 连接验证设备隔离、双向传输及撤销)。
#[tokio::test]
async fn desktop_tunnel_requires_grant_and_closes_on_revoke() -> Result<()> {
    let server = Endpoint::builder(presets::Minimal)
        .relay_mode(RelayMode::Disabled)
        .clear_ip_transports()
        .bind_addr((std::net::Ipv4Addr::LOCALHOST, 0))?
        .alpns(vec![ALPN.to_vec()])
        .bind()
        .await?;
    let client = Endpoint::builder(presets::Minimal)
        .relay_mode(RelayMode::Disabled)
        .clear_ip_transports()
        .bind_addr((std::net::Ipv4Addr::LOCALHOST, 0))?
        .bind()
        .await?;
    let address = EndpointAddr::from(server.id()).with_ip_addr(server.bound_sockets()[0]);
    let dir = std::env::temp_dir().join(format!("sunday-desktop-test-{}", client.id()));
    let listener = TcpListener::bind(("127.0.0.1", 0)).await?;
    let destination = listener.local_addr()?;
    let peer = client.id();
    let grant_dir = dir.clone();
    let acceptor = server.clone();
    let worker = tokio::spawn(async move {
        for _ in 0..2 {
            let connection = acceptor.accept().await.unwrap().await.unwrap();
            let _ = serve_to(connection, &grant_dir, destination).await;
        }
    });
    timeout(Duration::from_secs(15), async {
        let error = dial(&client, address.clone())
            .await
            .err()
            .expect("grant required");
        assert!(error.to_string().contains("授权"));
        assert!(timeout(Duration::from_millis(50), listener.accept())
            .await
            .is_err());
        fs::create_dir_all(&dir)?;
        fs::File::create(dir.join(peer.to_string()))?;
        let (_connection, mut send, mut receive) = dial(&client, address).await?;
        let (mut desktop, _) = listener.accept().await?;
        let mut bytes = [0; 4];
        send.write_all(b"ping").await?;
        desktop.read_exact(&mut bytes).await?;
        assert_eq!(&bytes, b"ping");
        desktop.write_all(b"pong").await?;
        receive.read_exact(&mut bytes).await?;
        assert_eq!(&bytes, b"pong");
        fs::remove_file(dir.join(peer.to_string()))?;
        assert_eq!(
            timeout(Duration::from_secs(2), desktop.read(&mut bytes))
                .await
                .context("revocation did not close Windows socket")??,
            0
        );
        assert!(!matches!(
            timeout(Duration::from_secs(2), receive.read(&mut bytes))
                .await
                .context("revocation did not close the stream")?,
            Ok(Some(_))
        ));
        Ok::<_, anyhow::Error>(())
    })
    .await??;
    worker.await?;
    server.close().await;
    fs::remove_dir(dir)?;
    Ok(())
}

// user:“跨网p2p吧？跟sundayM同一路径，也方便维护”+(关掉直连，只用公开设备地址和同一套中继完成传输)。
#[tokio::test]
#[ignore = "requires a reachable Iroh public relay"]
async fn desktop_invite_works_across_public_relay() -> Result<()> {
    timeout(Duration::from_secs(50), async {
        let server = Endpoint::builder(presets::N0)
            .clear_ip_transports()
            .alpns(vec![ALPN.to_vec()])
            .bind()
            .await?;
        let client = Endpoint::builder(presets::N0)
            .clear_ip_transports()
            .bind()
            .await?;
        timeout(Duration::from_secs(15), server.online())
            .await
            .context("server relay unavailable")?;
        timeout(Duration::from_secs(15), client.online())
            .await
            .context("client relay unavailable")?;
        let address = EndpointAddr::from(server.id());
        let dir = std::env::temp_dir().join(format!("sunday-desktop-relay-test-{}", client.id()));
        let grants = dir.join(sunday_p2p_status::DESKTOP_GRANTS_DIR);
        let invites = dir.join(sunday_p2p_status::DESKTOP_INVITES_DIR);
        let token = "b".repeat(sunday_p2p_status::DESKTOP_INVITE_LENGTH);
        fs::create_dir_all(&invites)?;
        fs::File::create(invites.join(&token))?;
        let listener = TcpListener::bind(("127.0.0.1", 0)).await?;
        let destination = listener.local_addr()?;
        let worker_grants = grants.clone();
        let worker = tokio::spawn(async move {
            let connection = server.accept().await.context("endpoint closed")?.await?;
            serve_to(connection, &worker_grants, destination).await
        });
        let (_connection, mut send, mut recv) =
            dial_with_invite(&client, address, Some(&token)).await?;
        let (mut desktop, _) = listener.accept().await?;
        let mut byte = [0];
        send.write_all(&[42]).await?;
        desktop.read_exact(&mut byte).await?;
        desktop.write_all(&byte).await?;
        recv.read_exact(&mut byte).await?;
        assert_eq!(byte, [42]);
        drop(desktop);
        worker.await??;
        fs::remove_file(grants.join(client.id().to_string()))?;
        fs::remove_dir(grants)?;
        fs::remove_dir(invites)?;
        fs::remove_dir(dir)?;
        Ok::<_, anyhow::Error>(())
    })
    .await?
}

// user:“不要搞得太复杂，先做的能用”+(验证授权后连到的是 Windows 远程桌面服务)。
#[cfg(windows)]
#[tokio::test]
#[ignore = "requires Windows Remote Desktop listening on localhost"]
async fn desktop_tunnel_reaches_the_windows_rdp_service() -> Result<()> {
    let server = Endpoint::builder(presets::Minimal)
        .clear_ip_transports()
        .bind_addr((std::net::Ipv4Addr::LOCALHOST, 0))?
        .alpns(vec![ALPN.to_vec()])
        .bind()
        .await?;
    let client = Endpoint::builder(presets::Minimal)
        .clear_ip_transports()
        .bind_addr((std::net::Ipv4Addr::LOCALHOST, 0))?
        .bind()
        .await?;
    let target = EndpointAddr::from(server.id()).with_ip_addr(server.bound_sockets()[0]);
    let dir = std::env::temp_dir().join(format!("sunday-windows-rdp-test-{}", client.id()));
    let grants = dir.join(sunday_p2p_status::DESKTOP_GRANTS_DIR);
    let grant = grants.join(client.id().to_string());
    fs::create_dir_all(&grants)?;
    fs::File::create(&grant)?;
    let server_dir = dir.clone();
    let acceptor = server.clone();
    let worker = tokio::spawn(async move {
        let connection = acceptor.accept().await.context("endpoint closed")?.await?;
        serve(connection, &server_dir).await
    });
    let result = timeout(Duration::from_secs(10), async {
        let (_connection, mut send, mut recv) = dial(&client, target).await?;
        // X.224 connection request asking for TLS or CredSSP, with no credentials sent.
        send.write_all(&[3, 0, 0, 19, 14, 0xe0, 0, 0, 0, 0, 0, 1, 0, 8, 0, 3, 0, 0, 0])
            .await?;
        let mut header = [0; 6];
        recv.read_exact(&mut header).await?;
        assert_eq!(header[0], 3);
        assert_eq!(header[5], 0xd0);
        Ok::<_, anyhow::Error>(())
    })
    .await;
    worker.abort();
    let _ = worker.await;
    client.close().await;
    server.close().await;
    fs::remove_file(grant)?;
    fs::remove_dir(grants)?;
    fs::remove_dir(dir)?;
    result?
}
