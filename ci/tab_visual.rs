use super::{Msg, ScopedProxy, Tab};
use std::{cell::Cell, rc::Rc};
use webview2_com::{CoTaskMemPWSTR, FaviconChangedEventHandler, GetFaviconCompletedHandler,
    NavigationCompletedEventHandler, NavigationStartingEventHandler};
use webview2_com::Microsoft::Web::WebView2::Win32::{ICoreWebView2, ICoreWebView2_15, COREWEBVIEW2_FAVICON_IMAGE_FORMAT_PNG};
use windows_core::{Interface, PWSTR};
use wry::{WebView, WebViewExtWindows};

const MAX_FAVICON: usize=12288;
#[derive(Default)]
pub(super) struct Visual {pub favicon:String,pub workflow:&'static str}

fn base64(bytes:&[u8])->String{
    const A:&[u8]=b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut result=String::with_capacity(bytes.len().div_ceil(3)*4);
    for chunk in bytes.chunks(3){
        let a=chunk[0];let b=chunk.get(1).copied().unwrap_or(0);let c=chunk.get(2).copied().unwrap_or(0);
        result.push(A[(a>>2) as usize] as char);
        result.push(A[(((a&3)<<4)|(b>>4)) as usize] as char);
        result.push(if chunk.len()>1{A[(((b&15)<<2)|(c>>6)) as usize] as char}else{'='});
        result.push(if chunk.len()>2{A[(c&63) as usize] as char}else{'='});
    }
    result
}

fn png(data:&[u8])->bool{
    if data.len()<33||data.len()>MAX_FAVICON||&data[..16]!=b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"{return false;}
    [16,20].iter().all(|&i|(1..=256).contains(&u32::from_be_bytes(data[i..i+4].try_into().unwrap())))
}

fn source(core:&ICoreWebView2)->Option<String>{
    let mut value=PWSTR::null();
    unsafe{core.Source(&mut value)}.ok()?;
    Some(CoTaskMemPWSTR::from(value).to_string())
}

fn read_icon(core:ICoreWebView2,id:u64,proxy:ScopedProxy,epoch:Rc<Cell<u64>>){
    let Some(url)=source(&core).filter(|s|super::allowed(s)) else{return;};
    let Ok(core)=core.cast::<ICoreWebView2_15>() else{return;};
    let route=proxy.clone();
    let now=epoch.get();
    let handler=GetFaviconCompletedHandler::create(Box::new(move |result,stream|{
        if now!=epoch.get(){return Ok(());}
        let encoded=(|| {
            result.ok()?;
            let stream=stream?;
            let mut buf=[0u8;MAX_FAVICON+1];
            let mut pos=0;
            while pos<buf.len(){
                let mut n=0u32;
                let cap=buf.len()-pos;
                unsafe{stream.Read(buf[pos..].as_mut_ptr().cast(),cap as u32,Some(&mut n))}.ok().ok()?;
                if n==0{break;}
                if n as usize>cap{return None;}
                pos+=n as usize;
            }
            png(&buf[..pos]).then(||base64(&buf[..pos]))
        })().unwrap_or_default();
        let _=route.send_event(Msg::Icon(id,url,encoded));
        Ok(())
    }));
    let _=unsafe{core.GetFavicon(COREWEBVIEW2_FAVICON_IMAGE_FORMAT_PNG,&handler)};
}

pub(super) fn install(view:&WebView,id:u64,proxy:ScopedProxy){
    let core=view.webview();
    let epoch=Rc::new(Cell::new(0u64));
    let count=epoch.clone();
    let p=proxy.clone();
    let start=NavigationStartingEventHandler::create(Box::new(move |_,_|{
        count.set(count.get().wrapping_add(1));
        let _=p.send_event(Msg::IconReset(id));Ok(())
    }));
    let p=proxy.clone();
    let count=epoch.clone();
    let change=FaviconChangedEventHandler::create(Box::new(move |sender,_|{
        if let Some(sender)=sender{read_icon(sender,id,p.clone(),count.clone());}
        Ok(())
    }));
    let complete=NavigationCompletedEventHandler::create(Box::new(move |sender,_|{
        if let Some(sender)=sender{read_icon(sender,id,proxy.clone(),epoch.clone());}
        Ok(())
    }));
    let _=unsafe{core.add_NavigationStarting(&start,&mut 0)};
    let _=unsafe{core.add_NavigationCompleted(&complete,&mut 0)};
    if let Ok(core)=core.cast::<ICoreWebView2_15>(){
        let _=unsafe{core.add_FaviconChanged(&change,&mut 0)};
    }
}

pub(super) fn is_workflow(s:&str)->bool{
    let Ok(u)=url::Url::parse(s) else{return false;};
    if u.scheme()!="https"||u.host_str()!=Some("github.com")||u.port().is_some()||!u.username().is_empty()||u.password().is_some()||u.query().is_some(){return false;}
    let parts:Vec<_>=u.path().trim_end_matches('/').split('/').collect();
    matches!(parts.as_slice(),["",owner,repo,"actions","runs",id]
        if [owner,repo].iter().all(|x|!x.is_empty()&&x.bytes().all(|b|b.is_ascii_alphanumeric()||b"_.-".contains(&b)))
        && id.len()<=20 && id.parse::<u64>().is_ok_and(|n|n>0&&n.to_string()==*id))
}

pub(super) fn probe(tab:&Tab,proxy:ScopedProxy){
    let Some(view)=tab.view.as_ref() else{return;};
    let Ok(url)=view.url() else{return;};
    if !is_workflow(&url){return;}
    let id=tab.id;
    let _=view.evaluate_script_with_callback(include_str!("actions_run_status.js"),move |raw|{
        let state=match raw.as_str(){"\"success\""=>"success","\"failure\""=>"failure",_=>""};
        let _=proxy.send_event(Msg::Workflow(id,url.clone(),state));
    });
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn scoped() {
        assert!(is_workflow("https://github.com/hwigoat/Hwigoat-Rust/actions/runs/123"));
        for bad in ["https://github.com.evil.invalid/a/b/actions/runs/1","https://github.com/a/b/actions/runs/1/job/2","https://github.com/a/b/actions/runs/01","https://github.com/a/b/actions/runs/1?x=1","http://github.com/a/b/actions/runs/1"] {assert!(!is_workflow(bad));}
        assert_eq!(base64(b"abcde"),"YWJjZGU=");
        assert!(!png(&[0;60]));
        let mut header=[0;33];
        header[..16].copy_from_slice(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR");
        header[19]=16;header[23]=16;
        assert!(png(&header));header[22]=2;assert!(!png(&header));
    }
}
