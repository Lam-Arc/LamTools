//! A local revocation receipt is an acknowledgement of native withdrawal,
//! not merely a completed trust-file write. An empty per-peer file coordinates
//! the separate local settings CLI and the running owner process.
// (撤销回执必须等到原生准入也已收回)。
use super::{Result, UNAVAILABLE};
use sha2::{Digest, Sha256};
use std::{fs::{File,OpenOptions}, io, os::windows::fs::OpenOptionsExt, path::Path, time::{Instant,Duration}};

fn open(dir:&Path, peer:&str) -> io::Result<File> {
    let name = format!("desktop-{}.lck", Sha256::digest(peer.as_bytes()).iter().map(|b|format!("{b:02x}")).collect::<String>());
    // Never persist a capability, a credential or the raw peer ID. Forbid
    // rename/delete while any participating process holds the handle.
    OpenOptions::new().create(true).truncate(false).read(true).write(true)
        .share_mode(0x01|0x02).open(dir.join(name))
}
pub(super) struct Permit { _file:File }

pub(super) fn reserve(dir:&Path,peer:&str) -> Result<Permit> {
    let file=open(dir,peer)?;
    file.try_lock_shared().map_err(|_| anyhow::anyhow!(UNAVAILABLE))?;
    if !sunday_p2p::trust::TrustStore::load(dir)?.allows_remote_control(peer) {
        anyhow::bail!("{UNAVAILABLE}");
    }
    Ok(Permit { _file:file })
}
pub(crate) fn wait_for_withdrawal(dir:&Path, peer:&str) -> Result<()> {
    let file=open(dir,peer)?;
    let until=Instant::now()+Duration::from_secs(5);
    loop {
        match file.try_lock() {
            Ok(())=>return Ok(()),
            Err(std::fs::TryLockError::WouldBlock) if Instant::now()<until=>
                std::thread::sleep(Duration::from_millis(10)),
            _=>anyhow::bail!("已撤销授权，但未确认远控进程已经停止，请刷新设备状态。"),
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    use sunday_p2p::trust::TrustStore;
    #[test]
    fn withdrawal_waits_for_every_holder_and_stops_new_issuance() {
        let dir=std::env::temp_dir().join(format!("sunday-revoke-gate-{:x}-{}",std::process::id(),
                std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        std::fs::create_dir(&dir).unwrap();
        let peer="d".repeat(64);
        let mut store=TrustStore::load(&dir).unwrap();
        assert!(reserve(&dir,&peer).is_err());
        store.trust(&peer,"File");
        store.save().unwrap();
        assert!(reserve(&dir,&peer).is_err());
        assert!(store.set_remote_control(&peer,true));
        store.save().unwrap();
        let first=reserve(&dir,&peer).unwrap();
        let last=reserve(&dir,&peer).unwrap();
        assert!(store.set_remote_control(&peer,false));
        store.save().unwrap();
        assert!(reserve(&dir,&peer).is_err());
        wait_for_withdrawal(&dir,"another").unwrap();
        let (tx,rx)=std::sync::mpsc::channel();
        std::thread::scope(|s| {
            let handle=s.spawn(|| {
                tx.send(()).unwrap();
                wait_for_withdrawal(&dir,&peer).unwrap();
            });
            rx.recv().unwrap();
            drop(first);
            assert!(matches!(open(&dir,&peer).unwrap().try_lock(),Err(std::fs::TryLockError::WouldBlock)));
            std::thread::sleep(Duration::from_millis(60));
            assert!(!handle.is_finished());
            drop(last);
            handle.join().unwrap();
        });
        assert!(store.is_trusted(&peer));
        store.revoke(&peer);
        store.save().unwrap();
        assert!(reserve(&dir,&peer).is_err());
        wait_for_withdrawal(&dir,&peer).unwrap();
        assert!(std::fs::read_dir(&dir).unwrap().flatten()
            .filter(|e|e.file_name().to_string_lossy().ends_with(".lck"))
            .all(|e|e.metadata().unwrap().len()==0 && !e.file_name().to_string_lossy().contains(&peer)));
    }
}