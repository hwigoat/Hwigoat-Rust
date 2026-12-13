// Offline UI fixture only. No real files, persistence, host commands or network.
(() => {
  const demo = location.protocol === 'file:';
  const s = {
    future_glass: location.hash !== '#default',
    blank: true,
    tabs: [{ id: 1, title: '새 탭', url: 'about:blank', private: false }],
    active: 1,
    url: '',
    private_active: false,
    light: false,
    shortcuts: [],
    bookmarks: [],
    history: [],
    downloads: [],
    loaded: 0,
    panel: false,
    panel_page: 'appearance',
    engine_groups: 1,
    upgrade: { phase: 'disabled' },
    auto_update: false,
  };
  let token = 0,
    rev = 0,
    index = 0,
    folder = 0,
    rows = [];
  const names = [
    '기획 문서',
    '디자인 자료',
    '보관함 50,000',
    '여행 사진',
    '프로젝트',
    '공간 설계도.pdf',
    '데스크톱 시안.png',
    '바다의 노래.flac',
    '배경 이미지.webp',
    '새 탭 디자인.fig',
    '일정표.xlsx',
    '자료 목록.txt',
    '풍경 영상.mp4',
  ];
  const label = () => (folder ? names[folder - 1] : '샘플 폴더');
  function start() {
    rev++;
    index = 0;
    rows =
      folder === 3
        ? null
        : (folder ? ['한글 메모.txt', '해질녘.jpg', '정리 자료.pdf'] : names).map((name, i) => [
            i + 1,
            name,
            !folder && i < 5,
            (i + 5) * 425612,
            1796908800 - i * 91943,
          ]);
    reply({ type: 'begin', up: !!folder, label: label() });
  }
  function reply(data) {
    window.hwGlass?.files?.receive(token, rev, data);
  }
  function render() {
    if (s.panel || s.private_active || !s.blank) s.files_token = 0;
    if (s.future_glass && !window.hwGlass) window.hwGlass = makeTheme();
    window.renderState({ ...s });
  }
  function mock({ action, value, id }) {
    if (action === 'ui_rendered') {
      window.__hwigoatReadyAck = true;
      return;
    }
    if (action === 'ready') {
      render();
      return;
    }
    if (action === 'future_glass') {
      s.future_glass = !s.future_glass;
    } else if (action === 'theme') {
      if (s.future_glass) s.future_glass = false;
      else s.light = !s.light;
    } else if (action === 'panel_close') {
      s.panel = false;
    } else if (
      action === 'panel' ||
      ['open_tabs', 'open_downloads', 'open_history', 'open_bookmarks'].includes(action)
    ) {
      s.panel = true;
      s.panel_page =
        {
          open_tabs: 'tabs',
          open_downloads: 'downloads',
          open_history: 'library',
          open_bookmarks: 'library',
        }[action] || 'appearance';
    } else if (action === 'private' || action === 'new') {
      s.active = s.tabs.length + 1;
      s.private_active = action === 'private';
      s.panel = false;
      s.files_token = 0;
      s.tabs = [
        ...s.tabs,
        {
          id: s.active,
          title: s.private_active ? '시크릿 탭' : '새 탭',
          private: s.private_active,
          url: 'about:blank',
        },
      ];
    } else if (action === 'select') {
      s.files_token = 0;
      s.active = id;
      s.private_active = s.tabs.find((t) => t.id === id).private;
      s.panel = false;
    } else if (
      action === 'files_open' &&
      id === s.active &&
      s.future_glass &&
      !s.private_active &&
      !s.panel &&
      !s.files_token
    ) {
      rev = 0;
      s.files_token = ++token;
      window.hwGlass.files = makePanel(token);
    } else if (
      action.startsWith('files_') &&
      s.files_token &&
      (value === token + ':' + rev || (action === 'files_close' && value.startsWith(token + ':')))
    ) {
      if (action === 'files_close') {
        s.files_token = 0;
        rows = [];
      } else if (action === 'files_pick' || action === 'files_up') {
        folder = 0;
        start();
        return;
      } else if (action === 'files_enter' && !folder && id >= 1 && id <= 5) {
        folder = id;
        start();
        return;
      } else if (action === 'files_reload') {
        start();
        return;
      } else if (action === 'files_stop') {
        rev++;
        reply({ type: 'stopped' });
        return;
      } else if (action === 'files_next') {
        const length = rows ? rows.length : 50000;
        const end = Math.min(length, index + (index === 0 ? 64 : 512)),
          batch = [];
        for (; index < end; index++) {
          batch.push(
            rows
              ? rows[index]
              : [
                  index + 1,
                  '여행 기록 ' + String(index + 1).padStart(5, '0') + '.jpg',
                  false,
                  5000 + index,
                  1751640000 + index,
                ],
          );
        }
        reply({ type: 'rows', rows: batch, done: index === length, skipped: 0 });
        return;
      }
    } else if (action === 'navigate') {
      s.notice = '미리보기에서는 웹 주소를 열지 않습니다.';
    } else return;
    render();
  }
  if (demo)
    window.ipc = Object.freeze({
      postMessage(raw) {
        queueMicrotask(() => mock(JSON.parse(raw)));
      },
    });
  else window.demoCommand = mock;
})();
