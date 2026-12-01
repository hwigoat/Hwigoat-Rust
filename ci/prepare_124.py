"""1.2.4 RC: targeted hardening, idle work reduction and everyday navigation."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(name,changes):
    p=root/name; s=p.read_text(encoding='utf-8')
    for old,new,count in changes:
        if s.count(old)!=count: raise RuntimeError(f'{name}: expected {count} of {old[:100]!r}, got {s.count(old)}')
        s=s.replace(old,new)
    p.write_text(s,encoding='utf-8')
for name in ('project/Cargo.toml','project/src/ui.html','test_ui.py','setup.go','make_brand.py'):
    p=root/name; s=p.read_text(encoding='utf-8'); assert '1.2.3' in s,name; p.write_text(s.replace('1.2.3','1.2.4'),encoding='utf-8')
edit('make_brand.py',[('0xFEEF04BD,0x10000,0x10002,0x30000,0x10002,0x30000','0xFEEF04BD,0x10000,0x10002,0x40000,0x10002,0x40000',1)])
edit('project/src/main.rs',[
('#[derive(Clone,Serialize,Deserialize)] struct Entry','#[derive(Clone,Serialize,Deserialize,PartialEq,Eq)] struct Entry',1),
('#[derive(Clone,Serialize,Deserialize)] #[serde(default)] struct Saved','#[derive(Clone,Serialize,Deserialize,PartialEq,Eq)] #[serde(default)] struct Saved',1),
('#[derive(Clone,Serialize,Deserialize)] struct WindowSession','#[derive(Clone,Serialize,Deserialize,PartialEq,Eq)] struct WindowSession',1),
('fn allowed(s:&str)->bool {url::Url::parse(s).map(|u|matches!(u.scheme(),"http"|"https") && u.host_str().is_some() && u.username().is_empty() && u.password().is_none()).unwrap_or(false)}', '''const SESSION_LIMIT:u64=32*1024*1024;
fn allowed(s:&str)->bool {
    if s.len()>8192||s.chars().any(char::is_control){return false;}
    url::Url::parse(s).map(|u|matches!(u.scheme(),"http"|"https") && u.host_str().map(|h|!matches!(h.trim_end_matches('.'),"hwigoat.localhost"|"hwigoat-test.localhost")).unwrap_or(false) && u.username().is_empty() && u.password().is_none()).unwrap_or(false)
}
// Treat OAuth codes/tokens as transient. Do not persist or suggest them.
fn sensitive_url(s:&str)->bool{
    let Ok(u)=url::Url::parse(s) else{return true;};
    let mut code=false;let mut state=false;let mut token=false;
    for (k,_) in u.query_pairs().chain(url::form_urlencoded::parse(u.fragment().unwrap_or("").as_bytes())){
        match k.to_ascii_lowercase().as_str(){
            "code"=>code=true,"state"|"session_state"=>state=true,
            "access_token"|"id_token"|"refresh_token"|"oauth_token"|"samlresponse"=>token=true,_=>{}
        }
    }
    token||code&&(state||auth_url(s))
}
fn durable_entry(e:&Entry)->Option<Entry>{
    if !allowed(&e.url){return None;}
    if !sensitive_url(&e.url){return Some(e.clone());}
    let mut u=url::Url::parse(&e.url).ok()?;u.set_path("/");u.set_query(None);u.set_fragment(None);
    Some(Entry{title:u.host_str()?.to_owned(),url:u.to_string()})
}
fn sanitize_saved(s:&mut Saved){
    for entries in [&mut s.history,&mut s.bookmarks,&mut s.shortcuts]{entries.retain(|e|allowed(&e.url)&&!sensitive_url(&e.url));}
    s.tabs=s.tabs.iter().filter_map(durable_entry).collect();
    for w in &mut s.windows{w.tabs=w.tabs.iter().filter_map(durable_entry).collect();w.active=w.active.min(w.tabs.len().saturating_sub(1));}
    s.active=s.active.min(s.tabs.len().saturating_sub(1));
}
fn safe_address(raw:&str)->Option<String>{
    let s=raw.trim();if s.is_empty()||s.len()>8192||s.chars().any(char::is_control){return None;}
    if let Some(u)=normalized_http(s){return Some(u);}
    let lower=s.to_ascii_lowercase();
    if ["http:","https:","file:","javascript:","data:","vbscript:","blob:","about:","hwigoat:"].iter().any(|p|lower.starts_with(*p))||(!s.contains(char::is_whitespace)&&s.contains("://")){return None;}
    // Do not send malformed credential-bearing host input to a search provider.
    if !s.contains(char::is_whitespace)&&s.contains('@')&&s.contains('.')&&s.contains(':'){return None;}
    let u=address(s);if allowed(&u){Some(u)}else{None}
}''',1),
('    if matches!(u.scheme(), "http" | "https") && u.host_str().is_some()\n        && u.username().is_empty() && u.password().is_none() {','    if allowed(s) {',1),
('let _=q.send_event(Msg::Title(id,s));','let _=q.send_event(Msg::Title(id,s.chars().take(512).collect()));',1),
('if !t.private{let e=t.entry.clone();app.saved.history.retain','if !t.private&&!sensitive_url(&t.entry.url){let e=t.entry.clone();app.saved.history.retain',2),
('else if allowed(&t.entry.url){if self.saved.bookmarks','else if allowed(&t.entry.url)&&!sensitive_url(&t.entry.url){if self.saved.bookmarks',1),
('!t.private && allowed(&t.entry.url) && self.saved.shortcuts','!t.private && allowed(&t.entry.url) && !sensitive_url(&t.entry.url) && self.saved.shortcuts',1),
('if let Some(u)=candidate{if self.saved.shortcuts','if let Some(u)=candidate.filter(|u|!sensitive_url(u)){if self.saved.shortcuts',1),
('if !t.private{self.closed.push(t.entry);','if !t.private&&!sensitive_url(&t.entry.url){self.closed.push(t.entry);',1),
('"restore"=>{if let Some(e)=self.closed.pop(){self.add(e,false);self.panel=false;}},"navigate"=>{let u=address(&c.value);','"restore"=>{if !self.tabs.get(self.active).map(|t|t.private).unwrap_or(false){if let Some(e)=self.closed.pop(){self.add(e,false);self.panel=false;}}},"navigate"=>{let Some(u)=safe_address(&c.value) else{self.notice="Invalid or unsupported address; not sent to search.".into();self.sync();return;};',1),
('"duplicate_tab"=>{if let Some(t)=self.tabs.get(self.active){','"duplicate_tab"=>{let index=if c.id==0{Some(self.active)}else{self.tabs.iter().position(|t|t.id==c.id)};if let Some(t)=index.and_then(|i|self.tabs.get(i)){',1),
('"select"=>{if let Some(i)=self.tabs.iter().position(|t|t.id==c.id)','"open_url_tab"=>{if let Some(u)=safe_address(&c.value){let private=self.tabs.get(self.active).map(|t|t.private).unwrap_or(false);self.add(Entry{url:u.clone(),title:u},private);self.panel=false;}},"select"=>{if let Some(i)=self.tabs.iter().position(|t|t.id==c.id)',1),
('0x27=>Some(("forward",0)),_=>None','0x27=>Some(("forward",0)),0x44=>Some(("focus_address",0)),_=>None',1),
('0x4c=>Some(("focus_address",0)),0x54','0x4c|0x4b=>Some(("focus_address",0)),0x21=>Some(("previous_tab",0)),0x22=>Some(("next_tab",0)),0x54',1),
('let tabs:Vec<Entry>=app.tabs.iter().filter(|t|!t.private).map(|t|t.entry.clone()).collect();','let tabs:Vec<Entry>=app.tabs.iter().filter(|t|!t.private).filter_map(|t|durable_entry(&t.entry)).collect();',1),
('    let bytes=serde_json::to_vec(saved)?;\n    let temp=path.with_extension("tmp");\n    let mut file=fs::File::create(&temp)?;\n    file.write_all(&bytes)?;\n    file.sync_all()?;\n    drop(file);\n    fs::rename(temp,path)?;\n    Ok(())','''    let mut clean=saved.clone();sanitize_saved(&mut clean);
    let bytes=serde_json::to_vec(&clean)?;
    if bytes.len() as u64>SESSION_LIMIT{return Err("Session exceeds safe size limit".into());}
    let temp=path.with_extension(format!("{}.{}.tmp",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_nanos()));
    let mut file=fs::OpenOptions::new().write(true).create_new(true).open(&temp)?;
    let result=(||->std::io::Result<()>{file.write_all(&bytes)?;file.sync_all()?;drop(file);fs::rename(&temp,path)?;Ok(())})();
    if result.is_err(){let _=fs::remove_file(&temp);}result?;Ok(())''',1),
('fn start_writer(path:PathBuf)', '''fn read_session_bytes(path:&Path)->std::io::Result<Vec<u8>>{
    use std::io::Read;
    let f=fs::File::open(path)?;
    if f.metadata()?.len()>SESSION_LIMIT{return Err(std::io::Error::new(std::io::ErrorKind::InvalidData,"Session exceeds safe size limit; original preserved"));}
    let mut bytes=Vec::new();f.take(SESSION_LIMIT+1).read_to_end(&mut bytes)?;
    if bytes.len() as u64>SESSION_LIMIT{return Err(std::io::Error::new(std::io::ErrorKind::InvalidData,"Session exceeds safe size limit"));}Ok(bytes)
}
fn start_writer(path:PathBuf)''',1),
('match fs::read(&path){\n        Ok(b)=>match serde_json::from_slice(&b)','match read_session_bytes(&path){\n        Ok(b)=>match serde_json::from_slice(&b)',2),
('    let mut sessions=std::mem::take(&mut global.windows);','    sanitize_saved(&mut global);\n    let mut sessions=std::mem::take(&mut global.windows);',1),
('if app.save_due.take().is_some(){global=app.saved.clone();global.tabs.clear();global.windows.clear();global.active=0;settings_changed=true;changed=true;}','''if app.save_due.take().is_some(){
                        app.saved.tabs.clear();app.saved.windows.clear();app.saved.active=0;
                        if app.saved!=global{global=app.saved.clone();settings_changed=true;}
                        changed=true;
                    }''',1),
('next_download_tick=Instant::now()+Duration::from_millis(300);','next_download_tick=Instant::now()+Duration::from_millis(if windows.values().any(|w|w.app.panel){300}else{1000});',1),
('''                if last_tab{if let Some(w)=windows.get_mut(&id){w.app.tabs.clear();w.app.active=0;}}
                let snapshot=snapshot_windows(&global,&windows);
                // Preserve the final session before dropping the WebViews.
                windows.clear();
                if let Some((tx,worker))=writer.take(){drop(tx);let _=worker.join();}
                let durable=write_session(&path,&snapshot).is_ok();
                if !durable{let _=fs::write(path.with_extension("error.log"),"Final session save failed; update skipped.");}
                if apply&&durable{let _=spawn_upgrade("--upgrade-exit",&request,None);}
                *flow=ControlFlow::Exit;return;
            }
            windows.remove(&id);changed=true;''','''                let mut snapshot=snapshot_windows(&global,&windows);
                if last_tab{snapshot.tabs.clear();snapshot.windows.clear();snapshot.active=0;}
                // Do not destroy tabs before a durable write succeeds.
                for w in windows.values_mut(){w.app.save_tx.take();}
                if let Some((tx,worker))=writer.take(){drop(tx);let _=worker.join();}
                if write_session(&path,&snapshot).is_ok(){
                    windows.clear();if apply{let _=spawn_upgrade("--upgrade-exit",&request,None);}
                    *flow=ControlFlow::Exit;return;
                }
                let (tx,worker)=start_writer(path.clone());
                for w in windows.values_mut(){w.app.save_tx=Some(tx.clone());}
                writer=Some((tx,worker));
                let _=fs::write(path.with_extension("error.log"),"Final session save failed; browser retained.");
                if let Some(w)=windows.get_mut(&id){w.app.notice="Session save failed. Free disk space or check folder access, then retry closing.".into();w.app.sync();}
            }else{windows.remove(&id);changed=true;}''',1),
('''        if now>=next_memory{
            // Never unload the controller while a drag is in progress.
            if active_drag.is_none(){for w in windows.values_mut(){let app=&mut w.app;if app.saved.memory_saver{app.layout();if app.saved.auto_release{app.release_background(true);}app.sync();}}}
            next_memory=now+Duration::from_secs(30);
        }
        // Wait on the earliest timer; idle windows do not need a busy loop.
        let mut due=next_memory;''','''        let memory_due=windows.values().any(|w|w.app.saved.memory_saver&&w.app.saved.auto_release&&w.app.tabs.iter().enumerate().any(|(i,t)|i!=w.app.active&&!t.private&&t.view.is_some()));
        if memory_due&&now>=next_memory{
            if active_drag.is_none(){for w in windows.values_mut(){let app=&mut w.app;if app.saved.memory_saver&&app.saved.auto_release{app.release_background(true);}}}
            next_memory=now+Duration::from_secs(30);
        }
        let mut due=if memory_due{Some(next_memory)}else{None};''',1),
('''        if startup_agent.is_some(){due=due.min(next_upgrade_poll);}
        if windows.values().any(|w|w.app.panel){due=due.min(next_status);}
        for w in windows.values(){if !w.started{due=due.min(w.created+Duration::from_secs(3));}}
        if let Some(d)=dirty_due{due=due.min(d);}
        if active_drag.is_some(){due=due.min(next_drag_tick);}
        if polling_needed(){due=due.min(next_download_tick);}
        *flow=ControlFlow::WaitUntil(due);''','''        let mut schedule=|t:Instant|{due=Some(due.map(|d|d.min(t)).unwrap_or(t));};
        if startup_agent.is_some(){schedule(next_upgrade_poll);}
        if windows.values().any(|w|w.app.panel){schedule(next_status);}
        for w in windows.values(){if !w.started{schedule(w.created+Duration::from_secs(3));}}
        if let Some(d)=dirty_due{schedule(d);}
        if active_drag.is_some(){schedule(next_drag_tick);}
        if polling_needed(){schedule(next_download_tick);}
        *flow=due.map(ControlFlow::WaitUntil).unwrap_or(ControlFlow::Wait);''',1),
('next_status=now+Duration::from_secs(2);','next_status=now+Duration::from_secs(10);',1),
('wry::http::Response::builder().header("Content-Type","text/html; charset=utf-8").body(std::borrow::Cow::Borrowed(include_bytes!("ui.html").as_slice())).unwrap()','wry::http::Response::builder().header("Content-Type","text/html; charset=utf-8").header("Content-Security-Policy","frame-ancestors \'none\'").header("X-Content-Type-Options","nosniff").header("Referrer-Policy","no-referrer").body(std::borrow::Cow::Borrowed(include_bytes!("ui.html").as_slice())).unwrap()',2),
('mod tests {','''mod tests {
    #[test] fn security_and_session_redaction(){
        use super::{safe_address,sensitive_url,durable_entry,sanitize_saved};
        assert!(safe_address("https://user:pass@example.com/").is_none());
        assert!(safe_address("https://hwigoat.localhost/").is_none());
        assert!(safe_address("javascript:alert(1)").is_none());
        assert!(safe_address("https://example.com/\\nhello").is_none());
        assert!(safe_address("hello world").unwrap().contains("hello+world"));
        assert!(sensitive_url("https://example.com/callback?code=secret&state=x"));
        assert!(sensitive_url("https://example.com/#access_token=secret"));
        assert!(!sensitive_url("https://example.com/?code=example"));
        let e=Entry{url:"https://example.com/callback?code=secret&state=x".into(),title:"secret".into()};
        let clean=durable_entry(&e).unwrap();assert_eq!(clean.url,"https://example.com/");assert_eq!(clean.title,"example.com");
        let mut saved=Saved::default();saved.history.push(e.clone());saved.tabs.push(e);sanitize_saved(&mut saved);
        assert!(saved.history.is_empty());assert_eq!(saved.tabs[0].url,"https://example.com/");
    }''',1),
])
edit('project/src/features_122.rs',[
('if !allowed(&e.url)||auth_url(&e.url){continue;}','if !allowed(&e.url)||auth_url(&e.url)||sensitive_url(&e.url){continue;}',1),
('std::process::Command::new("explorer.exe").arg(p).spawn().is_ok()','std::env::var_os("SystemRoot").map(|root|std::process::Command::new(PathBuf::from(root).join("explorer.exe")).arg(p).spawn().is_ok()).unwrap_or(false)',1),
])
edit('project/src/ui.html',[
("base-uri 'none'; form-action 'none'", "base-uri 'none'; form-action 'none'; object-src 'none'; frame-src 'none'",1),
("const paths={download:",'''const paths={warning:'<path d="M12 3 2 21h20L12 3zM12 9v5m0 3v1"/>',download:''',1),
("$('siteIcon').replaceChildren(icon(s.private_active?'private':'globe'));",'''const insecure=typeof s.url==='string'&&s.url.startsWith('http:');
$('siteIcon').replaceChildren(icon(insecure?'warning':s.private_active?'private':'globe'));
$('siteIcon').title=insecure?'HTTP: connection is not encrypted':s.url?.startsWith('https:')?'HTTPS address; not a certificate or site trust guarantee':'Site address';
$('siteIcon').setAttribute('aria-label',$('siteIcon').title);$('siteIcon').dataset.transport=insecure?'http':'other';''',1),
('</style><body>', '''#siteIcon[data-transport=http]{color:#e4a44a}body.light #siteIcon[data-transport=http]{color:#9c5200}
#tabSearchResults .duplicate{flex:none;padding:6px 8px;font-size:11px;border:1px solid var(--line);border-radius:6px}
</style><body>''',1),
('row.append(select,tabAudioButton(t),close);f.append(row);','const duplicate=button("복제",()=>send("duplicate_tab","",t.id));duplicate.className="duplicate";duplicate.setAttribute("aria-label","검색 결과 탭 복제");row.append(select,tabAudioButton(t),duplicate,close);f.append(row);',1),
('b.title=e.url;row.append(b);if(action)','b.title=e.url;let middle=null;b.addEventListener("pointerdown",event=>{if(event.button===1){event.preventDefault();middle={id:event.pointerId,x:event.clientX,y:event.clientY};}});b.addEventListener("mousedown",event=>{if(event.button===1)event.preventDefault();});b.addEventListener("pointerup",event=>{if(event.button!==1)return;event.preventDefault();const m=middle;middle=null;if(m&&m.id===event.pointerId&&Math.hypot(event.clientX-m.x,event.clientY-m.y)<=8)send("open_url_tab",e.url);});b.addEventListener("pointerleave",()=>{middle=null;});b.addEventListener("pointercancel",()=>{middle=null;});b.addEventListener("auxclick",event=>{if(event.button===1)event.preventDefault();});row.append(b);if(action)',1),
("if(e.altKey&&!e.ctrlKey&&!e.shiftKey&&['ArrowLeft','ArrowRight'].includes(e.key))", "if(e.altKey&&!e.ctrlKey&&!e.shiftKey&&e.key.toLowerCase()==='d'){e.preventDefault();if(state.panel)send('focus_address');else window.focusAddress();return;}\nif(e.altKey&&!e.ctrlKey&&!e.shiftKey&&['ArrowLeft','ArrowRight'].includes(e.key))",1),
("if(k==='tab')action=e.shiftKey?'previous_tab':'next_tab';","if(k==='tab')action=e.shiftKey?'previous_tab':'next_tab';\n    else if(!e.shiftKey&&k==='pageup')action='previous_tab';\n    else if(!e.shiftKey&&k==='pagedown')action='next_tab';",1),
("['l','t','w','r','d'].includes", "['l','k','t','w','r','d'].includes",1),
("case'l':if(state.panel)","case'k':case'l':if(state.panel)",1),
('<kbd>Ctrl+L</kbd>','<kbd>Ctrl+L / K / Alt+D</kbd>',1),
('<kbd>Ctrl+Tab</kbd>','<kbd>Ctrl+Tab / PgDn</kbd>',1),
('<kbd>Ctrl+Shift+Tab</kbd>','<kbd>Ctrl+Shift+Tab / Ctrl+PgUp</kbd>',1),
])
edit('test_ui.py',[
("    page.locator('#address').fill('test query')",'''    # Transport warnings, additional shortcuts and per-result duplicate.
    render(panel=False,url='http://example.com/')
    assert page.locator('#siteIcon').get_attribute('data-transport')=='http'
    render(url='https://example.com/')
    assert page.locator('#siteIcon').get_attribute('data-transport')=='other'
    page.keyboard.press('Control+k')
    assert page.locator('#address').evaluate('e=>e===document.activeElement')
    page.keyboard.press('Alt+d')
    assert page.locator('#address').evaluate('e=>e.selectionStart===0 && e.selectionEnd===e.value.length')
    page.keyboard.press('Control+PageDown')
    assert page.evaluate('messages.at(-1).action')=='next_tab'
    page.keyboard.press('Control+PageUp')
    assert page.evaluate('messages.at(-1).action')=='previous_tab'
    render(panel=True,history=[dict(title='Example',url='https://example.com/')],bookmarks=[dict(title='Bookmark',url='https://www.naver.com/')])
    page.locator('#filter').fill('')
    for selector,expected in [('#history .entry button[title="https://example.com/"]','https://example.com/'),('#bookmarks .entry button[title="https://www.naver.com/"]','https://www.naver.com/')]:
        link=page.locator(selector)
        link.scroll_into_view_if_needed()
        page.evaluate('messages.length=0')
        link.click(button='middle')
        page.wait_for_function("messages.some(m=>m.action==='open_url_tab')")
        assert page.evaluate('messages.map(m=>m.action)')==['open_url_tab']
        assert page.evaluate('messages.at(-1).value')==expected
        page.evaluate('messages.length=0')
        link.click(button='right')
        assert page.evaluate('messages.length')==0
        link.click()
        assert page.evaluate('messages.map(m=>m.action)')==['navigate']
        assert page.evaluate('messages.at(-1).value')==expected
    page.locator('#tabSearch').fill('')
    page.locator('#tabSearchResults .duplicate').last.click()
    assert page.evaluate('messages.at(-1).action')=='duplicate_tab'
    assert page.evaluate('messages.at(-1).id')==state['tabs'][-1]['id']
    render(panel=False,history=[])
    page.locator('#address').fill('test query')''',1),
])
edit('update.go',[
(' "net/http"',' "net/http"\n "net/url"',1),
(''' h:=r.URL.Hostname()
 if r.URL.Scheme!="https"||r.URL.User!=nil||len(via)>8||!(h=="github.com"||h=="api.github.com"||h=="release-assets.githubusercontent.com"||h=="objects.githubusercontent.com"){return errors.New("untrusted update redirect")}''',''' if !trustedUpdateURL(r.URL)||len(via)>8{return errors.New("untrusted update redirect")}''',1),
('func parseVersion(s string)', '''func trustedUpdateURL(u *url.URL)bool{
 if u==nil||u.Scheme!="https"||u.User!=nil||u.Opaque!=""||(u.Port()!=""&&u.Port()!="443"){return false}
 h:=u.Hostname();return h=="github.com"||h=="api.github.com"||h=="release-assets.githubusercontent.com"||h=="objects.githubusercontent.com"
}
func boundedUpdateRead(path string,max int64)([]byte,error){
 info,e:=os.Lstat(path);if e!=nil{return nil,e};if !info.Mode().IsRegular()||info.Size()>max{return nil,errors.New("invalid update metadata file")}
 f,e:=os.Open(path);if e!=nil{return nil,e};defer f.Close()
 actual,e:=f.Stat();if e!=nil{return nil,e};if !os.SameFile(info,actual)||!actual.Mode().IsRegular(){return nil,errors.New("update metadata changed")}
 b,e:=io.ReadAll(io.LimitReader(f,max+1));if e!=nil{return nil,e};if int64(len(b))>max{return nil,errors.New("oversized update metadata")};return b,nil
}
func parseVersion(s string)''',1),
('if len(data)>8192||len(key)!=ed25519.PublicKeySize','if len(data)>8192||len(sig)>1024||len(key)!=ed25519.PublicKeySize',1),
('req,e:=http.NewRequest("GET",url,nil);if e!=nil{return nil,e}','req,e:=http.NewRequest("GET",url,nil);if e!=nil{return nil,e};if !trustedUpdateURL(req.URL)||limit<=0||limit>maxUpdate{return nil,errors.New("untrusted update URL or size limit")}',1),
('os.ReadFile(filepath.Join(root,"installed-version.txt"))','boundedUpdateRead(filepath.Join(root,"installed-version.txt"),128)',2),
('os.ReadFile(filepath.Join(dir,"update.json"))','boundedUpdateRead(filepath.Join(dir,"update.json"),8192)',1),
('os.ReadFile(filepath.Join(dir,"update.sig"))','boundedUpdateRead(filepath.Join(dir,"update.sig"),1024)',1),
('st,e:=os.Stat(path);if e!=nil{return m,"",e};if st.Size()!=m.Size','st,e:=os.Lstat(path);if e!=nil{return m,"",e};if !st.Mode().IsRegular()||st.Size()!=m.Size',1),
])
edit('update_test.go',[
('"encoding/json";"strings";"testing"','"encoding/json";"strings";"testing";"net/url";"os";"path/filepath"',1),
('func TestVersionOrdering', '''func TestUpdateOriginAndBounds(t *testing.T){
 for _,s:=range []string{"http://github.com/","https://github.com.evil.test/","https://user@github.com/","https://github.com:444/","file:///tmp/test"}{u,e:=url.Parse(s);if e!=nil||trustedUpdateURL(u){t.Fatal("accepted untrusted URL",s)}}
 for _,s:=range []string{"https://github.com/","https://api.github.com:443/","https://release-assets.githubusercontent.com/"}{u,e:=url.Parse(s);if e!=nil||!trustedUpdateURL(u){t.Fatal("rejected trusted URL",s)}}
 p:=filepath.Join(t.TempDir(),"state");if e:=os.WriteFile(p,[]byte("12345"),0600);e!=nil{t.Fatal(e)}
 if _,e:=boundedUpdateRead(p,4);e==nil{t.Fatal("accepted oversized local state")};if b,e:=boundedUpdateRead(p,5);e!=nil||string(b)!="12345"{t.Fatal("valid bounded read failed",e)}
}
func TestVersionOrdering''',1),
])
