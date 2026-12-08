"""Add the limited 1.2.5 black palette and contextual tab glyphs."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
ui = root / "project/src/ui.html"
tests = root / "test_ui.py"


def replace_once(source: str, before: str, after: str) -> str:
    if source.count(before) != 1:
        raise SystemExit(f"Unexpected generated 1.2.5 source near {before[:70]!r}")
    return source.replace(before, after, 1)


html = ui.read_text(encoding="utf-8")
html = replace_once(
    html,
    "body{--panel:#101010;--toolbar:#171717;--field:#090909;--hover:#2a2a2a;--line:#303030;--muted:#a9a9a9;--tab-active:#202020;--tab-idle:#090909}",
    """body:not(.light){--frame:#000000;--panel:#080808;--toolbar:#0a0a0a;--field:#121212;--hover:#202020;--line:#303030;--muted:#b4b4b4;--tab-active:#151515;--tab-idle:#030303}
#tabs .select[data-icon-mode="insecure"]>svg{color:#e7ad55}
body.light #tabs .select[data-icon-mode="insecure"]>svg{color:#854600}""",
)
html = replace_once(
    html,
    "const paths={warning:",
    """const paths={tab_new:'<path d="M5 3h10l4 4v14H5zM15 3v4h4m-7 4v6m-3-3h6"/>',tab_low:'<path d="M20 4c-8 0-14 4-14 11a3 3 0 0 0 3 3c7 0 11-6 11-14ZM3 21l10-10"/>',warning:""",
)
html = replace_once(
    html,
    "function structuralTabs(tabs)",
    """// Derive glyphs from existing local session state. Do not request favicons
// or other remote resources and never replace the separate audio controls.
function tabAppearance(t){
    const url=typeof t.url==='string'?t.url:'';
    const insecure=/^http:/i.test(url);
    const blank=!url||url==='about:blank'||(url==='https://www.google.com/'&&/^(New tab|새 탭)$/i.test(t.title||''));
    const mode=t.private?'private':t.sleep?'sleep':insecure?'insecure':t.low?'tab_low':blank?'tab_new':'globe';
    const iconName=mode==='insecure'?'warning':mode;
    const states=[t.private?'시크릿':'',t.sleep?'로딩 대기':t.low?'메모리 절약':'',insecure?'HTTP · 암호화되지 않음':'',blank?'새 탭':''].filter(Boolean);
    return {mode,iconName,states};
}
function describeTab(label,t){
    const {mode,iconName,states}=tabAppearance(t);
    if(label.dataset.iconMode!==mode){
        label.dataset.iconMode=mode;
        label.firstElementChild.replaceWith(icon(iconName));
    }
    const tooltip=[t.url,...states].filter(Boolean).join(' · ');
    if(label.title!==tooltip)label.title=tooltip;
    label.setAttribute('aria-label',[(t.title||t.url||'새 탭'),...states].join(' · '));
}
function structuralTabs(tabs)""",
)
html = replace_once(
    html,
    """const tooltip=t.url+(t.sleep?' · 로딩 대기':t.low?' · 메모리 절약':'');if(label.title!==tooltip)label.title=tooltip;const name=label.querySelector('.name');if(name.textContent!==(t.title||t.url))name.textContent=t.title||t.url;const mode=t.private?'private':t.sleep?'sleep':'globe';if(label.dataset.iconMode!==mode){label.dataset.iconMode=mode;label.firstElementChild.replaceWith(icon(mode));}""",
    """describeTab(label,t);const name=label.querySelector('.name');if(name.textContent!==(t.title||t.url))name.textContent=t.title||t.url;""",
)
html = replace_once(
    html,
    """select.append(icon(t.private?'private':'globe'),label);""",
    """select.append(icon('globe'),label);describeTab(select,t);""",
)
ui.write_text(html, encoding="utf-8")

test = tests.read_text(encoding="utf-8")
test = replace_once(
    test,
    "    # Real browser mouse gestures, mocked native IPC. A click must not start a drag.",
    """    # Dark palette, existing light theme, contextual glyphs and local-only UI.
    assert page.locator('body').evaluate("e=>getComputedStyle(e).getPropertyValue('--toolbar').trim()")=='#0a0a0a'
    render(light=True)
    assert page.locator('body').evaluate("e=>getComputedStyle(e).getPropertyValue('--toolbar').trim()")=='#fff'
    render(light=False)
    old_tabs=state['tabs']
    page.evaluate("window.stableIcon=document.querySelector('#tabs .select svg')")
    render(tabs=[dict(old_tabs[0],playing=True),old_tabs[1]])
    assert page.evaluate("stableIcon===document.querySelector('#tabs .select svg')")
    assert page.locator('#tabs [data-audio-id="1"]').get_attribute('data-audio')=='playing'
    cases=[
        ({'url':'about:blank','title':'New tab'},'tab_new'),
        ({'url':'https://www.google.com/','title':'New tab'},'tab_new'),
        ({'url':'https://www.google.com/','title':'Google'},'globe'),
        ({'private':True,'url':'http://example.test/'},'private'),
        ({'sleep':True},'sleep'),
        ({'low':True},'tab_low'),
        ({'url':'http://example.test/','low':True},'insecure'),
    ]
    for change, mode in cases:
        render(tabs=[dict(old_tabs[0],**change),old_tabs[1]])
        assert page.locator('#tabs .select').first.get_attribute('data-icon-mode')==mode
    assert '암호화되지 않음' in page.locator('#tabs .select').first.get_attribute('aria-label')
    assert page.locator('#tabs img').count()==0
    render(tabs=old_tabs)
    # Real browser mouse gestures, mocked native IPC. A click must not start a drag.""",
)
# Preserve the selected-tab visual check at the intentionally darker color.
test = replace_once(
    test,
    "assert page.locator('.tab.active').evaluate('e=>getComputedStyle(e).backgroundColor')=='rgb(32, 32, 32)'",
    "assert page.locator('.tab.active').evaluate('e=>getComputedStyle(e).backgroundColor')=='rgb(21, 21, 21)'",
)
# The 1.2.5 settings redesign removed the old toolbar feedback button.
# The installer's mandatory WebView2 probe must check controls that exist.
rust = root / "project/src/main.rs"
source = rust.read_text(encoding="utf-8")
source = replace_once(
    source,
    "document.getElementById('feedbackButton') && document.getElementById('windowControls')",
    "document.getElementById('downloadButton') && document.getElementById('settingsNav') && document.getElementById('windowControls')",
)
rust.write_text(source, encoding="utf-8")
# Run the exact native probe predicate against the generated browser chrome.
test = replace_once(
    test,
    "    assert not page.locator('#quick').is_visible()\n    assert page.locator('.toolbar').bounding_box()",
    """    probe_source=(Path(__file__).parent/'project/src/main.rs').read_text(encoding='utf-8')
    marker='evaluate_script_with_callback("Boolean(window.__hwigoatReadyAck'
    native_probe='Boolean(window.__hwigoatReadyAck'+probe_source.split(marker,1)[1].split('",move',1)[0]
    assert page.evaluate(native_probe), 'Mandatory native installer UI probe rejects the generated toolbar'
    assert not page.locator('#quick').is_visible()
    assert page.locator('.toolbar').bounding_box()""",
)
tests.write_text(test, encoding="utf-8")
