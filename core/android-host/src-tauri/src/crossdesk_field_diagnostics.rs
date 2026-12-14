// Product-internal, typed Android telemetry only; no endpoint, identifier or free-form text.
use std::collections::VecDeque;
use serde_json::{Value,json};

const PHASES:&[&str] = &["native-java-trust-preparing", "native-java-certificate-ready", "native-java-device-trust-ready", "native-java-wss-dial", "native-java-wss-verified", "native-java-join-submitted", "native-java-sdk-connected", "native-java-host-ready-requested", "native-java-first-video-traffic-sample", "native-java-first-decoder-sample", "native-java-surface-submit-returned", "native-java-session-ended", "native-java-owner-closed", "native-java-timeout", "native-java-sdk-create-failed", "native-java-wss-prepare-failed", "native-java-setup-failed", "native-java-admission-failed", "native-java-connect-failed", "native-java-wss-tls-failed", "native-java-wss-login-failed", "native-java-password-rejected", "native-java-remote-unresponsive", "native-java-peer-disconnected", "native-java-peer-failed", "native-java-remote-closed", "native-java-peer-not-found", "native-java-peer-unavailable", "native-java-peer-ended", "native-java-identity-write-failed", "native-java-host-key-changed", "native-java-surface-attach-failed", "native-java-sdk-connecting", "native-java-ice-gathering", "native-java-wss-closed", "native-java-wss-reconnecting", "native-java-wss-server-closed", "native-java-input-admitted", "native-java-input-revoked"];
const COLUMNS:&[&str] = &["fps", "width", "height", "videoBps", "totalBps", "lossPpm", "rttMs", "frameMs", "reportRttMs", "videoTxBps", "audioRxBps", "audioTxBps", "dataRxBps", "dataTxBps", "totalTxBps", "audioLossPpm", "dataLossPpm", "totalLossPpm", "route", "srtp", "sampleKind"];
const TAIL:usize=64;
const RECENT_OWNERS:usize=4;
pub(super) const OWNER_CLOSED:i32=13;
pub(super) const WIDTH:usize=21;
pub(super) fn terminal(stage:i32)->bool{
    matches!(stage,12..=32|35..=37|39)
}
fn metric(value:f64,min:f64,max:f64,whole:bool)->Value {
    if !value.is_finite() || !(min..=max).contains(&value) || (whole && value.fract()!=0.) { return Value::Null; }
    if whole {json!(value as u64)} else {json!(value)}
}
pub(super) fn row(stage:i32,ms:i64,values:&[f64])->Option<Value>{
    if !(0..=86_400_000).contains(&ms) {return None}
    if stage>0 && values.is_empty() {
        return Some(json!({"kind":"phase","ms":ms,"stage":PHASES.get(stage as usize-1)?}));
    }
    if stage!=0 || values.len()!=WIDTH || !(values[20]==0. || values[20]==1.) {return None}
    let mut media=json!({"kind":"media","ms":ms});
    for (k,&x) in COLUMNS.iter().zip(values) {
        media[*k] = match *k {
            "width"|"height" => metric(x,1.,16384.,true),
            "fps" => metric(x,0.,1000.,true),
            "reportRttMs"|"rttMs"|"frameMs"=>metric(x,0.,86_400_000.,false),
            "route" => json!(if x==0. {"direct"} else if x==1. {"relay"} else {"unknown"}),
            "srtp" => if x==0. {json!(false)} else if x==1. {json!(true)} else {Value::Null},
            "sampleKind"=>json!(if x==1. {"sdk-report"} else {"periodic"}),
            k if k.ends_with("LossPpm") || k=="lossPpm" => metric(x,0.,1_000_000.,true),
            _=>metric(x,0.,9_007_199_254_740_991.,true),
        };
    }
    if media["width"].is_null() || media["height"].is_null() {
        media["fps"]=Value::Null;media["width"]=Value::Null;media["height"]=Value::Null;
    }
    Some(media)
}
struct Owner {id:u64,epoch:u64,closing:bool,next:u64,rows:VecDeque<Value>}
pub(super) struct Book {owners:VecDeque<Owner>}
impl Book {
    pub const fn new()->Self{Self{owners:VecDeque::new()}}
    pub fn begin(&mut self,id:u64,epoch:u64){
        if id==0 || epoch==0 || self.owners.iter().any(|x|x.id==id){return}
        while self.owners.len()>=RECENT_OWNERS{self.owners.pop_front();}
        self.owners.push_back(Owner{id,epoch,closing:false,next:1,rows:VecDeque::new()});
    }
    pub fn closing(&mut self,id:u64){
        if let Some(o)=self.owners.iter_mut().find(|o|o.id==id){o.closing=true;}
    }
    pub fn append(&mut self,id:u64,epoch:u64,scoped:bool,stage:i32,row:Value)->Option<Value>{
        let o=self.owners.iter_mut().find(|o|o.id==id && o.epoch==epoch)?;
        // A synchronous close of exactly the retired owner may append only its own close
        // witness to the tail; never accept a late metric, wrong epoch or another owner's row.
        if (!scoped || o.closing) && !(o.closing && stage==OWNER_CLOSED) {return None}
        let seq=o.next;o.next+=1;
        if o.rows.len()>=TAIL {o.rows.pop_front();}
        o.rows.push_back(row.clone());
        Some(json!({"kind":"original-diagnostics","handle":id,"firstNativeSeq":seq,"rows":[row]}))
    }
    pub fn finish(&mut self,id:u64)->Value {
        let Some(ix)=self.owners.iter().position(|o|o.id==id) else {return Value::Null};
        let o=self.owners.remove(ix).unwrap();
        if o.rows.is_empty(){return Value::Null}
        json!({"kind":"original-diagnostics","handle":o.id,"firstNativeSeq":o.next-o.rows.len() as u64,"rows":o.rows})
    }
}
