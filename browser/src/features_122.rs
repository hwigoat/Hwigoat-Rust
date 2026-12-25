// 1.2.2: local omnibox suggestions and native WebView2 download registry.
use super::*;
use std::collections::HashSet;
use webview2_com::{DownloadStartingEventHandler,StateChangedEventHandler,take_pwstr};
use webview2_com::Microsoft::Web::WebView2::Win32::{
    ICoreWebView2_4, ICoreWebView2DownloadOperation,
    COREWEBVIEW2_DOWNLOAD_STATE_IN_PROGRESS,COREWEBVIEW2_DOWNLOAD_STATE_COMPLETED,
    COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_USER_PAUSED,COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_USER_CANCELED,
};

#[derive(Clone,Serialize,Debug,PartialEq,Eq)]
pub(super) struct Suggestion{pub url:String,pub title:String,pub completion:String}
pub(super) fn suggest(saved:&Saved,raw:&str)->Vec<Suggestion>{
    let q=raw.trim().to_lowercase();
    if q.is_empty()||q.chars().count()>256{return vec![];}
    let host_query=q.strip_prefix("https://").or_else(||q.strip_prefix("http://")).unwrap_or(&q);
    let bare=host_query.strip_prefix("www.").unwrap_or(host_query);
    let host_only=!bare.contains('/')&&!bare.contains(char::is_whitespace)&&!bare.contains('?')&&!bare.contains('#');
    let mut candidates=Vec::new();
    for (n,e) in saved.history.iter().chain(saved.bookmarks.iter()).take(800).enumerate(){
        if !allowed(&e.url)||auth_url(&e.url)||sensitive_url(&e.url){continue;}
        let Ok(u)=url::Url::parse(&e.url) else{continue;};
        let Some(host)=u.host_str() else{continue;};
        let host=host.to_lowercase();
        let simple=host.strip_prefix("www.").unwrap_or(&host);
        let title=e.title.to_lowercase();
        let full=e.url.to_lowercase();
        let prefix=host_only&&(simple.starts_with(bare)||host.starts_with(host_query));
        if prefix{
            let mut origin=u.clone();origin.set_path("/");origin.set_query(None);origin.set_fragment(None);
            let display=if q.starts_with("www.") {host.clone()}else if q.contains("://"){origin.as_str().trim_end_matches('/').to_owned()}else{simple.to_owned()};
            let completion=if display.to_lowercase().starts_with(&q){display}else{String::new()};
            candidates.push((0,n,Suggestion{url:origin.to_string(),title:simple.to_owned(),completion}));
        }
        let score=if title.starts_with(&q){1}else if full.starts_with(&q)||full.trim_start_matches("https://").trim_start_matches("http://").trim_start_matches("www.").starts_with(&q){2}else if q.chars().count()>=2&&(title.contains(&q)||full.contains(&q)){3}else{continue};
        candidates.push((score,n,Suggestion{url:e.url.clone(),title:e.title.chars().take(180).collect(),completion:String::new()}));
    }
    candidates.sort_by_key(|(score,n,_)|(*score,*n));
    let mut seen=HashSet::new();
    candidates.into_iter().filter_map(|(_,_,s)|if seen.insert(s.url.clone()){Some(s)}else{None}).take(6).collect()
}
#[derive(Deserialize)]
pub(super) struct SuggestRequest{pub seq:u32,pub query:String}

