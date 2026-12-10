// The original UI remains the source of truth. Disable unported controls.
const unsupported = new Set(['new_window','window_drag','detach_tab','native_frame','memory_saver','auto_release','memory_mode','release_minutes','sleep','auto_update','upgrade_now','upgrade_later','check_update','open_update_center','open_claude','engine_tasks','diagnostics','copy_diagnostics','feedback','update_status']);
function previewDisable(){
  document.querySelectorAll('[data-a]').forEach(b=>{if(unsupported.has(b.dataset.a)){b.disabled=true;b.title='CEF 개발판: 아직 검증되지 않은 기능';}});
  document.querySelectorAll('[data-mode],#sleep,#memoryToggle,#autoRelease,#releaseMinutes,#updateToggle').forEach(b=>{b.disabled=true;b.title='CEF 개발판: 아직 이관하지 않은 기능';});
}
const originalRender=window.renderState;
document.body.classList.add('cef-integrated');
// The native overlay owns these actions; never leave duplicate HTML controls.
const legacyCaption=document.getElementById('windowControls');
legacyCaption.setAttribute('aria-hidden','true');
legacyCaption.querySelectorAll('button').forEach(b=>{b.disabled=true;b.tabIndex=-1;});
const home=document.createElement('section');
home.id='cefPreviewHome';
home.style.cssText='display:none;min-height:65vh;align-items:center;justify-content:center;flex-direction:column;gap:18px;padding:24px;text-align:center';
const heading=document.createElement('h1');heading.textContent='Hwigoat Rust';heading.style.cssText='font-size:34px;margin:0;letter-spacing:-1px';
const note=document.createElement('p');note.textContent='새 탭 · 1.3.0';
const search=document.createElement('form');search.style.cssText='width:min(520px,90%);display:flex;gap:8px';
const input=document.createElement('input');input.placeholder='Google 검색 또는 URL 입력';input.setAttribute('aria-label','새 탭 검색');input.className='field';input.style.flex='1';
const go=document.createElement('button');go.textContent='검색';go.type='submit';
search.append(input,go);search.onsubmit=e=>{e.preventDefault();send('navigate',input.value);};
home.append(heading,note,search);document.body.append(home);
let chromeSnapshot=null;
window.applyChromeStatePatch=function(patch){
  if(chromeSnapshot===null){send('ready');return;}
  window.renderState({...chromeSnapshot,...patch});
};
window.renderState=function(s){
  chromeSnapshot=s;
  originalRender(s);
  for(const r of s.downloads||[]){
    const n=downloadNodes.get(String(r.id));
    if(n&&r.resume_note&&r.status==='interrupted'&&!r.can_resume){
      n.status.textContent+=' · '+r.resume_note;
    }
  }
  const version=document.getElementById('upgradeVersion');
  if(version){
    const up=s.upgrade||{};
    version.textContent='현재 버전 1.3.0'+(s.auto_update!==false&&up.version?' · 새 버전 '+up.version:'');
  }
  let recovery=document.getElementById('cefWorkRecovery');
  if(!recovery){
    recovery=document.createElement('div');recovery.id='cefWorkRecovery';
    recovery.style.cssText='position:fixed;right:12px;bottom:12px;max-width:420px;max-height:50vh;overflow:auto;background:var(--panel);color:var(--text);border:1px solid var(--line);padding:8px;z-index:1000';
    document.body.append(recovery);
  }
  recovery.hidden=!!s.fullscreen||!!s.private_active||!s.panel;
  const key=JSON.stringify([s.work_status,s.work_names]);
  if(recovery.dataset.key!==key){
    recovery.dataset.key=key;recovery.replaceChildren();
    const status=document.createElement('p');status.setAttribute('role','status');status.textContent=s.work_status||'';recovery.append(status);
    for(const name of s.work_names||[]){
      const button=document.createElement('button');button.textContent='작업본 다시 열기: '+name;
      button.style.cssText='display:block;padding:6px;white-space:normal';button.onclick=()=>send('open_work',name);recovery.append(button);
    }
  }
  home.style.display=s.blank&&!s.panel&&!s.fullscreen&&!s.download_preview?'flex':'none';
  previewDisable();
  const phase=document.getElementById('upgradePhase');if(phase)phase.textContent='1.3.0 · 자동 업데이트 비활성화';
  document.body.classList.toggle('cef-fullscreen',!!s.fullscreen);
  if(window.__hwigoatReadyAck!==true)send('ui_rendered');
};
previewDisable();
const pipButton=document.getElementById('videoEngineButton');
if(pipButton){pipButton.title='동영상 PiP (현재 CEF 탭)';pipButton.setAttribute('aria-label','동영상 PiP');}
