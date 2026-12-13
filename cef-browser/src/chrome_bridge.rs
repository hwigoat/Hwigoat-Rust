//! Browser-process owned transport for the immutable embedded chrome.
//! No V8 function, global renderer extension, localhost server or public
//! scheme factory. The dedicated ChromeClient intercepts all its own requests.
use cef::*;
use cef::wrapper::stream_resource_handler::StreamResourceHandler;
use std::io::Write;
pub(super) const ORIGIN:&str="https://hwigoat.localhost";
pub(super) const DOCUMENT:&str="https://hwigoat.localhost/chrome";
pub(super) const COMMAND:&str="https://hwigoat.localhost/command";
pub(super) fn trace(line:&str){
    // Opt-in diagnostics only (test-owned temporary profile). Never log
    // command values, browsed addresses, authentication or downloaded paths.
    if let Some(path)=std::env::var_os("HWIGOAT_CHROME_DIAGNOSTICS"){
        if let Ok(mut log)=std::fs::OpenOptions::new().create(true).append(true).open(path){
            let _=writeln!(log,"{line}");
        }
    }
}
#[cfg(test)]
#[path = "embedded_chrome.rs"]
mod embedded_chrome;

pub(super) fn html()->&'static str {
    include_str!(concat!(env!("OUT_DIR"), "/chrome.html"))
}
pub(super) fn trusted(frame:&Frame)->bool {
    frame.is_main()!=0 && CefString::from(&frame.url()).to_string()==DOCUMENT
}
pub(super) fn document_response()->Option<ResourceHandler>{
    let mut bytes=html().as_bytes().to_vec();
    let stream=stream_reader_create_for_data(bytes.as_mut_ptr(),bytes.len())?;
    Some(StreamResourceHandler::new_with_stream("text/html".into(),stream))
}
// The CEF stream handler's empty-stream read implementation can report a
// failed request even after a 204 was delivered. Supply a real, finite body
// so an accepted UI command has a successful Fetch response and EOF.
pub(super) fn command_ack()->Option<ResourceHandler>{
    let mut bytes=b"OK".to_vec();
    let stream=stream_reader_create_for_data(bytes.as_mut_ptr(),bytes.len())?;
    Some(StreamResourceHandler::new_with_stream("text/plain".into(),stream))
}
pub(super) fn status(code:i32)->Option<ResourceHandler>{
    Some(StreamResourceHandler::new(code,"Forbidden".into(),"text/plain".into(),None,None))
}
pub(super) fn decode_command(address:&str)->Option<String>{
    if address.len()>131072{return None;}
    let u=url::Url::parse(address).ok()?;
    if u.scheme()!="https"||u.host_str()!=Some("hwigoat.localhost")||u.port().is_some()||
       !u.username().is_empty()||u.password().is_some()||u.path()!="/command"||u.fragment().is_some(){return None;}
    let mut pairs=u.query_pairs();
    let (key,value)=pairs.next()?;
    if key!="message"||value.len()>32768||pairs.next().is_some(){return None;}
    let data=serde_json::from_str::<serde_json::Value>(&value).ok()?;
    let action=data.get("action")?.as_str()?;
    if action.is_empty()||action.len()>40||!action.bytes().all(|b|b.is_ascii_lowercase()||b==b'_')||
       data.get("value")?.as_str()?.len()>16384||data.get("id")?.as_u64().is_none(){return None;}
    Some(value.into_owned())
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn only_exact_local_command_shape(){
        let raw=r#"{"action":"navigate","value":"https://example.org/","id":1}"#;
        let url=url::Url::parse_with_params(COMMAND,[("message",raw)]).unwrap();
        assert_eq!(decode_command(url.as_str()).as_deref(),Some(raw));
        for invalid in [
            url.as_str().replace("hwigoat.localhost","example.org"),
            url.as_str().replace("https:","http:"),
            url.as_str().replace("/command","/chrome"),
            url.as_str().replace("hwigoat.localhost","hwigoat.localhost:444"),
            format!("{}&message=duplicate",url.as_str()),
            format!("{}#fragment",url.as_str()),
            format!("{COMMAND}?message=%7B%7D")
        ]{assert!(decode_command(&invalid).is_none());}
    }
    #[test]fn embedded_ui_is_independent_of_checkout_line_endings(){
        let source=include_str!("../../browser/src/ui.html").replace("\r\n","\n");
        assert_eq!(html(),embedded_chrome::build_html(&source));
        assert_eq!(html(),embedded_chrome::build_html(&source.replace("\n","\r\n")));
        assert!(!html().contains("reportTabGeometry"));
        assert!(html().contains("paintDropPreview();"));
    }
    #[test]fn bundled_document_has_transport_and_security_policy(){
        let h=html();assert!(h.contains("connect-src 'self'"));assert!(h.contains("window.ipc=Object.freeze"));
        assert!(h.contains("default-src 'none'"));assert!(h.contains("frame-src 'none'"));
        assert!(h.contains("ui_rendered"));assert!(!h.contains("window.hwigoatChromeSend"));
        assert!(h.contains("--frame:#000000;--toolbar:#0a0a0a;--field:#121212;"));assert!(h.contains("-webkit-app-region:drag"));
    }
}