#[derive(Clone,Serialize,PartialEq,Eq)]
pub(super) struct DownloadRow{
    pub id:u64,pub name:String,pub received:i64,pub total:i64,pub status:&'static str,pub can_resume:bool,
}
struct DownloadItem{tab:u64,private:bool,path:PathBuf,row:DownloadRow,op:Option<ICoreWebView2DownloadOperation>}
thread_local!{
    static DOWNLOADS:RefCell<Vec<DownloadItem>>=RefCell::new(Vec::new());
    static NEXT_DOWNLOAD:Cell<u64>=Cell::new(1);
}
fn download_path(op:&ICoreWebView2DownloadOperation)->Option<PathBuf>{
    let mut path=windows_core::PWSTR::null();
    unsafe{op.ResultFilePath(&mut path).ok()?;}
    let s=take_pwstr(path);
    if s.is_empty(){None}else{Some(PathBuf::from(s))}
}
fn busy(row:&DownloadRow)->bool{
    row.status=="downloading"||row.status=="paused"||(row.status=="interrupted"&&row.can_resume)
}
fn visible(item:&DownloadItem,private:bool,tab:u64)->bool{
    if private{item.private&&item.tab==tab}else{!item.private}
}
pub(super) fn download_rows(private:bool,tab:u64)->Vec<DownloadRow>{
    DOWNLOADS.with(|d|d.borrow().iter().rev().filter(|i|visible(i,private,tab)).take(100).map(|i|i.row.clone()).collect())
}
pub(super) fn busy_count(tab:u64)->u32{
    DOWNLOADS.with(|d|d.borrow().iter().filter(|i|i.tab==tab&&busy(&i.row)).count() as u32)
}
pub(super) fn download_count(private:bool,tab:u64)->usize{
    DOWNLOADS.with(|d|d.borrow().iter().filter(|i|visible(i,private,tab)&&busy(&i.row)).count())
}
pub(super) fn polling_needed()->bool{
    DOWNLOADS.with(|d|d.borrow().iter().any(|i|i.row.status=="downloading"))
}
pub(super) fn register_downloads(v:&WebView,tab:u64,private:bool,proxy:ScopedProxy){
    let Ok(core)=v.webview().cast::<ICoreWebView2_4>() else{return;};
    let p=proxy.inner.clone();
    let handler=DownloadStartingEventHandler::create(Box::new(move |_,args|{
        let Some(args)=args else{return Ok(());};
        // The callback supplies valid WebView2 event arguments on the owning UI thread.
        let op=unsafe{args.DownloadOperation()}?;
        let id=NEXT_DOWNLOAD.with(|n|{let id=n.get();n.set(id+1);id});
        let path=download_path(&op).unwrap_or_default();
        let name=path.file_name().map(|s|s.to_string_lossy().into_owned()).unwrap_or_else(||"Download".into());
        let row=DownloadRow{id,name,received:0,total:-1,status:"downloading",can_resume:false};
        DOWNLOADS.with(|d|d.borrow_mut().push(DownloadItem{tab,private,path,row,op:Some(op.clone())}));
        let q=p.clone();
        let state_handler=StateChangedEventHandler::create(Box::new(move |_,_|{
            let _=q.send_event(Msg::DownloadRefresh);Ok(())
        }));
        let mut token=0;
        let _=unsafe{op.add_StateChanged(&state_handler,&mut token)};
        let _=p.send_event(Msg::DownloadRefresh);
        // Do not override the engine's chosen path or suppress the native
        // download dialog/security prompts. Never launch downloaded executables.
        Ok(())
    }));
    let mut token=0;
    if let Err(e)=unsafe{core.add_DownloadStarting(&handler,&mut token)}{trace(&format!("Download event registration failed: {e}"));}
}
pub(super) fn poll_downloads()->bool{
    let operations:Vec<_>=DOWNLOADS.with(|d|d.borrow().iter().filter_map(|i|i.op.as_ref().map(|o|(i.row.id,o.clone(),i.row.clone()))).collect());
    let mut changed=false;
    for (id,op,mut row) in operations{
        let mut state=Default::default();
        if unsafe{op.State(&mut state)}.is_err(){continue;}
        let mut received=0i64;let mut total=-1i64;
        if unsafe{op.BytesReceived(&mut received)}.is_ok(){row.received=received.max(0);}
        if unsafe{op.TotalBytesToReceive(&mut total)}.is_ok(){row.total=total;}
        row.can_resume=false;
        if state==COREWEBVIEW2_DOWNLOAD_STATE_IN_PROGRESS{row.status="downloading";}
        else if state==COREWEBVIEW2_DOWNLOAD_STATE_COMPLETED{row.status="complete";}
        else{
            let mut reason=Default::default();let mut resume=Default::default();
            let _=unsafe{op.InterruptReason(&mut reason)};
            row.can_resume=unsafe{op.CanResume(&mut resume)}.is_ok()&&resume.as_bool();
            row.status=if reason==COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_USER_PAUSED{"paused"}
                else if reason==COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_USER_CANCELED{"cancelled"}
                else{"interrupted"};
            if row.status=="cancelled"{row.can_resume=false;}
        }
        let path=download_path(&op);
        if let Some(ref p)=path{if let Some(n)=p.file_name(){row.name=n.to_string_lossy().into_owned();}}
        DOWNLOADS.with(|d|{
            if let Some(i)=d.borrow_mut().iter_mut().find(|i|i.row.id==id){
                if i.row!=row{changed=true;i.row=row;}
                if let Some(p)=path{i.path=p;}
                if matches!(i.row.status,"complete"|"cancelled")||i.row.status=="interrupted"&&!i.row.can_resume{i.op=None;}
            }
        });
    }
    changed
}
pub(super) fn download_action(action:&str,id:u64,private:bool,tab:u64)->bool{
    if action=="download_clear"{
        DOWNLOADS.with(|d|d.borrow_mut().retain(|i|!visible(i,private,tab)||busy(&i.row)));
        return true;
    }
    // Only an engine-originated record in the current privacy scope may be acted on.
    let item=DOWNLOADS.with(|d|d.borrow().iter().find(|i|i.row.id==id&&visible(i,private,tab))
        .map(|i|(i.op.clone(),i.row.clone(),i.path.clone())));
    let Some((op,row,path))=item else{return false;};
    if action=="download_reveal"{
        if row.status!="complete"||!path.is_absolute()||!path.is_file(){return false;}
        return path.parent().filter(|p|p.is_dir()).map(|p|std::env::var_os("SystemRoot").map(|root|std::process::Command::new(PathBuf::from(root).join("explorer.exe")).arg(p).spawn().is_ok()).unwrap_or(false)).unwrap_or(false);
    }
    let Some(op)=op else{return false;};
    let result=unsafe{match action{
        "download_pause" if row.status=="downloading"=>op.Pause(),
        "download_resume" if row.can_resume=>op.Resume(),
        "download_cancel" if busy(&row)=>op.Cancel(),
        _=>return false
    }};
    if result.is_err(){return false;}
    // Resume may transition asynchronously; keep polling until state is confirmed.
    if action=="download_resume"{
        DOWNLOADS.with(|d|{if let Some(i)=d.borrow_mut().iter_mut().find(|i|i.row.id==id){i.row.status="downloading";i.row.can_resume=false;}});
    }
    if action=="download_cancel"{
        DOWNLOADS.with(|d|{if let Some(i)=d.borrow_mut().iter_mut().find(|i|i.row.id==id){i.row.status="cancelled";i.row.can_resume=false;i.op=None;}});
    }
    true
}
pub(super) fn prune_downloads(live:&HashSet<u64>){
    DOWNLOADS.with(|d|{
        let mut d=d.borrow_mut();
        d.retain(|i|!i.private||live.contains(&i.tab));
        let mut keep_finished=0;
        for i in d.iter_mut(){if !live.contains(&i.tab){i.op=None;}}
        // Bound history without discarding active or resumable operations.
        d.reverse();
        d.retain(|i|if busy(&i.row){true}else{keep_finished+=1;keep_finished<=100});
        d.reverse();
    });
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn host_prefix_and_title_suggestions(){
        let mut s=Saved::default();
        s.history=vec![Entry{url:"https://www.youtube.com/watch?v=abc".into(),title:"Music".into()},Entry{url:"https://example.com/".into(),title:"Example".into()},Entry{url:"https://accounts.google.com/".into(),title:"Google login".into()}].into();
        let rows=suggest(&s,"y");
        assert_eq!(rows[0].url,"https://www.youtube.com/");
        assert_eq!(rows[0].completion,"youtube.com");
        assert!(suggest(&s,"music").iter().any(|r|r.title=="Music"));
        assert!(suggest(&s,"accounts").is_empty());
        assert!(suggest(&s,"").is_empty());
        s.history.clear();assert!(suggest(&s,"y").is_empty());
    }
    #[test] fn download_busy_policy(){
        let mut row=DownloadRow{id:1,name:"file".into(),received:0,total:-1,status:"downloading",can_resume:false};
        assert!(busy(&row));row.status="paused";assert!(busy(&row));
        row.status="complete";assert!(!busy(&row));row.status="interrupted";row.can_resume=true;assert!(busy(&row));
        row.status="cancelled";row.can_resume=false;assert!(!busy(&row));
    }
}
