// Evaluated only by the trusted CEF frame on opt-in. No page globals or web URLs.
function createGlass(css) {
  'use strict';
  const style = document.createElement('style');
  style.id = 'glassStyle';
  style.textContent = css;
  document.head.append(style);
  document.body.classList.add('future-glass');
  const root = document.createElement('section');
  root.id = 'fgHome';
  root.hidden = true;
  root.setAttribute('aria-label', '휘고트 더 퓨처글래스');
  const glyph = {
    home: 'M3 10.5 12 3l9 7.5V20H15v-6H9v6H3Z',
    folder:
      'M2.5 7V5.5A1.5 1.5 0 0 1 4 4h6l2.5 3H20a1.5 1.5 0 0 1 1.5 1.5v10A1.5 1.5 0 0 1 20 20H4a1.5 1.5 0 0 1-1.5-1.5ZM3 10h18',
    star: 'M12 3l2.85 5.85L21.4 10l-4.7 4.6 1 6.5-5.7-3.05-5.7 3.05 1-6.5L2.6 10l6.55-1.15Z',
    history: 'M3 5v5h5m-5 0a9 9 0 1 1 1.65 7.25M12 7v5l3.5 2',
    download: 'M12 3v12m-4.5-4.5L12 15l4.5-4.5M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4',
    settings:
      'M4 6h8m4 0h4M4 12h3m4 0h9M4 18h9m4 0h3M12 6a2 2 0 1 0 4 0 2 2 0 0 0-4 0M7 12a2 2 0 1 0 4 0 2 2 0 0 0-4 0m6 6a2 2 0 1 0 4 0 2 2 0 0 0-4 0',
    search: 'M17.5 10.5a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM16 16l5 5',
    arrow: 'M4 12h16m-6-6 6 6-6 6',
    mountain: 'M2 19 10 5l4.5 8L17 9l5 10H2Zm5-9 3 2 2-2',
  };
  // Markup is entirely static. All external strings use textContent.
  const svg = (name) =>
    '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' + glyph[name] + '"/></svg>';
  root.innerHTML = `
    <nav class="fg-rail" aria-label="새 탭 바로가기">
      <svg class="fg-mark" viewBox="0 0 32 32" aria-label="Hwigoat" role="img">
        <path d="M5 6 11 3v12l10-5v6l-10 5v5l-6 3zM21 6l6-3v23l-6 3z"/>
      </svg>
    </nav>
    <div class="fg-scene">
      <div class="fg-center">
        <h1>Hwigoat The Next</h1>
        <form role="search">${svg('search')}
          <input type="text" aria-label="새 탭 검색" placeholder="Google 검색 또는 URL 입력" autocomplete="off" spellcheck="false">
          <button type="submit" aria-label="검색 또는 이동">${svg('arrow')}</button>
        </form>
      </div>
      <footer><span>${svg('mountain')} Blue Hour</span><span>Hwigoat The Future Glass</span></footer>
    </div>`;
  const rail = root.querySelector('nav');
  const input = root.querySelector('input');
  const form = root.querySelector('form');
  let owner = null,
    idle = false;
  const controller = new AbortController();
  const api = {
    sync,
    dispose,
    idle(value) {
      idle = value;
      rest();
    },
    files: null,
  };
  for (const [key, name, action] of [
    ['home', '새 탭', ''],
    ['folder', '탐색기', 'files_open'],
    ['star', '북마크', 'open_bookmarks'],
    ['history', '방문 기록', 'open_history'],
    ['download', '다운로드', 'open_downloads'],
    ['settings', '설정', 'panel'],
  ]) {
    const b = document.createElement('button');
    b.type = 'button';
    b.title = key === 'folder' ? '로컬 파일 탐색기' : name;
    b.dataset.fg = key;
    b.innerHTML = svg(key) + '<span>' + name + '</span>';
    b.onclick = (e) => {
      if (!e.isTrusted) return;
      if (!action) {
        if (api.files) api.files.close();
        else input.focus();
      } else if (action === 'files_open') {
        if (!api.files) send(action, '', owner);
      } else send(action);
    };
    rail.append(b);
  }
  form.onsubmit = (e) => {
    e.preventDefault();
    const value = input.value.trim();
    if (!value) return;
    input.value = '';
    send('navigate', value);
  };
  document.body.append(root);
  function rest() {
    const pause = idle || document.hidden || root.hidden;
    root.classList.toggle('fg-idle', pause);
    api.files?.pause(pause);
  }
  document.addEventListener('visibilitychange', rest, { signal: controller.signal });
  function sync(s) {
    if (owner !== s.active || s.private_active) input.value = '';
    owner = s.active;
    root.hidden = !s.blank || s.private_active || s.fullscreen || s.panel || s.download_preview;
    const files = !!s.files_token && !root.hidden;
    if (!files && api.files) {
      api.files.destroy();
      api.files = null;
      if (!root.hidden) rail.querySelector('[data-fg=folder]').focus({ preventScroll: true });
    }
    root.classList.toggle('fg-browsing', files);
    for (const b of rail.querySelectorAll('[data-fg]')) {
      if (b.dataset.fg === (files ? 'folder' : 'home')) b.setAttribute('aria-current', 'page');
      else b.removeAttribute('aria-current');
    }
    idle = !!s.glass_idle;
    rest();
  }
  function dispose() {
    api.files?.destroy();
    controller.abort();
    root.remove();
    style.remove();
    document.body.classList.remove('future-glass');
  }
  return api;
}
