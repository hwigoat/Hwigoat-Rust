// A one-shot decision. Never bind this to Saved.auto_update or local storage.
let betaTab=null;
function clearChoice(){
  betaTab=null;
  $('betaChoose').setAttribute('aria-pressed','false');
  $('betaConfirm').hidden=true;
}
function renderChoice(s){
  const show=s.panel && s.panel_page==='about' && !s.private_active && !!s.active;
  if(!show || betaTab!==s.active) clearChoice();
  $('betaGroup').hidden=!show;
}
$('betaChoose').onclick=e=>{
  if(!e.isTrusted || $('betaGroup').hidden || !state.panel || state.private_active)return;
  if(betaTab!==null){clearChoice();return;}
  betaTab=state.active;
  $('betaChoose').setAttribute('aria-pressed','true');
  $('betaConfirm').hidden=false;
  $('betaCancel').focus();
  $('betaConfirm').scrollIntoView({block:'nearest'});
};
$('betaCancel').onclick=()=>{clearChoice();$('betaChoose').focus()};
$('betaApply').onclick=e=>{
  if(!e.isTrusted || betaTab===null || betaTab!==state.active || !state.panel ||
     state.panel_page!=='about' || state.private_active || $('betaConfirm').hidden)return;
  clearChoice();
  send('next_confirm','',state.active);
};
