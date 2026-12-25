use serde::{Deserialize, Serialize};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ReviewRequest {
    component: String,
    error_code: String,
}

#[derive(Debug,Serialize)]
pub struct Review {
    component: String,
    error_code: String,
    fingerprint: String,
    status: &'static str,
    category: &'static str,
    priority: &'static str,
    title: String,
    body: String,
}

impl Review {
    pub fn draft_text(&self)->String{format!("{}\n\n{}",self.title,self.body)}
}
fn valid_version(s:&str)->bool {
    // Exactly the compiled product display version; no path or prose.
    if s.len()>32 || !s.bytes().all(|b|b.is_ascii_digit()||matches!(b,b'.'|b'a'..=b'z'|b'_')) {return false;}
    let base=s.strip_suffix("_pb").or_else(||s.strip_suffix("_dev")).unwrap_or(s);
    let mut parts=base.split('.');
    let numeric=|part:&str| !part.is_empty()&&part.len()<=6&&part.bytes().all(|b|b.is_ascii_digit())&&(part=="0"||!part.starts_with('0'));
    let Some(a)=parts.next()else{return false;};
    let Some(b)=parts.next()else{return false;};
    let Some(c)=parts.next()else{return false;};
    let patch=if c.as_bytes().last().is_some_and(u8::is_ascii_lowercase){&c[..c.len()-1]}else{c};
    a!="0"&&numeric(a)&&numeric(b)&&numeric(patch)&&parts.next().is_none()
}
pub fn review(version:&str,raw:&str)->Option<Review> {
    if raw.len()>256||!valid_version(version){return None;}
    let q:ReviewRequest=serde_json::from_str(raw).ok()?;
    if !matches!(q.component.as_str(),"launcher"|"updater"|"browser"|"renderer"|"media"|"unknown"){return None;}
    let (category,priority)=match q.error_code.as_str(){
        "UPDATE_SIGNATURE_INVALID"|"FILE_INTEGRITY_FAILURE"|"CHANNEL_POLICY_INVALID"=>("integrity","high"),
        "APP_LAUNCH_BLOCKED"|"NO_ACTIVE_INSTALL"=>("launch","high"),
        "NETWORK_UNAVAILABLE"|"DOWNLOAD_FAILED"=>("connectivity","normal"),
        "PROFILE_LOCKED"|"UPDATE_ABORTED"=>("installation","normal"),
        "UNKNOWN"=>("unclassified","needs-reproduction"),
        _=>return None,
    };
    // This is a coarse duplicate grouping key, not a globally unique ticket ID.
    let fingerprint=format!("hwigoat:v1:{version}:windows-x64:{}:{}",q.component,q.error_code);
    let title=format!("[HWIGOAT {version}] {}",q.error_code);
    let body=format!("버전: {version}\n플랫폼: windows-x64\n구성 요소: {}\n오류: {}\n진단 이벤트: 포함하지 않음\n중복 분류 키: {fingerprint}\n분류: {category} / {priority}\n\n공유 전 검토용 초안이며 아직 전송하지 않았습니다.",q.component,q.error_code);
    Some(Review{component:q.component,error_code:q.error_code,fingerprint,status:"awaiting-user-submission",category,priority,title,body})
}

// Per-window, in-memory gate only: create a draft before offering an external
// composer. The host independently asks default-No native confirmation.
// Nothing is persisted or sent; no free text, diagnostics or user identifiers.
#[derive(Default)]
pub struct ReviewGate { pending: Option<String> }
impl ReviewGate {
    pub fn prepare(&mut self,version:&str,selection:&str)->Option<Review>{
        let result=review(version,selection);
        self.pending=result.as_ref().map(|_|selection.to_owned());
        result
    }
    pub fn clear(&mut self){self.pending=None;}
    pub fn permits_open(&self,version:&str,selection:&str)->bool{
        self.pending.as_deref()==Some(selection)&&review(version,selection).is_some()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn beta_review_scope_and_exact_selection_gate(){
        let mut gate=ReviewGate::default();
        let a=r#"{"component":"updater","error_code":"FILE_INTEGRITY_FAILURE"}"#;
        let b=r#"{"component":"media","error_code":"UNKNOWN"}"#;
        assert!(!gate.permits_open("1.3.2_pb",a));
        let draft=gate.prepare("1.3.2_pb",a).unwrap();
        assert_eq!(draft.fingerprint,"hwigoat:v1:1.3.2_pb:windows-x64:updater:FILE_INTEGRITY_FAILURE");
        assert!(gate.permits_open("1.3.2_pb",a));
        assert!(!gate.permits_open("1.3.2_pb",b));
        assert!(gate.prepare("1.3.2_pb",r#"{"component":"media","error_code":"UNKNOWN","url":"https://private.invalid"}"#).is_none());
        assert!(!gate.permits_open("1.3.2_pb",a));
        gate.prepare("1.3.2_pb",b).unwrap();
        gate.clear();
        assert!(!gate.permits_open("1.3.2_pb",b));
    }

    #[test]
    fn only_typed_browser_review() {
        let r=review("1.3.1d",r#"{"component":"updater","error_code":"UPDATE_SIGNATURE_INVALID"}"#).unwrap();
        assert_eq!(r.fingerprint,"hwigoat:v1:1.3.1d:windows-x64:updater:UPDATE_SIGNATURE_INVALID");
        assert_eq!(r.priority,"high");
        assert_eq!(r.status,"awaiting-user-submission");
        assert!(review("1.3.1d",r#"{"component":"updater","error_code":"https://example.invalid/private"}"#).is_none());
        assert!(review("1.3.1d",r#"{"component":"updater","error_code":"UNKNOWN","token":"secret"}"#).is_none());
        assert!(review("1.3.1d; private","{}").is_none());
        assert!(review("1.3.1d",r#"{"component":"file:///user","error_code":"UNKNOWN"}"#).is_none());
    }
}
