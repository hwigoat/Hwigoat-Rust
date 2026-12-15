const stages = ['accepted', 'downloading', 'verifying', 'restarting', 'complete'];
const labels = {
  offer: '허용하기 전에는 아무것도 설치하지 않아요.',
  accepted: '업데이트를 준비하는 중…',
  downloading: '다운로드 중…',
  verifying: '파일 서명을 확인하는 중…',
  restarting: '브라우저를 다시 여는 중…',
  complete: '업데이트가 완료됐어요.',
  failed: '업데이트를 완료하지 못했어요. 기존 버전에서 다시 시도할 수 있어요.',
  unavailable: '업데이트 상태를 확인할 수 없어요. 이 창은 닫을 수 있지만, 중복 설치를 막기 위해 재시도는 잠겨 있어요.',
};
export function interpretStatus(value, previous) {
  const phase = value?.phase;
  if (phase !== 'failed' && !stages.includes(phase)) return null;
  if (['complete','failed'].includes(previous?.phase)) return null;
  if (phase !== 'failed' && stages.includes(previous?.phase) &&
      stages.indexOf(phase) < stages.indexOf(previous.phase)) return null;
  let percent = null;
  if (phase === 'downloading' && Number.isFinite(value.received) &&
      Number.isFinite(value.total) && value.total > 0 && value.received >= 0 && value.received <= value.total) {
    percent = Math.floor(100 * value.received / value.total);
    if (previous?.phase === phase && Number.isFinite(previous.percent) && percent < previous.percent) return null;
  }
  return { phase, percent };
}

// Only call from trusted app chrome; begin must independently verify the sender,
// current user gesture/nonce, signed manifest, and compare-and-swap install state.
export function mountUpdateWindow(dialog, {begin, defer, prepareTimeoutMs = 15000}) {
  const get = id => dialog.querySelector('#' + id);
  const allow = get('updateAllow'), later = get('updateLater'), close = get('updateClose');
  const live = get('updateStatus'), progress = get('updateProgress');
  let state = {phase:'offer', percent:null};
  let cycle = 0;
  let prepareTimer;
  function clearPrepareTimer() { clearTimeout(prepareTimer); }
  function unavailable(token) {
    if (token !== cycle || !stages.includes(state.phase) || state.phase === 'complete') return;
    clearPrepareTimer();
    state = {phase:'unavailable',percent:null};
    render();
  }
  function render() {
    const phase = state.phase;
    const busy = stages.includes(phase) && phase !== 'complete';
    allow.disabled = busy || phase === 'complete' || phase === 'unavailable';
    close.disabled = later.disabled = busy;
    allow.textContent = phase === 'failed' ? '다시 시도' : '베타 허용하고 업데이트';
    live.textContent = labels[phase] + (state.percent === null ? '' : ' ' + state.percent + '%');
    progress.hidden = phase !== 'downloading';
    if (state.percent === null) progress.removeAttribute('value'); else progress.value = state.percent;
  }
  function dismiss(event) {
    if (!event.isTrusted) return;
    if (event.type === 'cancel') event.preventDefault();
    if (later.disabled) return;
    if (state.phase !== 'unavailable') { cycle++; clearPrepareTimer(); }
    dialog.close();
    if (state.phase === 'offer') defer?.();
  }
  close.addEventListener('click', dismiss);
  later.addEventListener('click', dismiss);
  dialog.addEventListener('cancel', dismiss);
  allow.addEventListener('click', async (event) => {
    if (!event.isTrusted || !dialog.open || !['offer','failed'].includes(state.phase)) return;
    const token = ++cycle;
    state = {phase:'accepted',percent:null};
    render();
    prepareTimer = setTimeout(() => unavailable(token), prepareTimeoutMs);
    const report = raw => {
      if (token !== cycle || (state.phase === 'unavailable' && raw?.phase === 'accepted')) return;
      const update = interpretStatus(raw,state);
      if (update) {
        if (update.phase !== 'accepted') clearPrepareTimer();
        state = update;
        render();
      }
    };
    try { await begin(report, () => unavailable(token)); }
    catch { unavailable(token); }
  });
  render();
  return {show(){if (dialog.open) return;render();dialog.showModal();}};
}
