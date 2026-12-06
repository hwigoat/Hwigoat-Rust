// The original UI remains the source of truth. Disable unported controls.
const unsupported = new Set(['new_window','window_drag','detach_tab','native_frame','memory_saver','auto_release','memory_mode','release_minutes','sleep','auto_update','upgrade_now','upgrade_later','check_update','open_update_center','open_claude','engine_tasks','diagnostics','copy_diagnostics','feedback','update_status']);
function previewDisable(){
  document.querySelectorAll('[data-a]').forEach(b=>{if(unsupported.has(b.dataset.a)){b.disabled=true;b.title='CEF 개발판: 아직 검증되지 않은 기능';}});
  document.querySelectorAll('[data-mode],#sleep,#memoryToggle,#autoRelease,#releaseMinutes,#updateToggle').forEach(b=>{b.disabled=true;b.title='CEF 개발판: 아직 이관하지 않은 기능';});
  document.querySelectorAll('.download-actions button').forEach(b=>{if(b.textContent==='폴더에서 보기'){b.disabled=true;b.title='CEF 개발판: 경로 검증 전';}});
}
const originalRender=window.renderState;
document.body.classList.add('cef-integrated');
const home=document.createElement('section');
home.id='cefPreviewHome';
home.style.cssText='display:none;min-height:65vh;align-items:center;justify-content:center;flex-direction:column;gap:18px;padding:24px;text-align:center';
const heading=document.createElement('h1');heading.textContent='Hwigoat Rust';heading.style.cssText='font-size:34px;margin:0;letter-spacing:-1px';
const note=document.createElement('p');note.textContent='새 탭 · 1.3.0 Public Beta';
const search=document.createElement('form');search.style.cssText='width:min(520px,90%);display:flex;gap:8px';
const input=document.createElement('input');input.placeholder='Google 검색 또는 URL 입력';input.setAttribute('aria-label','새 탭 검색');input.className='field';input.style.flex='1';
const go=document.createElement('button');go.textContent='검색';go.type='submit';
search.append(input,go);search.onsubmit=e=>{e.preventDefault();send('navigate',input.value);};
home.append(heading,note,search);document.body.append(home);
// Diagnostics only: report the actual rendered caption-button center, not a
// guessed offset from the outer HWND. No URLs or profile fields are reported.
let captionProbePending=false;
function scheduleCaptionProbe(){
  if(window.__hwigoatDiagnostics!==true||captionProbePending)return;
  captionProbePending=true;
  requestAnimationFrame(()=>{
    captionProbePending=false;
    const button=document.getElementById('maximize');
    const rect=button.getBoundingClientRect();
    if(!rect.width||!rect.height||!innerWidth||!innerHeight)return;
    const x=Math.round(rect.left+rect.width/2),y=Math.round(rect.top+rect.height/2);
    const hit=document.elementFromPoint(x,y);
    send('caption_geometry',JSON.stringify([button.dataset.mode||'maximize',x,y,innerWidth,innerHeight,hit===button||button.contains(hit)]));
  });
}
window.addEventListener('resize',scheduleCaptionProbe);
window.renderState=function(s){
  originalRender(s);
  home.style.display=s.blank&&!s.panel&&!s.fullscreen&&!s.download_preview?'flex':'none';
  previewDisable();
  const phase=document.getElementById('upgradePhase');if(phase)phase.textContent='Public Beta 검증판 · 자동 업데이트 비활성화';
  document.body.classList.toggle('cef-fullscreen',!!s.fullscreen);
  if(window.__hwigoatReadyAck!==true)send('ui_rendered');
  scheduleCaptionProbe();
};
previewDisable();
const pipButton=document.getElementById('videoEngineButton');
if(pipButton){pipButton.title='동영상 PiP (현재 CEF 탭)';pipButton.setAttribute('aria-label','동영상 PiP');}
