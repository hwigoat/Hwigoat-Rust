// Read-only UI observations in a disposable CI profile. Pointer input and
// the folder picker are driven through Windows, never by this observer.
(() => {
  const seen = new Map();
  let testedPrivate=false, testingImage=false, previous='';
  function note(key, element){
    const rect = element?.getBoundingClientRect();
    if (element && (!rect.width || !rect.height)) return;
    const x=rect?Math.round(rect.left+rect.width/2):0;
    const y=rect?Math.round(rect.top+rect.height/2):0;
    if(element && !element.contains(document.elementFromPoint(x,y)))return;
    const point=x+','+y;
    if(seen.get(key)===point)return;
    seen.set(key,point);
    send('pb_observe',key+':'+point);
  }
  setInterval(()=>{
    const q=s=>document.querySelector(s);
    if(!state?.active)return;
    const view=[state.active,state.panel,state.private_active,state.future_glass,state.files_token].join('|');
    if(previous!==view){seen.clear();previous=view;}
    if(state.private_active){
      if(!q('#fgFiles')&&!window.hwGlass?.files&&(!q('#fgHome')||q('#fgHome').hidden)){
        note('private');
        if(!testedPrivate){testedPrivate=true;send('files_open','',state.active);}
      }else note('failed');
      return;
    }

    const pip=q("#videoEngineButton");if(pip)note("pip",pip);
    const settings=q('.toolbar [data-a=panel]');
    if(settings)note('settings',settings);
    if(state.panel){
      const media=q("#compatMedia");if(media)note("media",media);
      const check=q("#checkBeta");if(check)note("check",check);
      const back=q('#stableReturn');if(back)note('restore',back);
      const b=q('#glassToggle');
      if(b)note(state.future_glass?'off':'on',b);
      const close=q('[data-a=panel_close]');
      if(close)note('closed',close);
      return;
    }
    if(!state.blank)return;
    if(!state.future_glass){
      if(!window.hwGlass&&!q('#fgHome,#glassStyle,#fgFiles')&&q('#cefPreviewHome:not([hidden]) h1')?.textContent==='Hwigoat The Next')note('plain');
      return;
    }
    const button=q('[data-fg=folder]');
    if(button && q('.fg-center h1')?.textContent==='Hwigoat The Next')note('glass',button);
    if(!testingImage && q('.fg-scene') && getComputedStyle(q('.fg-scene')).backgroundImage.includes('fjord.webp')){
      testingImage=true;
      const img=new Image();
      img.onload=()=>note(img.naturalWidth>=1200?'image':'failed');
      img.onerror=()=>note('failed');
      img.src='/fjord.webp';
    }
    const pick=q('#filesPick');
    if(pick)note('picker',pick);
    const names=[...document.querySelectorAll('#filesList bdi')];
    if(names.some(e=>e.textContent==='OutsideLink'||e.textContent==='outside-secret.txt'))note('failed');
    if(q('#filesLabel')?.textContent==='Chosen' && q('#filesUp')?.disabled){
      const dir=names.find(e=>e.textContent==='SelectedChild');
      if(dir && names.some(e=>e.textContent==='sample.txt') && q('.fl-foot span')?.textContent.includes('제외'))note('folder',dir);
    }
    if(q('#filesLabel')?.textContent==='SelectedChild' && !q('#filesUp')?.disabled &&
       names.some(e=>e.textContent==='visible.txt'))note('child');
  },180);
})();
