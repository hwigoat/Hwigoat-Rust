// A one-shot decision. Never bind this to Saved.auto_update or local storage.
let betaTab=null;
function clearChoice(){
  betaTab=null;
  $('betaChoose').setAttribute('aria-pressed','false');
  $('betaConfirm').hidden=true;
}
function renderChoice(s){
  const invite=$('nextInvite');
  invite.hidden=!(s.next_invite && s.active && !s.private_active && !s.panel && !s.fullscreen && !s.download_preview);
  if(!invite.hidden)invite.style.top=(Number(s.download_preview_top)+8)+'px';
  const show=s.panel && s.panel_page==='about' && !s.private_active && !!s.active;
  if(!show || betaTab!==s.active) clearChoice();
  $('betaGroup').hidden=!show;
}
$('betaChoose').onclick=e=>{
  if(!e.isTrusted || $('betaGroup').hidden || !state.panel || state.private_active)return;
  if(betaTab!==null){clearChoice();return;}
  openChoice();
};
function openChoice(){
  if(!state.panel || state.panel_page!=='about' || state.private_active || $('betaGroup').hidden || !state.active)return;
  betaTab=state.active;
  $('betaChoose').setAttribute('aria-pressed','true');
  $('betaConfirm').hidden=false;
  $('betaCancel').focus();
  $('betaConfirm').scrollIntoView({block:'nearest'});
}
function respondInvite(e,tryBeta){
  if(!e.isTrusted || !state.next_invite || $('nextInvite').hidden || state.private_active || state.panel)return;
  $('nextInvite').hidden=true;
  send(tryBeta?'invite_try':'invite_later','',state.active);
}
$('inviteTry').onclick=e=>respondInvite(e,true);
$('inviteLater').onclick=$('inviteClose').onclick=e=>respondInvite(e,false);
document.addEventListener('keydown',e=>{
  if(e.key==='Escape' && !$('nextInvite').hidden && !e.isComposing)respondInvite(e,false);
},true);
$('betaCancel').onclick=()=>{clearChoice();$('betaChoose').focus()};
$('betaApply').onclick=e=>{
  if(!e.isTrusted || betaTab===null || betaTab!==state.active || !state.panel ||
     state.panel_page!=='about' || state.private_active || $('betaConfirm').hidden)return;
  clearChoice();
  send('next_confirm','',state.active);
};
