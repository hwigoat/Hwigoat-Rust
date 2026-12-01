// Trusted chrome only. No network suggestion API and no external HTML.
let suggestSeq=0,suggestRows=[],suggestIndex=-1,suggestTyped='',suggestInline=false,suggestCompose=false,suggestRequest=null,suggestHeight=0;
const suggestionBox=$('suggestions');
function reportSuggestHeight(){
    const height=suggestionBox.hidden?0:Math.ceil(suggestionBox.getBoundingClientRect().height);
    if(height!==suggestHeight){suggestHeight=height;send('suggest_height',String(height),state.active||0);}
}
function clearSuggestions(restore=false){
    if(restore&&suggestInline)addressInput.value=suggestTyped;
    suggestSeq++;suggestRequest=null;suggestRows=[];suggestIndex=-1;suggestInline=false;
    suggestionBox.hidden=true;suggestionBox.replaceChildren();
    addressInput.setAttribute('aria-expanded','false');addressInput.removeAttribute('aria-activedescendant');
    reportSuggestHeight();
}
window.clearAddressSuggestions=()=>clearSuggestions(false);
function chooseSuggestion(url){
    clearSuggestions(false);send('navigate',url);addressInput.blur();
}
function drawSuggestions(){
    suggestionBox.replaceChildren();
    const f=document.createDocumentFragment();
    for(const [i,row] of suggestRows.entries()){
        const b=button('',()=>chooseSuggestion(row.url));b.id='suggestion-'+i;b.className='suggestion';b.setAttribute('role','option');
        b.setAttribute('aria-selected',String(i===suggestIndex));b.title=row.url;
        const label=document.createElement('span');label.className='suggestion-label';
        const title=document.createElement('strong');title.textContent=row.title||row.url;
        const url=document.createElement('small');url.textContent=row.url;
        label.append(title,url);b.append(icon('globe'),label);
        b.addEventListener('mousedown',e=>e.preventDefault());f.append(b);
    }
    suggestionBox.append(f);suggestionBox.hidden=!suggestRows.length;
    addressInput.setAttribute('aria-expanded',String(!!suggestRows.length));
    if(suggestIndex>=0)addressInput.setAttribute('aria-activedescendant','suggestion-'+suggestIndex);
    else addressInput.removeAttribute('aria-activedescendant');
    reportSuggestHeight();
}
function requestSuggestions(allowInline){
    clearSuggestions(false);
    const query=addressInput.value;
    if(suggestCompose||state.panel||state.private_active||state.fullscreen||!state.active||!query.trim()||query.length>256||document.activeElement!==addressInput)return;
    suggestTyped=query;
    suggestRequest={seq:suggestSeq,tab:state.active,query,inline:allowInline&&addressInput.selectionStart===query.length&&addressInput.selectionEnd===query.length};
    send('suggest_query',JSON.stringify({seq:suggestSeq,query}),state.active);
}
window.renderSuggestions=(seq,tab,query,rows)=>{
    const r=suggestRequest;
    if(!r||r.seq!==seq||r.tab!==tab||r.query!==query||state.active!==tab||state.private_active||state.panel||state.fullscreen||suggestCompose||document.activeElement!==addressInput||addressInput.value!==query)return;
    suggestRows=Array.isArray(rows)?rows.slice(0,6):[];
    suggestIndex=-1;
    const completion=suggestRows[0]?.completion||'';
    if(r.inline&&completion.length>query.length&&completion.toLowerCase().startsWith(query.toLowerCase())){
        addressInput.value=query+completion.slice(query.length);
        addressInput.setSelectionRange(query.length,addressInput.value.length);
        suggestInline=true;suggestIndex=0;
    }
    drawSuggestions();
};
addressInput.setAttribute('role','combobox');addressInput.setAttribute('aria-autocomplete','both');
addressInput.setAttribute('aria-controls','suggestions');addressInput.setAttribute('aria-expanded','false');
addressInput.addEventListener('input',e=>{if(!e.isComposing&&!suggestCompose)requestSuggestions(!String(e.inputType||'').startsWith('delete'));});
addressInput.addEventListener('compositionstart',()=>{suggestCompose=true;clearSuggestions(false);});
addressInput.addEventListener('compositionend',()=>{suggestCompose=false;requestSuggestions(false);});
addressInput.addEventListener('blur',()=>clearSuggestions(true));
window.addEventListener('blur',()=>clearSuggestions(true));
addressInput.addEventListener('keydown',e=>{
    if(e.isComposing||suggestCompose||e.keyCode===229)return;
    if(e.key==='Escape'&&(!suggestionBox.hidden||suggestRequest)){
        e.preventDefault();e.stopPropagation();clearSuggestions(true);return;
    }
    if(!suggestRows.length)return;
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
        e.preventDefault();e.stopPropagation();
        if(suggestInline){addressInput.value=suggestTyped;suggestInline=false;}
        const n=suggestRows.length;
        suggestIndex=e.key==='ArrowDown'?(suggestIndex+1+n)%n:suggestIndex<0?n-1:(suggestIndex+n-1)%n;
        drawSuggestions();
    }else if(e.key==='ArrowRight'&&suggestInline){
        suggestInline=false;suggestTyped=addressInput.value;suggestIndex=-1;drawSuggestions();
    }
});
$('nav').onsubmit=e=>{
    e.preventDefault();
    if(suggestCompose)return;
    const row=suggestRows[suggestIndex];
    if(row){chooseSuggestion(row.url);return;}
    const query=addressInput.value;clearSuggestions(false);send('navigate',query);addressInput.blur();
};
const downloadNodes=new Map();
function formatBytes(n){
    if(!Number.isFinite(n)||n<0)return '크기 미확인';
    if(n<1024)return n+' B';
    let v=n;let i=0;const units=['B','KB','MB','GB','TB'];
    while(v>=1024&&i<4){v/=1024;i++;}
    return v.toFixed(v<10?1:0)+' '+units[i];
}
function renderDownloads(s){
    const count=Number(s.download_count)||0;
    const badge=$('downloadBadge');badge.hidden=!count;badge.textContent=count>99?'99+':String(count);
    $('downloadButton').title=count?'다운로드 진행 중 '+count+'개 (Ctrl+J)':'다운로드 (Ctrl+J)';
    if(!s.panel)return;
    const rows=Array.isArray(s.downloads)?s.downloads:[];
    const box=$('downloadList');const ids=new Set(rows.map(r=>String(r.id)));
    for(const [id,node] of downloadNodes){if(!ids.has(id)){node.root.remove();downloadNodes.delete(id);}}
    $('downloadEmpty').hidden=rows.length!==0;
    for(const r of rows){
        const id=String(r.id);let n=downloadNodes.get(id);
        if(!n){
            const root=document.createElement('div');root.className='download-row';
            const head=document.createElement('div');head.className='download-head';
            const title=document.createElement('strong');const status=document.createElement('small');head.append(title,status);
            const progress=document.createElement('progress');progress.max=100;progress.setAttribute('aria-label','다운로드 진행률');
            const actions=document.createElement('div');actions.className='download-actions';
            const controls={};
            for(const [a,label] of [['pause','일시정지'],['resume','재개'],['cancel','취소'],['reveal','폴더에서 보기']]){
                const b=button(label,()=>send('download_'+a,'',Number(id)));controls[a]=b;actions.append(b);
            }
            root.append(head,progress,actions);n={root,title,status,progress,controls};downloadNodes.set(id,n);box.append(root);
        }
        n.title.textContent=r.name||'Download';n.title.title=n.title.textContent;
        const known=r.total>0;const pc=known?Math.max(0,Math.min(100,r.received/r.total*100)):0;
        const status={downloading:'다운로드 중',paused:'일시정지',interrupted:'중단됨',complete:'완료',cancelled:'취소됨'}[r.status]||'확인 중';
        n.status.textContent=status+' · '+formatBytes(r.received)+(known?' / '+formatBytes(r.total)+' · '+Math.floor(pc)+'%':'');
        n.progress.hidden=r.status!=='downloading'&&r.status!=='paused'&&r.status!=='complete';
        if(r.status==='complete')n.progress.value=100;
        else if(known)n.progress.value=pc;
        else n.progress.removeAttribute('value');
        n.controls.pause.hidden=r.status!=='downloading';
        n.controls.resume.hidden=!r.can_resume;
        n.controls.cancel.hidden=!(r.status==='downloading'||r.status==='paused'||r.can_resume);
        n.controls.reveal.hidden=r.status!=='complete';
    }
}
