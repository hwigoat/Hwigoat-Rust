"""Add native tab favicons and visible Actions run status to exact 1.2.5b."""
from pathlib import Path
import shutil, sys
root=Path(sys.argv[1])
here=Path(__file__).resolve().parent

def update(name,replacements):
    p=root/name
    s=p.read_text(encoding="utf-8")
    for old,new,count in replacements:
        assert s.count(old)==count,(name,old[:150],s.count(old),count)
        s=s.replace(old,new)
    p.write_text(s,encoding="utf-8")
for f in ("tab_visual.rs","actions_run_status.js"):
    shutil.copyfile(here/f,root/"project/src"/f)

update("project/src/main.rs",[
    ("mod features_122;","mod tab_visual;\nmod features_122;",1),
    ("enum Msg {Command", "enum Msg {IconReset(u64),Icon(u64,String,String),Workflow(u64,String,&'static str),Command",1),
    ("struct Tab {audio:", "struct Tab {visual:tab_visual::Visual,audio:",1),
    ("Tab{audio:TabAudio::default()", "Tab{visual:Default::default(),audio:TabAudio::default()",1),
    ("    register_audio_handlers(&v,id,self.proxy.clone());","    tab_visual::install(&v,id,self.proxy.clone());\n    register_audio_handlers(&v,id,self.proxy.clone());",1),
    ('"audio_unsupported":t.audio.unsupported}', '"audio_unsupported":t.audio.unsupported,"favicon":t.visual.favicon,"workflow":t.visual.workflow}',1),
    ("fn invalidate_ui(&self)",'''fn tab_visual_message(&mut self,msg:Msg){
    let (id,url,icon,status)=match msg{
        Msg::IconReset(id)=>(id,None,None,None),
        Msg::Icon(id,url,data)=>(id,Some(url),Some(data),None),
        Msg::Workflow(id,url,status)=>(id,Some(url),None,Some(status)),
        _=>return,
    };
    let Some(t)=self.tabs.iter_mut().find(|t|t.id==id)else{return;};
    if let Some(url)=url {
        if t.view.as_ref().and_then(|v|v.url().ok()).as_deref()!=Some(&url){return;}
        if let Some(icon)=icon{if t.visual.favicon==icon{return;}t.visual.favicon=icon;}
        if let Some(status)=status{if t.visual.workflow==status{return;}t.visual.workflow=status;}
    } else {
        if t.visual.favicon.is_empty()&&t.visual.workflow.is_empty(){return;}
        t.visual=Default::default();
    }
    self.sync();
}
fn probe_workflow(&self){
    if self.window.is_minimized(){return;}
    if let Some(t)=self.tabs.get(self.active){tab_visual::probe(t,self.proxy.clone());}
}
fn invalidate_ui(&self)''',1),
    ("            Event::UserEvent(Msg::DownloadRefresh)=>{poll_downloads();", "            Event::UserEvent(msg @ (Msg::IconReset(_)|Msg::Icon(..)|Msg::Workflow(..)))=>{app.tab_visual_message(msg);},\n            Event::UserEvent(Msg::DownloadRefresh)=>{poll_downloads();",1),
    ("                        Msg::DownloadStart(tab)=>", "                        msg @ (Msg::IconReset(_)|Msg::Icon(..)|Msg::Workflow(..))=>app.tab_visual_message(msg),\n                        Msg::DownloadStart(tab)=>",1),
    ('for w in windows.values(){if w.app.panel&&w.app.panel_page=="about"{w.app.sync();}}','for w in windows.values(){w.app.probe_workflow();if w.app.panel&&w.app.panel_page=="about"{w.app.sync();}}',1),
    ("t.view.take();t.audio.playing=false","t.view.take();t.visual=Default::default();t.audio.playing=false",1),
])
ui=root/"project/src/ui.html"
s=ui.read_text(encoding="utf-8")
start=s.index("// Derive glyphs from existing local session state.")
end=s.index("function structuralTabs",start)
s=s[:start]+'''// Render only bounded PNGs decoded by the browser runtime. Never use an
// arbitrary website URL as a resource in the trusted chrome WebView.
function tabAppearance(t){
    const url=typeof t.url==='string'?t.url:'';
    const insecure=/^http:/i.test(url);
    const blank=!url||url==='about:blank'||(url==='https://www.google.com/'&&/^(New tab|새 탭)$/i.test(t.title||''));
    const mode=t.private?'private':t.sleep?'sleep':blank?'tab_new':insecure?'insecure':t.low?'tab_low':'globe';
    const iconName=mode==='insecure'?'warning':mode;
    const png=t.favicon;
    const favicon=!t.sleep&&!blank&&typeof png==='string'&&png.length<=16384&&png.length%4===0&&/^iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(png)?png:'';
    const workflow=t.workflow==='success'||t.workflow==='failure'?t.workflow:'';
    const states=[t.private?'시크릿':'',t.sleep?'로딩 대기':t.low?'메모리 절약':'',insecure?'HTTP · 암호화되지 않음':'',blank?'새 탭':'',workflow==='success'?'GitHub Actions 성공':workflow==='failure'?'GitHub Actions 실패':''].filter(Boolean);
    return {mode:favicon?'favicon':mode,iconName,states,favicon,workflow};
}
function describeTab(label,t){
    const {mode,iconName,states,favicon,workflow}=tabAppearance(t);
    const visual=JSON.stringify([mode,favicon,workflow]);
    if(label.__hwigoatVisual!==visual){
        label.__hwigoatVisual=visual;label.dataset.iconMode=mode;
        const node=document.createElement('span');node.className='tab-site-visual';node.setAttribute('aria-hidden','true');
        if(favicon){
            const fallback=icon(iconName);node.append(fallback);
            const bytes=Uint8Array.from(atob(favicon),c=>c.charCodeAt(0));
            // Decode bytes locally in memory; the trusted shell's CSP still
            // rejects every image URL, including data: URLs.
            createImageBitmap(new Blob([bytes],{type:'image/png'})).then(bitmap=>{
                const image=document.createElement('canvas');image.width=16;image.height=16;
                const ctx=image.getContext('2d');
                if(ctx){ctx.drawImage(bitmap,0,0,16,16);fallback.replaceWith(image);}
                bitmap.close();
            }).catch(()=>{});
        }else node.append(icon(iconName));
        if(workflow){
            const mark=document.createElement('span');mark.className='run-mark '+workflow;
            mark.textContent=workflow==='success'?'✓':'×';node.append(mark);
        }
        label.firstElementChild.replaceWith(node);
    }
    const tooltip=[t.url,...states].filter(Boolean).join(' · ');
    if(label.title!==tooltip)label.title=tooltip;
    label.setAttribute('aria-label',[(t.title||t.url||'새 탭'),...states].join(' · '));
}
'''+s[end:]
s=s.replace("</style><body>",'''.tab-site-visual{position:relative;width:16px;height:16px;display:inline-grid;place-items:center;flex:0 0 16px}
.tab-site-visual canvas{width:16px;height:16px;object-fit:contain}.run-mark{position:absolute;right:-4px;bottom:-3px;display:grid;place-items:center;width:12px;height:12px;line-height:1;font:700 10px "Segoe UI",sans-serif;color:#fff;background:#15803d;border:1px solid var(--toolbar);border-radius:100%}.run-mark.failure{background:#b91c1c}
</style><body>''',1).replace("1.2.5b","1.2.5C")
ui.write_text(s,encoding="utf-8")
update("test_ui.py",[("1.2.5b","1.2.5C",(root/"test_ui.py").read_text(encoding="utf-8").count("1.2.5b"))])
update("setup.go",[
    ('const version = "1.2.6"', 'const version = "1.2.6"\nconst deploymentID = "261208_1.2.6b"',1),
    ('writeInstalledVersion(root,version)','writeInstalledVersion(root,deploymentID)',1),
])
update("update.go",[
    ("if newer(v,version){return v};return version","if newer(v,deploymentID){return v};return deploymentID",1),
])
update("project/src/main.rs",[
    ('concat!("update-agent-",env!("CARGO_PKG_VERSION"),".exe")','"update-agent-261208_1.2.6b.exe"',2),
    ('if windows.values().any(|w|w.app.panel&&w.app.panel_page=="about"){schedule(next_status);}', '''if windows.values().any(|w|(w.app.panel&&w.app.panel_page=="about")||
          (!w.app.window.is_minimized()&&w.app.tabs.get(w.app.active).is_some_and(|t|tab_visual::is_workflow(&t.entry.url)))){schedule(next_status);}''',1),
    ('    self.sync();\n}\nfn probe_workflow', '''    self.sync();
    if let Some(path)=std::env::var_os("HWIGOAT_125C_VISUAL_DIAGNOSTICS"){
        if let Ok(mut file)=fs::OpenOptions::new().create(true).append(true).open(path){
            if let Some(t)=self.tabs.iter().find(|t|t.id==id){
                let _=writeln!(file,"favicon={} workflow={}",!t.visual.favicon.is_empty(),t.visual.workflow);
            }
        }
    }
}
fn probe_workflow''',1),
])
update("setup.go",[
    ('if automatic && !newer(version,recordedVersion(root))','if automatic && !newer(deploymentID,recordedVersion(root))',1),
    ('"update-agent-"+version+".exe"','"update-agent-"+deploymentID+".exe"',1),
])
p=root/"test_ui.py"
s=p.read_text(encoding="utf-8")
i=s.index("    # Real browser mouse gestures")
s=s[:i]+'''    from io import BytesIO
    from PIL import Image
    import base64
    b=BytesIO();Image.new('RGBA',(16,16),(241,43,201,255)).save(b,format='PNG')
    png=base64.b64encode(b.getvalue()).decode()
    render(tabs=[dict(old_tabs[0],url='https://chatgpt.com/',favicon=png),old_tabs[1]])
    assert page.locator('#tabs .tab-site-visual canvas').first.evaluate('e=>Array.from(e.getContext("2d").getImageData(8,8,1,1).data)')==[241,43,201,255]
    for status,mark in [('success','✓'),('failure','×'),('','')]:
        render(tabs=[dict(old_tabs[0],url='https://github.com/o/r/actions/runs/42',favicon=png,workflow=status),old_tabs[1]])
        assert page.locator('#tabs .run-mark').all_text_contents() == ([mark] if mark else [])
    render(tabs=[dict(old_tabs[0],favicon='https://host.invalid/private.png'),old_tabs[1]])
    assert page.locator('#tabs .tab-site-visual canvas').count()==0
    render(tabs=old_tabs)
    # Exact run summary only; fixture transport is intercepted in Chromium.
    status_script=(Path(__file__).parent/'project/src/actions_run_status.js').read_text(encoding='utf-8')
    probe=browser.new_page()
    workflow_fixture=['Success','42']
    def intercept(route):
        value,run=workflow_fixture
        route.fulfill(status=200,content_type='text/html',body=f"""<turbo-frame id="repo-content-turbo-frame">
            <div class="actions-workflow-stats" role="region" aria-label="Workflow run summary" data-url="/o/r/actions/runs/{run}/summary_partial">
            <div class="col"><span class="mb-1">Status</span><span class="h4">{value}</span></div></div>
            <div class="col"><span class="mb-1">Status</span><span class="h4">Failure</span></div>
            </turbo-frame>""")
    probe.route('**/*',intercept)
    for value,run,expected in [('Success','42','success'),('Failure','42','failure'),('In progress','42',None),('Cancelled','42',None),('Success','43',None)]:
        workflow_fixture[:]=[value,run]
        probe.goto('https://github.com/o/r/actions/runs/42')
        assert probe.evaluate(status_script)==expected
    probe.goto('https://github.com.evil.invalid/o/r/actions/runs/42')
    assert probe.evaluate(status_script) is None
    probe.close()
'''+s[i:]
p.write_text(s,encoding="utf-8")
# Slow-path checkUpdate already supported literal dates in 1.2.5b, but the
# shipped normal startup/exit prepareUpgrade still required the v tag prefix.
update("upgrade_123.go",[
    ('sort.SliceStable(releases,func(i,j int)bool{return newer(strings.TrimPrefix(releases[i].Tag_name,"v"),strings.TrimPrefix(releases[j].Tag_name,"v"))})',
     '''sort.SliceStable(releases,func(i,j int)bool{
       a,aok:=releaseTagVersion(releases[i].Tag_name);b,bok:=releaseTagVersion(releases[j].Tag_name)
       if aok!=bok{return aok};return aok&&newer(a,b)
     })''',1),
    ('v:=strings.TrimPrefix(r.Tag_name,"v")\n  if r.Draft||r.Tag_name!="v"+v||!newer(v,floor){continue}',
     'v,ok:=releaseTagVersion(r.Tag_name)\n  if r.Draft||!ok||!newer(v,floor){continue}',1),
])
# Both the shipped v-prefixed discovery rule and the new literal rule must
# select the same signed ID without downgrading or replaying it.
with (root/"upgrade_123_test.go").open("a",encoding="utf-8") as f:
    f.write("""
func TestDatedDeploymentId(t *testing.T){
 const id="261208_1.2.6b"
 if id!=deploymentID{t.Fatal("wrong current ID")}
 for _,tag:=range []string{id,"v"+id}{
   got,ok:=releaseTagVersion(tag)
   if !ok||got!=id||!newer(got,"1.2.6")||newer(got,id){t.Fatalf("invalid compatibility: %q %q",tag,got)}
 }
 if newer("261208_1.2.5b","1.2.6"){t.Fatal("old core outranked bootstrap")}
}
""")
