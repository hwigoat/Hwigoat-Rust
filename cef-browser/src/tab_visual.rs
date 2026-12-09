//! Navigation-scoped visual metadata. No icon bytes or workflow state enter the session store.
use super::{State, Shared, TabId, chrome_bridge};
use cef::*;
use std::{cell::Cell, collections::BTreeMap, rc::Weak};
use url::Url;

const EDGE:u32=32;
const MAX_BYTES:usize=12*1024;

#[derive(Default)]
pub(super) struct Visual {
    epoch:u64,
    requested:Option<String>,
    attempts:u8,
    pub favicon:String,
    pub(super) native_image:Option<Image>,
    pub workflow:&'static str,
    registration:Option<Registration>,
    workflow_doc:String,
}
#[derive(Default)]
pub(super) struct Visuals(BTreeMap<TabId,Visual>,Cell<bool>);

impl Visuals {
    pub(super) fn get(&self,tab:TabId)->Option<&Visual>{self.0.get(&tab)}
    pub(super) fn clear_workflow(&mut self,tab:TabId){
        if let Some(v)=self.0.get_mut(&tab){v.workflow="";v.workflow_doc.clear();v.registration.take();}
    }
    pub(super) fn remove(&mut self,tab:TabId){self.0.remove(&tab);}
    pub(super) fn navigate(&mut self,tab:TabId){
        let v=self.0.entry(tab).or_default();
        *v=Visual{epoch:v.epoch.wrapping_add(1),..Default::default()};
    }
}

fn address(browser:&Browser)->Option<String>{
    browser.main_frame().map(|f|CefString::from(&f.url()).to_string())
}
fn allowed_icon(page:&Url,raw:&str)->Option<Url>{
    if raw.len()>4096{return None;}
    let u=Url::parse(raw).ok()?;
    if !matches!(u.scheme(),"http"|"https")||!u.username().is_empty()||u.password().is_some()
        ||u.host_str().is_none_or(|s|s=="hwigoat.localhost"){return None;}
    let same=u.origin()==page.origin();
    let remote_https=page.scheme()=="https"&&u.scheme()=="https"&&u.port().is_none()
        &&matches!(u.host(),Some(url::Host::Domain(s)) if s.contains('.')&&!s.ends_with(".localhost")&&s!="localhost");
    (same||remote_https).then_some(u)
}

fn first_allowed_icon(list:&mut CefStringList,page:&Url)->Option<Url>{
    // The pinned wrapper's Clone uses a borrowed value rather than retaining
    // the live opaque list pointer. Read the original callback list in place.
    let raw:*mut cef::sys::_cef_string_list_t=list.into();
    if raw.is_null(){return None;}
    let count=unsafe{cef::sys::cef_string_list_size(raw)}.min(12);
    (0..count).find_map(|index|{
        let mut value:cef::sys::_cef_string_utf16_t=unsafe{std::mem::zeroed()};
        let result=unsafe{cef::sys::cef_string_list_value(raw,index,&mut value)};
        let picked=if result!=0&&value.length<=4096 {
            allowed_icon(page,&CefString::from(std::ptr::from_ref(&value)).to_string())
        }else{None};
        unsafe{cef::sys::cef_string_utf16_clear(&mut value)};
        picked
    })
}

fn encoded(bytes:&[u8])->String{
    const TABLE:&[u8]=b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out=String::with_capacity(bytes.len().div_ceil(3)*4);
    for chunk in bytes.chunks(3){
        let a=chunk[0];let b=chunk.get(1).copied().unwrap_or(0);let c=chunk.get(2).copied().unwrap_or(0);
        out.push(TABLE[(a>>2) as usize] as char);
        out.push(TABLE[(((a&3)<<4)|(b>>4)) as usize] as char);
        out.push(if chunk.len()>1{TABLE[(((b&15)<<2)|(c>>6)) as usize] as char}else{'='});
        out.push(if chunk.len()>2{TABLE[(c&63) as usize] as char}else{'='});
    }
    out
}

pub(super) fn receive(state:&Shared<State>,tab:TabId,browser:&Browser,urls:&mut CefStringList){
    if state.fixture_origin.is_some()||state.tabs.borrow().get(tab).is_none(){return;}
    let Some(current)=address(browser) else{return;};
    let Some(page)=crate::content_address(&current) else{return;};
    if !matches!(page.scheme(),"http"|"https")||page.as_str()==crate::BLANK_TAB{return;}
    let Some(icon)=first_allowed_icon(urls,&page) else{return;};
    let Some(host)=browser.host() else{return;};
    let icon=icon.to_string();
    let epoch={
        if state.tabs.borrow().get(tab).is_none(){return;}
        let mut visuals=state.visuals.borrow_mut();
        let v=visuals.0.entry(tab).or_default();
        if v.attempts>=4||v.requested.as_deref()==Some(icon.as_str()){return;}
        v.requested=Some(icon.clone());
        v.attempts+=1;
        v.epoch
    };
    let mut cb=FaviconLoaded::new(Shared::downgrade(state),tab,browser.identifier(),epoch,current,icon.clone());
    // Favicon mode excludes cookies. Private tabs use their existing transient
    // request context; no separate icon cache or privileged shell URL fetch.
    host.download_image(Some(&CefString::from(icon.as_str())),1,EDGE,0,Some(&mut cb));
}

