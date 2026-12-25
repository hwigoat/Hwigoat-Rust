//! CI-only instrumentation. This module is copied to a disposable checkout,
//! never integrated into or distributed with the product. It logs only
//! classification counts and process IDs; no URLs, titles, names or page data.
use std::{path::PathBuf, io::Write};
use windows_core::{Interface, PWSTR};
use webview2_com::{GetProcessExtendedInfosCompletedHandler, take_pwstr};
use webview2_com::Microsoft::Web::WebView2::Win32::{
    ICoreWebView2Environment13, ICoreWebView2ProcessExtendedInfoCollection,
    COREWEBVIEW2_PROCESS_KIND_RENDERER,
};
use wry::{WebView, WebViewExtWindows};

fn fixture_url(s: &str) -> bool {
    let Ok(u) = url::Url::parse(s) else { return false; };
    let p = u.path().trim_start_matches('/');
    u.scheme()=="http" && u.host_str()==Some("127.0.0.1") && u.port().is_some()
        && u.username().is_empty() && u.password().is_none()
        && u.query().is_none() && u.fragment().is_none()
        && p.len()==32 && p.bytes().all(|x| x.is_ascii_hexdigit())
}

fn snapshot(info: ICoreWebView2ProcessExtendedInfoCollection, expected:&str)
    -> windows_core::Result<Vec<serde_json::Value>> {
    let mut out=Vec::new();
    unsafe {
        let mut count=0;
        info.Count(&mut count)?;
        if count>128 { return Ok(out); }
        for i in 0..count {
            let entry=info.GetValueAtIndex(i)?;
            let proc=entry.ProcessInfo()?;
            let mut kind=Default::default();
            proc.Kind(&mut kind)?;
            if kind!=COREWEBVIEW2_PROCESS_KIND_RENDERER { continue; }
            let mut pid=0i32;
            proc.ProcessId(&mut pid)?;
            let frames=entry.AssociatedFrameInfos()?;
            let iter=frames.GetIterator()?;
            let mut valid=Default::default();
            iter.HasCurrent(&mut valid)?;
            let (mut trusted,mut content,mut unknown)=(0usize,0usize,0usize);
            while valid.as_bool() {
                if trusted+content+unknown>=128 { return Ok(Vec::new()); }
                let frame=iter.GetCurrent()?;
                let mut raw=PWSTR::null();
                let status=frame.Source(&mut raw);
                // Free COM-owned buffer even if a runtime supplies one on failure.
                let src=take_pwstr(raw);
                if status.is_err() { unknown+=1; }
                else if super::ui_origin(&src) { trusted+=1; }
                else if src==expected { content+=1; }
                else { unknown+=1; }
                iter.MoveNext(&mut valid)?;
            }
            out.push(serde_json::json!({"pid":pid,"trusted":trusted,"content":content,"unknown":unknown}));
        }
    }
    Ok(out)
}

pub fn capture(chrome:&WebView, loaded:&str) {
    if std::env::var("CI").as_deref()!=Ok("true") { return; }
    let Ok(expected)=std::env::var("HWIGOAT_ATTRIBUTION_FIXTURE") else { return; };
    if !fixture_url(&expected) || loaded!=expected { return; }
    let Some(base)=std::env::var_os("LOCALAPPDATA").map(PathBuf::from) else { return; };
    let path=base.join("renderer-probe.json");
    // Exactly one asynchronous snapshot in an ordinary synthetic session.
    let Ok(mut file)=std::fs::OpenOptions::new().write(true).create_new(true).open(path) else { return; };
    let Ok(env)=chrome.environment().cast::<ICoreWebView2Environment13>() else { let _=file.write_all(b"{\"error\":\"environment-unavailable\"}"); return; };
    let cb=GetProcessExtendedInfosCompletedHandler::create(Box::new(move |status,info|{
        let row=match (status,info) {
            (Ok(()),Some(info))=>match snapshot(info,&expected) {
                Ok(renderers)=>serde_json::json!({"renderers":renderers}),
                Err(e)=>serde_json::json!({"error_code":e.code().0})
            },
            _=>serde_json::json!({"error":"snapshot-unavailable"})
        };
        let _=file.write_all(row.to_string().as_bytes());
        Ok(())
    }));
    // No blocking UI pump, debugging port, DevTools, instrumentation of site JS,
    // runtime policy change, or retry. A failed start leaves an empty marker.
    let _=unsafe{env.GetProcessExtendedInfos(&cb)};
}
