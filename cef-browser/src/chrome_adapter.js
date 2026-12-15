// The original UI remains the source of truth. Disable unported controls.
const unsupported = new Set(['new_window','window_drag','detach_tab','native_frame','memory_saver','auto_release','memory_mode','release_minutes','sleep','auto_update','upgrade_now','upgrade_later','check_update','open_update_center','open_claude','engine_tasks','diagnostics','copy_diagnostics','feedback','update_status']);
function previewDisable(){
  document.querySelectorAll('[data-a]').forEach(b=>{if(unsupported.has(b.dataset.a)){b.disabled=true;b.title='1.3.1 공개 베타: 아직 검증되지 않은 기능';}});
  document.querySelectorAll('[data-mode],#sleep,#memoryToggle,#autoRelease,#releaseMinutes,#updateToggle').forEach(b=>{b.disabled=true;b.title='1.3.1 공개 베타: 현재 사용할 수 없는 기능';});
}
const originalRender=window.renderState;
document.body.classList.add('cef-integrated');
// The native overlay owns these actions; never leave duplicate HTML controls.
const legacyCaption=document.getElementById('windowControls');
legacyCaption.setAttribute('aria-hidden','true');
legacyCaption.querySelectorAll('button').forEach(b=>{b.disabled=true;b.tabIndex=-1;});
// Render the new tab inside the already-isolated chrome view. No new
// BrowserView, external font, image, script, network request or animation.
let homePage=null;
function buildHome(){
  const home=document.createElement('section');
  home.id='cefPreviewHome';
  home.hidden=true;
  home.setAttribute('aria-label','새 탭');
  const card=document.createElement('div');
  card.className='cef-home-card';
  const brand=document.createElement('div');
  brand.className='cef-home-brand';
  const mark=document.createElement('div');
  mark.className='cef-home-mark';
  mark.setAttribute('aria-hidden','true');
  mark.textContent='H';
  const channel=document.createElement('span');
  channel.className='cef-home-channel';
  channel.textContent='1.3.1 · Public Beta';
  brand.append(mark,channel);
  const heading=document.createElement('h1');
  heading.textContent='Hwigoat The Next';
  const note=document.createElement('p');
  note.className='cef-home-note';
  note.textContent='검색하거나 웹 주소를 입력하세요.';
  const search=document.createElement('form');
  search.className='cef-home-search';
  const input=document.createElement('input');
  input.placeholder='Google 검색 또는 URL 입력';
  input.setAttribute('aria-label','새 탭 검색');
  input.autocomplete='off';
  input.spellcheck=false;
  input.className='field';
  const go=document.createElement('button');
  go.textContent='검색';
  go.type='submit';
  search.append(input,go);
  search.onsubmit=e=>{
    e.preventDefault();
    const value=input.value.trim();
    if(!value)return;
    input.value='';
    send('navigate',value);
  };
  const actions=document.createElement('nav');
  actions.className='cef-home-actions';
  actions.setAttribute('aria-label','브라우저 바로가기');
  for(const [label,action] of [
    ['탭 검색','open_tabs'],
    ['북마크','open_bookmarks'],
    ['방문 기록','open_history'],
    ['다운로드','open_downloads'],
    ['설정','panel']
  ]){
    const button=document.createElement('button');
    button.type='button';
    button.textContent=label;
    button.onclick=()=>send(action);
    actions.append(button);
  }
  const privacy=document.createElement('p');
  privacy.className='cef-home-privacy';
  privacy.textContent='시크릿 탭은 일반 탭과 분리됩니다. 사이트와 네트워크 관리자는 활동을 볼 수 있으며, 이 후보판에서는 시크릿 다운로드를 지원하지 않습니다.';
  privacy.hidden=true;
  card.append(brand,heading,note,search,actions,privacy);
  home.append(card);
  document.body.append(home);
  return {home,input,heading,note,actions,privacy,owner:null,isPrivate:null};
}
function renderHome(s){
  const visible=s.blank&&!s.panel&&!s.fullscreen&&!s.download_preview&&(!s.future_glass||s.private_active);
  if(!homePage){
    if(!visible)return;
    homePage=buildHome();
  }
  const {home,input,heading,note,actions,privacy}=homePage;
  const isPrivate=!!s.private_active;
  if(homePage.owner!==s.active||homePage.isPrivate!==isPrivate){
    input.value='';
    homePage.owner=s.active;
  }
  home.hidden=!visible;
  if(homePage.isPrivate===isPrivate)return;
  homePage.isPrivate=isPrivate;
  home.classList.toggle('cef-home-private',isPrivate);
  heading.textContent=isPrivate?'시크릿 탭':'Hwigoat The Next';
  note.textContent=isPrivate?'일반 탭과 분리된 검색 및 탐색':'검색하거나 웹 주소를 입력하세요.';
  actions.hidden=isPrivate;
  privacy.hidden=!isPrivate;
}
function renderRecovery(s){
  let recovery=document.getElementById('cefWorkRecovery');
  if(s.fullscreen||s.private_active||!s.panel){
    // Do not retain checkpoint labels or their click closures when hidden.
    if(recovery)recovery.remove();
    return;
  }
  if(!recovery){
    recovery=document.createElement('div');recovery.id='cefWorkRecovery';
    recovery.style.cssText='position:fixed;right:12px;bottom:12px;max-width:420px;max-height:50vh;overflow:auto;background:var(--panel);color:var(--text);border:1px solid var(--line);padding:8px;z-index:1000';
    document.body.append(recovery);
  }
  const key=JSON.stringify([s.work_status,s.work_names]);
  if(recovery.dataset.key!==key){
    recovery.dataset.key=key;recovery.replaceChildren();
    const status=document.createElement('p');status.setAttribute('role','status');status.textContent=s.work_status||'';recovery.append(status);
    for(const name of s.work_names||[]){
      const button=document.createElement('button');button.textContent='작업본 다시 열기: '+name;
      button.style.cssText='display:block;padding:6px;white-space:normal';button.onclick=()=>send('open_work',name);recovery.append(button);
    }
  }
}
window.renderState=function(s){
  originalRender(s);
  // The shared settings renderer retains its entire list and one closure per
  // entry after closing. Rust is the source of truth on the next panel open.
  if(listKey && (!s.panel || s.private_active || settingsPage!=='library')){
    $('bookmarks').replaceChildren();
    $('history').replaceChildren();
    listKey='';
  }
  if(s.panel){
    const toggle=document.getElementById('glassToggle');
    if(toggle){
      toggle.disabled=!!s.private_active;
      toggle.setAttribute('aria-pressed',String(!!s.future_glass));
      toggle.textContent='휘고트 더 퓨처글래스'+(s.future_glass?' · 켜짐':'');
    }
  }
  // Optional code, style and image never enter an unselected renderer.
  if(window.hwGlass){
    if(s.future_glass)window.hwGlass.sync(s);
    else {window.hwGlass.dispose();delete window.hwGlass;}
  }
  renderHome(s);
  renderRecovery(s);
  let media=document.getElementById('compatMedia');
  if(s.panel && !s.private_active && s.media_available){
    if(!media){
      media=document.createElement('button');
      media.type='button';media.id='compatMedia';
      media.textContent='호환 재생 (H.264)';
      media.title='현재 페이지를 별도 WebView2 프로필에서 다시 엽니다. 로그인은 공유되지 않습니다.';
      media.onclick=e=>{if(e.isTrusted && state.panel && state.media_available && !state.private_active)
          send('compat_media','',state.active);};
      document.getElementById('glassToggle').after(media);
    }
  }else media?.remove();
  let check=document.getElementById('checkBeta');
  if(s.panel && !s.private_active && s.beta_updates){
    if(!check){
      check=document.createElement('button');check.type='button';check.id='checkBeta';
      check.textContent='베타 업데이트 확인';
      check.onclick=e=>{
        if(e.isTrusted && state.panel && state.beta_updates && !state.private_active)
          send('check_beta','',state.active);
      };
      document.getElementById('glassToggle').after(check);
    }
  }else check?.remove();
  let back=document.getElementById('stableReturn');
  if(s.panel && !s.private_active && s.return_available){
    if(!back){
      back=document.createElement('button');
      back.id='stableReturn';
      back.type='button';
      back.textContent='1.2.6으로 돌아가기';
      back.title='베타 프로필은 별도로 보존하며 변경 사항은 정식판에 합쳐지지 않습니다.';
      back.onclick=e=>{
        if(e.isTrusted && state.panel && state.return_available && !state.private_active)
          send('return_stable','',state.active);
      };
      document.getElementById('glassToggle').after(back);
    }
  }else back?.remove();
  // The shared settings renderer can re-enable disabled controls in a panel.
  if(s.panel){
    previewDisable();
    const phase=document.getElementById('upgradePhase');
    if(phase)phase.textContent='1.3.1 Public Beta · 자동 업데이트 비활성화';
  }
  document.body.classList.toggle('cef-fullscreen',!!s.fullscreen);
  if(window.__hwigoatReadyAck!==true)send('ui_rendered');
};
previewDisable();
const pipButton=document.getElementById('videoEngineButton');
if(pipButton){pipButton.title='동영상 PiP (현재 CEF 탭)';pipButton.setAttribute('aria-label','동영상 PiP');}
