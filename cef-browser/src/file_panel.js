// Mounted and discarded independently of the theme. Only static labels go
// into HTML. Folder IDs are scoped to one picker session and one revision.
function createFilePanel(css, token) {
  'use strict';
  const style = document.createElement('style');
  style.id = 'filesStyle';
  style.textContent = css;
  document.head.append(style);
  const pane = document.createElement('section');
  pane.id = 'fgFiles';
  pane.setAttribute('aria-label', '로컬 파일 탐색기');
  const glyph = {
    up: 'M12 20V4m-7 7 7-7 7 7',
    reload: 'M20 10a8 8 0 1 0-.6 6M20 4v6h-6',
    close: 'm6 6 12 12M6 18 18 6',
    search: 'M17.5 10.5a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM16 16l5 5',
    folder: 'M2 7V5a1 1 0 0 1 1-1h7l3 3h8a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1ZM2 10h20',
    file: 'M6 3h8l5 5v13H6zM14 3v6h5M9 13h7M9 16h5',
  };
  const svg = (k) => '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="' + glyph[k] + '"/></svg>';
  pane.innerHTML = `
    <header><h2>파일 탐색기</h2><span>읽기 전용</span>
      <button type="button" id="filesPick">${svg('folder')}폴더 선택</button>
      <button type="button" id="filesClose" aria-label="탐색기 닫기" title="닫기 (Esc)">${svg('close')}</button>
    </header>
    <div class="fl-tools">
      <button id="filesUp" aria-label="상위 폴더" title="상위 폴더 (Alt + ←)" disabled>${svg('up')}</button>
      <button id="filesReload" aria-label="새로고침" title="새로고침 (F5)" disabled>${svg('reload')}</button>
      <strong id="filesLabel" dir="auto">로컬 폴더</strong>
      <label>${svg('search')}<input type="search" id="filesQuery" placeholder="이 폴더에서 검색" aria-label="이 폴더에서 검색" spellcheck="false" autocomplete="off" disabled></label>
    </div>
    <div class="fl-cols"><button data-by="1">이름</button><button data-by="2">종류</button><button data-by="4">수정일</button><button data-by="3">크기</button></div>
    <div class="fl-middle">
      <div id="filesList" role="listbox" aria-label="현재 폴더" tabindex="0"><div role="presentation"></div></div>
      <div id="filesEmpty">${svg('folder')}<strong>탐색할 폴더를 선택하세요</strong><span>선택한 폴더 안에서만 이름을 검색하고 하위 폴더로 이동합니다.</span></div>
    </div>
    <div class="fl-foot"><span role="status" aria-live="polite"></span><span>↑ ↓ 선택　 Enter 폴더 열기　 Ctrl + F 검색</span><button id="filesStop" hidden>읽기 중지</button></div>`;
  document.querySelector('#fgHome .fg-scene').append(pane);
  const el = (id) => pane.querySelector('#files' + id);
  const list = el('List'),
    spacer = list.firstElementChild,
    query = el('Query'),
    empty = el('Empty');
  const pick = el('Pick'),
    up = el('Up'),
    reload = el('Reload'),
    stop = el('Stop'),
    status = pane.querySelector('[role=status]');
  const columns = [...pane.querySelectorAll('[data-by]')];
  const events = new AbortController(),
    options = { signal: events.signal };
  const collator = new Intl.Collator('ko', { numeric: true, sensitivity: 'base' });
  const date = new Intl.DateTimeFormat('ko-KR', { year: 'numeric', month: '2-digit', day: '2-digit' });
  const HEIGHT = 40,
    extra = 5;
  let rev = 0,
    all = [],
    visible = [],
    selected = -1,
    sortKey = 1,
    direction = 1,
    term = '',
    skipped = 0;
  let reading = false,
    paused = false,
    waiting = false,
    changing = false,
    dead = false,
    ended = '',
    ready = false;
  let timer = 0,
    paint = 0,
    work = 0,
    resume = null,
    dirty = false,
    ordered = false;
  let lastRange = null,
    userSelected = false;
  const command = (action, id = 0) => send('files_' + action, token + ':' + rev, id);
  function close() {
    command('close');
  }
  function back() {
    if (!up.disabled) change('up');
    else close();
  }
  function cancelWork() {
    clearTimeout(work);
    resume = null;
    dirty = false;
  }
  function pause(value) {
    if (paused === value) return;
    paused = value;
    if (paused) {
      clearTimeout(timer);
      clearTimeout(work);
      cancelAnimationFrame(paint);
      paint = 0;
    } else {
      if (resume) work = setTimeout(resume, 0);
      draw();
      request();
    }
  }
  function destroy() {
    dead = true;
    clearTimeout(timer);
    cancelWork();
    cancelAnimationFrame(paint);
    events.abort();
    resize.disconnect();
    pane.remove();
    style.remove();
    visible = [];
    all = [];
  }
  function request(delay = 0) {
    clearTimeout(timer);
    if (dead || paused || !reading || waiting || changing || resume) return;
    timer = setTimeout(() => {
      waiting = true;
      command('next');
    }, delay);
  }
  function change(action, id) {
    if (changing || dead) return;
    changing = true;
    clearTimeout(timer);
    command(action, id);
  }
  function showMessage(title, detail = '') {
    empty.querySelector('strong').textContent = title;
    empty.querySelector('span').textContent = detail;
  }
  function fileType(row) {
    if (row[2]) return '폴더';
    const i = row[1].lastIndexOf('.');
    return i > 0 && i < row[1].length - 1 ? row[1].slice(i + 1, i + 13).toUpperCase() : '파일';
  }
  function size(n) {
    const k = n < 1024 ? 0 : Math.min(4, Math.floor(Math.log2(n) / 10));
    return (
      (n / 1024 ** k).toLocaleString('ko-KR', { maximumFractionDigits: 1 }) +
      ' ' +
      ['B', 'KB', 'MB', 'GB', 'TB'][k]
    );
  }
  function summary() {
    const count = visible.length.toLocaleString('ko-KR');
    let text = ready ? (term ? '검색 결과 ' + count + '개' : count + '개 항목') : '폴더 미선택';
    if (reading) text += '  ·  읽는 중';
    else if (resume) text += '  ·  정리 중';
    else if (ended) text += '  ·  ' + ended;
    if (skipped) text += '  ·  제외 ' + skipped + '개';
    if (status.textContent !== text) status.textContent = text;
    stop.hidden = !reading;
    empty.hidden = visible.length > 0;
    if (!visible.length && ready) {
      showMessage(
        ended || (reading ? '폴더를 읽는 중' : term ? '일치하는 항목이 없습니다' : '빈 폴더입니다'),
      );
    }
    for (const b of columns) {
      b.disabled = !ready;
      const sorted = +b.dataset.by === sortKey;
      b.dataset.order = sorted && !reading && !resume ? (direction === 1 ? '↑' : '↓') : '';
      b.setAttribute(
        'aria-label',
        b.textContent +
          (sorted && !reading && !resume ? (direction === 1 ? ' 오름차순' : ' 내림차순') : ' 정렬'),
      );
    }
  }
  function draw() {
    if (dead || paused) return;
    const from = Math.max(0, Math.floor(list.scrollTop / HEIGHT) - extra);
    const to = Math.min(visible.length, from + Math.ceil(list.clientHeight / HEIGHT) + 2 * extra);
    // Row objects are immutable. Appending a batch beyond the viewport
    // must not replace focused options or repeat layout/date formatting.
    spacer.style.height = visible.length * HEIGHT + 'px';
    if (
      lastRange &&
      lastRange.source === visible &&
      lastRange.from === from &&
      lastRange.to === to &&
      lastRange.selected === selected
    ) {
      for (const line of spacer.children) line.setAttribute('aria-setsize', visible.length);
      summary();
      return;
    }
    lastRange = { source: visible, from, to, selected };
    const fragment = document.createDocumentFragment();
    for (let i = from; i < to; i++) {
      const row = visible[i];
      const line = document.createElement('div');
      line.className = 'fl-row';
      line.id = 'fl-id-' + row[0];
      line.dataset.index = i;
      line.style.top = i * HEIGHT + 'px';
      line.setAttribute('role', 'option');
      line.setAttribute('aria-selected', String(i === selected));
      line.setAttribute('aria-setsize', visible.length);
      line.setAttribute('aria-posinset', i + 1);
      const name = document.createElement('span');
      name.innerHTML = svg(row[2] ? 'folder' : 'file');
      name.className = row[2] ? 'fl-dir' : 'fl-file';
      const label = document.createElement('bdi');
      label.textContent = row[1];
      name.append(label);
      name.title = row[1];
      line.append(name);
      for (const value of [
        fileType(row),
        row[4] == null ? '—' : date.format(row[4] * 1000),
        row[2] ? '—' : size(row[3]),
      ]) {
        const cell = document.createElement('span');
        cell.textContent = value;
        line.append(cell);
      }
      fragment.append(line);
    }
    spacer.replaceChildren(fragment);
    if (selected >= from && selected < to)
      list.setAttribute('aria-activedescendant', 'fl-id-' + visible[selected][0]);
    else list.removeAttribute('aria-activedescendant');
    summary();
  }
  function schedule() {
    if (!paint && !paused)
      paint = requestAnimationFrame(() => {
        paint = 0;
        draw();
      });
  }
  function select(index, focus = true) {
    selected = Math.min(visible.length - 1, Math.max(0, index));
    if (focus) {
      userSelected = true;
      list.focus({ preventScroll: true });
    }
    const top = selected * HEIGHT;
    if (top < list.scrollTop) list.scrollTop = top;
    else if (top + HEIGHT > list.scrollTop + list.clientHeight)
      list.scrollTop = top + HEIGHT - list.clientHeight;
    schedule();
  }
  function compare(a, b) {
    if (a[2] !== b[2]) return a[2] ? -1 : 1;
    const primary =
      sortKey === 1
        ? 0
        : sortKey === 2
          ? collator.compare(fileType(a), fileType(b))
          : (a[sortKey] || 0) - (b[sortKey] || 0);
    return direction * (primary || collator.compare(a[1], b[1])) || a[0] - b[0];
  }
  // Keep the first page interactive. Incremental batches stay in enumeration
  // order until EOF. Filter the cached lower-case keys, then merge sorted runs
  // in short slices. A new query, folder or close invalidates prior work.
  function rebuild(reset, sort) {
    cancelWork();
    const chosen = reset || !userSelected ? null : visible[selected];
    const src = all;
    let result = [];
    const mustSort = sort && !ordered;
    let i = 0,
      width = 256,
      offset = 0,
      buffer = [],
      runs = false,
      merge = null;
    if (reset) {
      list.scrollTop = 0;
      selected = -1;
      userSelected = false;
    }
    function step() {
      if (dead || paused) return;
      const until = performance.now() + 5;
      while (i < src.length) {
        const end = Math.min(i + 1024, src.length);
        for (; i < end; i++) if (!term || src[i][5].includes(term)) result.push(src[i]);
        if (performance.now() >= until) return more();
      }
      if (mustSort && result.length > 1) {
        while (!runs && offset < result.length) {
          const run = result.slice(offset, offset + 256).sort(compare);
          for (let j = 0; j < run.length; j++) result[offset + j] = run[j];
          offset += 256;
          if (performance.now() >= until) return more();
        }
        if (!runs) {
          offset = 0;
          runs = true;
        }
        while (width < result.length) {
          if (!merge) {
            const mid = Math.min(result.length, offset + width);
            merge = { a: offset, b: mid, mid, end: Math.min(result.length, mid + width) };
          }
          const m = merge;
          const bound = Math.min(m.end, offset + 512);
          while (offset < bound) {
            const left = m.b >= m.end || (m.a < m.mid && compare(result[m.a], result[m.b]) <= 0);
            buffer[offset++] = left ? result[m.a++] : result[m.b++];
          }
          if (offset === m.end) merge = null;
          if (offset >= result.length) {
            [result, buffer] = [buffer, result];
            offset = 0;
            width *= 2;
          }
          if (performance.now() >= until) return more();
        }
      }
      resume = null;
      if (mustSort && !term && !reading && !dirty) {
        all = result;
        ordered = true;
      }
      visible = result;
      selected = chosen ? visible.indexOf(chosen) : -1;
      if (selected < 0 && visible.length) selected = 0;
      if (reset || (chosen && document.activeElement === list)) select(selected, false);
      if (dirty) {
        rebuild(false, !reading);
        return;
      }
      schedule();
      request();
    }
    function more() {
      resume = step;
      work = setTimeout(step, 0);
    }
    resume = step;
    if (!paused) step();
    if (resume) schedule();
  }
  function receive(key, revision, event) {
    if (dead || token !== key || revision < rev) return;
    rev = revision;
    waiting = false;
    if (event.type === 'wait') {
      request(8);
      return;
    }
    if (event.type === 'rows') {
      for (const row of event.rows) {
        row.push(row[1].normalize('NFC').toLowerCase());
        all.push(row);
        if (!term || row[5].includes(term)) visible.push(row);
      }
      if (selected === -1 && visible.length) selected = 0;
      skipped = event.skipped;
      reading = !event.done;
      if (resume) dirty = true;
      else if (!reading) rebuild(false, true);
      schedule();
      request();
      return;
    }
    changing = false;
    if (event.type === 'begin') {
      cancelWork();
      ready = true;
      reading = true;
      ended = '';
      skipped = 0;
      all = [];
      visible = [];
      ordered = false;
      selected = -1;
      userSelected = false;
      list.scrollTop = 0;
      el('Label').textContent = event.label;
      up.disabled = !event.up;
      query.disabled = false;
      reload.disabled = false;
      query.value = term = '';
      list.focus({ preventScroll: true });
    } else if (event.type === 'error') {
      reading = false;
      ended = '폴더에 접근할 수 없습니다';
      if (!ready) showMessage(ended, '다른 로컬 폴더를 선택하세요.');
    } else if (event.type === 'stopped') {
      reading = false;
      ended = '읽기 중지됨';
      rebuild(false, true);
    }
    schedule();
    request();
  }
  function search() {
    const next = query.value.normalize('NFC').trim().toLowerCase();
    if (term === next) return;
    term = next;
    rebuild(true, !reading);
  }
  function enter() {
    const item = visible[selected];
    if (!resume && item?.[2]) change('enter', item[0]);
  }
  pick.onclick = (e) => {
    if (e.isTrusted) change('pick');
  };
  el('Close').onclick = close;
  up.onclick = () => change('up');
  reload.onclick = () => change('reload');
  stop.onclick = () => change('stop');
  query.oninput = (e) => {
    if (!e.isComposing) search();
  };
  query.oncompositionend = search;
  for (const b of columns)
    b.onclick = () => {
      const key = +b.dataset.by;
      direction = sortKey === key ? -direction : 1;
      sortKey = key;
      ordered = false;
      rebuild(true, true);
    };
  list.onscroll = schedule;
  list.onclick = (e) => {
    const line = e.target.closest('.fl-row');
    if (!line) return;
    const index = +line.dataset.index;
    if (line.id !== 'fl-id-' + visible[index]?.[0]) return;
    select(index);
    if (visible[index]?.[2]) enter();
  };
  document.addEventListener(
    'keydown',
    (e) => {
      if (e.isComposing || e.keyCode === 229 || e.defaultPrevented) return;
      const k = e.key;
      if (e.ctrlKey && !e.altKey && !e.shiftKey && k.toLowerCase() === 'f' && ready) {
        query.focus();
        query.select();
      } else if ((e.altKey && k === 'ArrowLeft') || (e.target === list && k === 'Backspace')) back();
      else if (k === 'Escape') {
        if (query.value) {
          query.value = '';
          search();
          query.focus();
        } else close();
      } else if (k === 'F5' && ready) change('reload');
      else if (e.ctrlKey || e.altKey || e.meta) return;
      else if (e.target === query && k === 'ArrowDown') select(Math.max(selected, 0));
      else if ((e.target === list || e.target === query) && k === 'Enter') enter();
      else if (e.target === list) {
        const step = Math.max(1, Math.floor(list.clientHeight / HEIGHT));
        const next = {
          ArrowUp: selected - 1,
          ArrowDown: selected + 1,
          PageUp: selected - step,
          PageDown: selected + step,
          Home: 0,
          End: visible.length - 1,
        };
        if (!Object.hasOwn(next, k)) return;
        select(next[k]);
      } else return;
      e.preventDefault();
      e.stopImmediatePropagation();
    },
    { capture: true, ...options },
  );
  const resize = new ResizeObserver(schedule);
  resize.observe(list);
  summary();
  pick.focus({ preventScroll: true });
  return { receive, pause, close, back, destroy };
}