wrap_download_image_callback! {
    struct FaviconLoaded {state:Weak<State>,tab:TabId,browser_id:i32,epoch:u64,doc:String,icon:String}
    impl DownloadImageCallback {
        fn on_download_image_finished(&self,_url:Option<&CefString>,http_status_code:i32,image:Option<&mut Image>){
            if !(200..300).contains(&http_status_code){return;}
            let Some(state)=self.state.upgrade() else{return;};
            let live=state.views.borrow().get(&self.tab).and_then(|v|v.browser());
            if !live.is_some_and(|b|b.identifier()==self.browser_id&&address(&b).as_deref()==Some(&self.doc)){return;}
            let (mut w,mut h)=(0,0);
            let Some(image)=image else{return;};
            let Some(bin)=image.as_png(1.0,1,Some(&mut w),Some(&mut h)) else{return;};
            if w<1||h<1||w>EDGE as i32||h>EDGE as i32||!(33..=MAX_BYTES).contains(&bin.size()){return;}
            let mut data=vec![0;bin.size()];
            if bin.data(Some(&mut data),0)!=data.len()||!data.starts_with(b"\x89PNG\r\n\x1a\n"){return;}
            // The UI mode is fixed for this execution. Native Views consume
            // the CEF Image directly; only HTML chrome needs base64 PNG.
            // Keep the same size, signature, document and epoch validation.
            let native=state.chrome.borrow().is_none();
            if state.tabs.borrow().get(self.tab).is_none(){return;}
            {
                let mut visuals=state.visuals.borrow_mut();
                let Some(v)=visuals.0.get_mut(&self.tab).filter(|v|v.epoch==self.epoch&&v.requested.as_deref()==Some(&self.icon)) else{return;};
                if native {
                    v.favicon=String::new();
                    v.native_image=Some(image.clone());
                } else {
                    let icon=encoded(&data);
                    if icon==v.favicon{return;}
                    v.favicon=icon;
                    v.native_image=None;
                }
            }
            chrome_bridge::trace("tab-visual: decoded favicon available");
            state.sync_tab_visual(self.tab);
        }
    }
}

const RUN_SCRIPT:&str=include_str!("actions_run_status.js");

fn is_run(s:&str)->bool{
    let Ok(u)=Url::parse(s) else{return false;};
    if u.scheme()!="https"||u.host_str()!=Some("github.com")||u.port().is_some()
        ||!u.username().is_empty()||u.password().is_some()||u.query().is_some(){return false;}
    let parts:Vec<_>=u.path().trim_end_matches('/').split('/').collect();
    matches!(parts.as_slice(),["",owner,repo,"actions","runs",id]
        if [owner,repo].iter().all(|x|!x.is_empty()&&x.bytes().all(|b|b.is_ascii_alphanumeric()||b"_.-".contains(&b)))
        && id.len()<=20&&id.parse::<u64>().is_ok_and(|n|n>0&&n.to_string()==*id))
}

#[derive(Clone,Copy)]
enum Phase { Tree, World, Result }

fn send(host:&BrowserHost,pending:&Cell<Option<(i32,Phase)>>,phase:Phase,method:&str,params:Option<&mut DictionaryValue>){
    let id=host.execute_dev_tools_method(0,Some(&CefString::from(method)),params);
    pending.set((id>0).then_some((id,phase)));
}

pub(super) fn check_workflow(state:&Shared<State>,tab:TabId) {
    if state.fixture_origin.is_some()||state.active_tab()!=Some(tab)||state.window.borrow().as_ref().is_some_and(|w|w.is_minimized()!=0){return;}
    let Some(browser)=state.views.borrow().get(&tab).and_then(|v|v.browser()) else{return;};
    let Some(doc)=address(&browser).filter(|s|is_run(s)) else{return;};
    let Some(host)=browser.host() else{return;};
    let (epoch,should_schedule)={
        let mut visuals=state.visuals.borrow_mut();
        let schedule=!visuals.1.replace(true);
        let v=visuals.0.entry(tab).or_default();
        v.registration.take();
        v.workflow_doc=doc.clone();
        (v.epoch,schedule)
    };
    let pending=Shared::new(Cell::new(None));
    let mut observer=WorkflowObserver::new(Shared::downgrade(state),tab,browser.identifier(),epoch,doc,pending.clone());
    if let Some(registration)=host.add_dev_tools_message_observer(Some(&mut observer)){
        if let Some(v)=state.visuals.borrow_mut().0.get_mut(&tab){v.registration=Some(registration);}
        send(&host,&pending,Phase::Tree,"Page.getFrameTree",None);
    }
    if should_schedule {
        let mut tick=WorkflowTick::new(Shared::downgrade(state));
        if post_delayed_task(ThreadId::UI,Some(&mut tick),10_000)==0 {state.visuals.borrow().1.set(false);}
    }
}

