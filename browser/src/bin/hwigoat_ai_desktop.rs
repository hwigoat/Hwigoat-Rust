#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]
//! Independent trusted chat UI; no browser/profile reuse. Inference only after a
//! reviewed user request. Real model runtime is deliberately gated in this proof.
#[path = "../local_ai.rs"]
mod local_ai;

#[cfg(windows)]
mod desktop {
    use super::local_ai::{Action, Backend, Broker, Model, Review};
    use serde::Deserialize;
    use serde_json::json;
    use std::{borrow::Cow, fs, io::Write, path::PathBuf, sync::{Arc, atomic::{AtomicBool, Ordering}}, thread, time::{Duration, Instant}};
    use tao::{dpi::{LogicalPosition, LogicalSize}, event::{Event, WindowEvent}, event_loop::{ControlFlow, EventLoopBuilder}, platform::windows::WindowExtWindows, window::WindowBuilder};
    use wry::{NewWindowResponse, Rect, WebContext, WebViewBuilder, WebViewBuilderExtWindows};
    use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_YESNO, MB_DEFBUTTON2, MB_ICONQUESTION, IDYES};
    const URL:&str = "hwigoat-ai://localhost/";
    fn origin(s:&str)->bool { matches!(s,URL|"hwigoat-ai://localhost"|"https://hwigoat-ai.localhost/"|"https://hwigoat-ai.localhost") }
    fn wide(s:&str)->Vec<u16>{s.encode_utf16().chain([0]).collect()}
    fn review_consent(hwnd:isize,preview:&str)->bool{
        // Native confirmation outside the renderer, default No.
        let title=wide("휘고트 AI · 로컬 처리 확인");
        let message=wide(&format!("아래 요청을 로컬 추론 프로세스로 전달할까요?\n\n{}\n\n외부 전송이나 컴퓨터 제어는 실행되지 않습니다.",preview));
        unsafe{MessageBoxW(hwnd as _,message.as_ptr(),title.as_ptr(),MB_YESNO|MB_DEFBUTTON2|MB_ICONQUESTION)==IDYES}
    }
    #[derive(Debug,Deserialize)]
    struct Command {
        action:String,
        #[serde(default)] id:u64,
        #[serde(default)] model:String,
        #[serde(default)] text:String,
        #[serde(default)] ui:bool,
        #[serde(default)] passed:bool,
    }
    enum Msg {Ui(Command),Finished{ id:u64, outcome:Result<String,String>, counts:(u32,u32) }}
    struct Active {
        id:u64,
        cancel:Arc<AtomicBool>,
        thread:thread::JoinHandle<()>,
    }
    fn log(path:&Option<PathBuf>,line:&str){
        if let Some(p)=path {
            if let Ok(mut f)=fs::OpenOptions::new().create(true).append(true).open(p){let _=writeln!(f,"{line}");}
        }
    }
    fn smoke_path()->Option<PathBuf>{
        if std::env::args().any(|x|x=="--ci-smoke") &&
            std::env::var("GITHUB_ACTIONS").as_deref()==Ok("true") &&
            std::env::var("GITHUB_REF").as_deref()==Ok("refs/heads/verify/dec28-hwigoat-ai-desktop") {
            std::env::var_os("HWIGOAT_AI_SMOKE_FILE").map(PathBuf::from)
        } else {None}
    }
    pub fn run()->Result<(),Box<dyn std::error::Error>>{
        let smoke=smoke_path();
        let demo=smoke.is_some()||std::env::args().any(|x|x=="--demo");
        // Model setting is intentionally unavailable pending exact reviewed runtime bundle,
        // model and OS sandbox gates. The normal executable cannot invoke a fixture.
        let configured=false;
        let base=PathBuf::from(std::env::var_os("LOCALAPPDATA").ok_or("No local app data")?)
            .join("HwigoatAI")
            .join("TrustedUi");
        let ev=EventLoopBuilder::<Msg>::with_user_event().build();
        let proxy=ev.create_proxy();
        let p=proxy.clone();
        let window=WindowBuilder::new()
            .with_title(if demo{"Hwigoat AI – 개발자 합성 시험"}else{"Hwigoat AI"})
            .with_inner_size(LogicalSize::new(1120,780))
            .with_min_inner_size(LogicalSize::new(650,460))
            .build(&ev)?;
        let hwnd=window.hwnd() as isize;
        let mut ctx=WebContext::new(Some(base));
        let view=WebViewBuilder::new_with_web_context(&mut ctx)
            .with_https_scheme(true)
            .with_custom_protocol("hwigoat-ai".into(),|_,r|{
                let valid=origin(&r.uri().to_string());
                wry::http::Response::builder()
                    .status(if valid {200}else{404})
                    .header("Content-Type","text/html; charset=utf-8")
                    .header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'none'; frame-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
                    .header("X-Content-Type-Options","nosniff")
                    .header("Referrer-Policy","no-referrer")
                    .body(if valid {Cow::Borrowed(include_bytes!("hwigoat_ai_ui.html").as_slice())}else{Cow::Borrowed(b"Not found".as_slice())}).unwrap()
            })
            .with_url(URL)
            .with_bounds(Rect{position:LogicalPosition::new(0,0).into(),size:window.inner_size().to_logical::<u32>(window.scale_factor()).into()})
            .with_navigation_handler(|u|origin(&u)||u=="about:blank")
            .with_new_window_req_handler(|_,_|NewWindowResponse::Deny)
            .with_devtools(false)
            .with_ipc_handler(move |r|{
                if origin(&r.uri().to_string())&&r.body().len()<=8192 {
                    if let Ok(c)=serde_json::from_str::<Command>(r.body()){let _=p.send_event(Msg::Ui(c));}
                }
            })
            .build(&window)?;
        let mut active:Option<Active>=None;
        let mut last_id=0u64;
        let mut ready=false;
        let mut smoke_step=0u8;
        let started=Instant::now();
        log(&smoke,"APP_STARTED · no inference broker created");
        ev.run(move |event,_,flow|{
            let _keep_ctx=&ctx;
            *flow=if smoke.is_some(){ControlFlow::WaitUntil(Instant::now()+Duration::from_millis(200))}else{ControlFlow::Wait};
            let emit=|v:serde_json::Value|{let _=view.evaluate_script(&format!("window.receiveNative?.({})",v));};
            match event {
                Event::WindowEvent{event:WindowEvent::Resized(size),..}=>{
                    let _=view.set_bounds(Rect{position:LogicalPosition::new(0,0).into(),size:size.to_logical::<u32>(window.scale_factor()).into()});
                }
                Event::WindowEvent{event:WindowEvent::CloseRequested,..}=>{
                    if let Some(a)=active.take(){a.cancel.store(true,Ordering::Release);let _=a.thread.join();}
                    *flow=ControlFlow::Exit;
                }
                Event::UserEvent(Msg::Ui(c))=>match c.action.as_str(){
                    "ready" if !ready=>{
                        ready=true;
                        emit(json!({"event":"ready","demo":demo,"configured":configured}));
                        if smoke.is_some() && c.ui && active.is_none(){
                            log(&smoke,"UI_READY · model picker, input, send, history; idle broker absent");
                            smoke_step=1;
                            let _=view.evaluate_script("document.getElementById('prompt').value='한국어 연결 검증 1';document.getElementById('prompt').dispatchEvent(new Event('input'));document.getElementById('send').click()");
                        }
                    }
                    "send" if ready&&active.is_none()&&c.id>last_id&&c.model=="gpt-oss-20b"&&c.text.len()<=2048&&!c.text.trim().is_empty()=>{
                        last_id=c.id;
                        let fail=|s:&str|emit(json!({"event":"done","id":c.id,"ok":false,"text":s,"configured":configured}));
                        if !demo {
                            fail("아직 검증된 GPT-OSS 20B 로컬 런타임이 설치되지 않았습니다. 이 개발판은 실제 추론이나 모델 다운로드를 시작하지 않습니다.");
                            return;
                        }
                        let review=match Review::selected_text(&c.text,false,Action::Chat,Model::SmolFixture) {
                            Ok(v)=>v,Err(e)=>{fail(&format!("요청을 준비하지 못했어요: {e}"));return}
                        };
                        let confirmed=if smoke.is_some(){true}else{review_consent(hwnd,&review.preview())};
                        let approved=match review.approve(confirmed){
                            Ok(v)=>v,Err(_)=>{fail("요청을 취소했습니다. 모델을 실행하지 않았습니다.");return}
                        };
                        let id=c.id;
                        let cancel=Arc::new(AtomicBool::new(false));let signal=cancel.clone();let p=proxy.clone();
                        let mode=if smoke.is_some()&&smoke_step==3{"slow"}else{"normal"};
                        log(&smoke,if mode=="slow"{"FIXTURE_SLOW_START"}else{"FIXTURE_NORMAL_START"});
                        let job=thread::spawn(move||{
                            let mut broker=Broker::new();
                            let outcome=broker.run(approved,Backend::Fixture(mode),&signal,Instant::now()+Duration::from_secs(60)).map_err(|e|e.to_string());
                            let counts=broker.counts();
                            let _=p.send_event(Msg::Finished{id,outcome,counts});
                        });
                        active=Some(Active{id,cancel,thread:job});
                        if smoke.is_some()&&smoke_step==3 {
                            // Cancellation comes from the actual trusted UI's button.
                            let _=view.evaluate_script("setTimeout(()=>document.getElementById('cancel').click(),700)");
                        }
                    }
                    "send" if active.is_none()&&c.id>last_id=>{
                        last_id=c.id;emit(json!({"event":"done","id":c.id,"ok":false,"text":"허용되지 않거나 너무 긴 요청입니다.","configured":configured}));
                    }
                    "cancel"=>{
                        if let Some(a)=active.as_ref().filter(|a|a.id==c.id){
                            a.cancel.store(true,Ordering::Release);
                            log(&smoke,"USER_CANCEL_SIGNAL");
                        }
                    }
                    "smoke_ack" if smoke.is_some()&&c.passed=>{
                        if smoke_step==2 {
                            log(&smoke,"PASS · Korean synthetic content rendered as text in actual conversation");
                            smoke_step=3;
                            let _=view.evaluate_script("document.getElementById('new').click();document.getElementById('prompt').value='한국어 취소 검증 2';document.getElementById('prompt').dispatchEvent(new Event('input'));document.getElementById('send').click()");
                        }else if smoke_step==4 {
                            log(&smoke,"PASS · cancellation rendered in UI; new conversation; idle/reap path complete");
                            log(&smoke,"HWIGOAT_AI_DESKTOP_SMOKE_PASS");*flow=ControlFlow::Exit;
                        }
                    }
                    _=>{}
                },
                Event::UserEvent(Msg::Finished{id,outcome,counts})=>{
                    if active.as_ref().map(|a|a.id)!=Some(id){return}
                    let a=active.take().unwrap();
                    let cancelled=a.cancel.load(Ordering::Acquire);
                    let _=a.thread.join();
                    log(&smoke,&format!("BROKER_COUNTS spawned={} reaped={}",counts.0,counts.1));
                    let reaped=counts.0==counts.1;
                    let (ok,text)=if !reaped {(false,"추론 프로세스 정리 실패. 앱을 종료하고 다시 확인해 주세요.".to_string())}else if cancelled{(false,"사용자 요청으로 중지했습니다.".to_string())}else{
                        match outcome{Ok(s)=>(true,s),Err(e)=>(false,format!("로컬 AI 요청 실패: {e}"))}
                    };
                    emit(json!({"event":"done","id":id,"ok":ok,"text":text,"configured":configured}));
                    if smoke.is_some()&&smoke_step==1&&ok&&counts==(1,1)&&text.contains("한국어 연결 검증 1"){
                        smoke_step=2;
                        let _=view.evaluate_script("window.ipc.postMessage(JSON.stringify({action:'smoke_ack',passed:document.querySelector('.message.ai .bubble')?.textContent.includes('한국어 연결 검증 1')&&document.getElementById('testBadge').style.display==='block'}))");
                    }else if smoke.is_some()&&smoke_step==3&&cancelled&&!ok&&counts==(1,1) {
                        smoke_step=4;
                        let _=view.evaluate_script("window.ipc.postMessage(JSON.stringify({action:'smoke_ack',passed:document.querySelector('.message.error .bubble')?.textContent.includes('중지했습니다')&&document.getElementById('history').children.length===2}))");
                    }
                }
                _=>{}
            }
            if smoke.is_some()&&started.elapsed()>Duration::from_secs(50){
                if let Some(a)=active.take(){a.cancel.store(true,Ordering::Release);let _=a.thread.join();}
                log(&smoke,"HWIGOAT_AI_DESKTOP_SMOKE_TIMEOUT");*flow=ControlFlow::Exit;
            }
        })
    }
}
fn main(){
    let args:Vec<String>=std::env::args().collect();
    // Broker fixture protocol is private to explicitly selected development mode.
    if args.get(1).map(String::as_str)==Some("--fixture-worker"){
        if args.len()==5{
            if let Ok(port)=args[4].parse::<u16>(){
                if local_ai::fixture_worker(&args[2],&args[3],port).is_ok(){return;}
            }
        }
        std::process::exit(2);
    }
    #[cfg(windows)]
    if desktop::run().is_err(){std::process::exit(1);}
    #[cfg(not(windows))]
    eprintln!("Hwigoat AI desktop requires Windows.");
}
