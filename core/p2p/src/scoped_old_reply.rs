use core::future::{pending,Future};
use tokio::sync::{oneshot,watch};
use tokio::time::{Instant,sleep_until};

pub(super) enum Outcome<T> {
    Response(Result<T,oneshot::error::RecvError>),
    Lost,
    Deadline,
}

// Called only after the *original* complete write has succeeded. There is
// no response ID allocation/removal here. Losing to the optional hint doesn't
// return or drop the same response future. It merely ends the hint branch.
pub(super) async fn wait<T, F>(
    mut reply: oneshot::Receiver<T>,
    lost: &mut watch::Receiver<bool>,
    deadline: Instant,
    hint: Option<F>,
) -> Outcome<T>
where F: Future<Output=()> {
    let mut watch_hint=hint.is_some();
    let hint=async move {
        if let Some(ready)=hint { ready.await }
        else { pending::<()>().await }
    };
    tokio::pin!(hint);
    loop {
        tokio::select! {
            biased;
            response=&mut reply=>return Outcome::Response(response),
            _=lost.changed()=>return Outcome::Lost,
            _=sleep_until(deadline)=>return Outcome::Deadline,
            ()=&mut hint,if watch_hint=>{watch_hint=false;}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU8, Ordering::SeqCst};
    use std::time::Duration;
    #[test] fn ready_reply_wins_over_hint_and_loss() {
        tokio::runtime::Builder::new_current_thread().enable_time().build().unwrap().block_on(async {
            let (response,rx)=oneshot::channel();
            let (link,mut lost)=watch::channel(false);
            response.send(13).unwrap();
            link.send(true).unwrap();
            let invoked=AtomicU8::new(0);
            let out=wait(rx,&mut lost,Instant::now(),Some(async {invoked.fetch_add(1,SeqCst);})).await;
            assert!(matches!(out,Outcome::Response(Ok(13))));
            assert_eq!(invoked.load(SeqCst),0)
        });
    }
    #[test] fn loss_beats_hint_right_away() {
        tokio::runtime::Builder::new_current_thread().enable_time().build().unwrap().block_on(async {
            let (_response,rx)=oneshot::channel::<u8>();
            let (link,mut lost)=watch::channel(false);
            link.send(true).unwrap();
            let out=wait(rx,&mut lost,Instant::now()+Duration::from_secs(1),Some(async {panic!("finished link") })).await;
            assert!(matches!(out,Outcome::Lost));
        });
    }
    #[test] fn hint_does_not_return_or_replace_the_old_pending_receiver() {
        tokio::runtime::Builder::new_current_thread().enable_time().build().unwrap().block_on(async {
            let (response,rx)=oneshot::channel();
            let (_link,mut lost)=watch::channel(false);
            let (reached,seen)=oneshot::channel();
            let sending=async move {
                seen.await.unwrap();
                response.send(41).unwrap();
            };
            let (out,())=tokio::join!(wait(rx,&mut lost,Instant::now()+Duration::from_secs(1),
                Some(async move { reached.send(()).unwrap(); })),sending);
            assert!(matches!(out,Outcome::Response(Ok(41))));
        });
    }
    #[test] fn no_hint_does_not_extend_original_deadline() {
        tokio::runtime::Builder::new_current_thread().enable_time().build().unwrap().block_on(async {
            let (_response,rx)=oneshot::channel::<u8>();
            let (_link,mut lost)=watch::channel(false);
            let out=wait(rx,&mut lost,Instant::now()-Duration::from_secs(1),None::<std::future::Ready<()>>).await;
            assert!(matches!(out,Outcome::Deadline));
        });
    }
    #[test] fn completed_hint_is_never_polled_a_second_time() {
        tokio::runtime::Builder::new_current_thread().enable_time().build().unwrap().block_on(async {
            let (_response,rx)=oneshot::channel::<u8>();
            let (_link,mut lost)=watch::channel(false);
            let n=AtomicU8::new(0);
            let out=wait(rx,&mut lost,Instant::now()+Duration::from_millis(12),Some(async {
                assert_eq!(n.fetch_add(1,SeqCst),0);
            })).await;
            assert!(matches!(out,Outcome::Deadline));
            assert_eq!(n.load(SeqCst),1);
        });
    }
}