wrap_task! {
    struct WorkflowTick { state:Weak<State> }
    impl Task {
        fn execute(&self){
            if let Some(state)=self.state.upgrade(){
                state.visuals.borrow().1.set(false);
                if let Some(id)=state.active_tab(){check_workflow(&state,id);}
            }
        }
    }
}

wrap_dev_tools_message_observer! {
    struct WorkflowObserver {state:Weak<State>,tab:TabId,browser_id:i32,epoch:u64,doc:String,pending:Shared<Cell<Option<(i32,Phase)>>>}
    impl DevToolsMessageObserver {
        fn on_dev_tools_method_result(&self,browser:Option<&mut Browser>,message_id:i32,success:i32,result:Option<&[u8]>){
            let Some((_,phase))=self.pending.get().filter(|(id,_)|*id==message_id) else{return;};
            self.pending.set(None);
            let Some(s)=self.state.upgrade().filter(|s|s.active_tab()==Some(self.tab)) else{return;};
            let Some(b)=browser.filter(|b|b.identifier()==self.browser_id&&address(b).as_deref()==Some(&self.doc)) else{return;};
            if !s.visuals.borrow().get(self.tab).is_some_and(|v|v.epoch==self.epoch&&v.workflow_doc==self.doc){return;}
            let Some(host)=b.host() else{return;};
            let Some(body)=result.filter(|r|success!=0&&r.len()<=64*1024).and_then(|r|serde_json::from_slice::<serde_json::Value>(r).ok()) else{return;};
            match phase{
                Phase::Tree=>{
                    if body.pointer("/frameTree/frame/url").and_then(|v|v.as_str())!=Some(&self.doc){return;}
                    let Some(frame)=body.pointer("/frameTree/frame/id").and_then(|v|v.as_str()) else{return;};
                    let Some(mut p)=dictionary_value_create() else{return;};
                    p.set_string(Some(&CefString::from("frameId")),Some(&CefString::from(frame)));
                    p.set_string(Some(&CefString::from("worldName")),Some(&CefString::from("hwigoat-run-status")));
                    send(&host,&self.pending,Phase::World,"Page.createIsolatedWorld",Some(&mut p));
                },
                Phase::World=>{
                    let Some(ctx)=body.get("executionContextId").and_then(|v|v.as_i64()).and_then(|i|i32::try_from(i).ok()).filter(|i|*i>0) else{return;};
                    let Some(mut p)=dictionary_value_create() else{return;};
                    p.set_int(Some(&CefString::from("contextId")),ctx);
                    p.set_bool(Some(&CefString::from("returnByValue")),1);
                    p.set_bool(Some(&CefString::from("allowUnsafeEvalBlockedByCSP")),0);
                    p.set_string(Some(&CefString::from("expression")),Some(&CefString::from(RUN_SCRIPT)));
                    send(&host,&self.pending,Phase::Result,"Runtime.evaluate",Some(&mut p));
                },
                Phase::Result=>{
                    let status=match body.pointer("/result/value").and_then(|v|v.as_str()){
                        Some("success")=>"success",Some("failure")=>"failure",_=>"",
                    };
                    {
                        let mut visuals=s.visuals.borrow_mut();
                        let Some(v)=visuals.0.get_mut(&self.tab) else{return;};
                        if v.workflow==status{return;}
                        v.workflow=status;
                    }
                    chrome_bridge::trace(&format!("tab-visual: workflow={status}"));
                    s.sync_tab_visual(self.tab);
                },
            }
        }
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn favicon_url_policy_and_base64(){
        let page=Url::parse("https://github.com/a/b").unwrap();
        assert!(allowed_icon(&page,"https://github.githubassets.com/favicon.ico").is_some());
        for u in ["http://github.com/favicon.ico","https://a@github.com/favicon.ico","file:///favicon.png","https://127.0.0.1/x","https://hwigoat.localhost/x"] {
            assert!(allowed_icon(&page,u).is_none(),"{u}");
        }
        let local=Url::parse("http://127.0.0.2:9000/").unwrap();
        assert!(allowed_icon(&local,"http://127.0.0.2:9000/icon.png").is_some());
        assert!(is_run("https://github.com/o/r/actions/runs/42"));
        assert!(!is_run("https://github.com/o/r/actions/runs/42/job/11"));
        assert!(!is_run("https://github.com.example.org/o/r/actions/runs/42"));
        assert_eq!(encoded(b"abcde"),"YWJjZGU=");
    }
    #[test] fn begin_navigation_invalidates_transient_identity(){
        let mut v=Visuals::default();v.navigate(7);
        v.0.get_mut(&7).unwrap().favicon="old".into();
        let was=v.get(7).unwrap().epoch;v.navigate(7);
        assert_ne!(was,v.get(7).unwrap().epoch);
        assert!(v.get(7).unwrap().favicon.is_empty());
    }
}
