"""1.2.6 Christmas candidate on exact prepared 1.2.5d."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/'project/src/ui.html'
s=p.read_text(encoding='utf-8')
anchor='</style><body>'
assert s.count(anchor)==1
s=s.replace(anchor,'''body.christmas,body.christmas.light{--frame:#09251b;--panel:#102e23;--toolbar:#123b2c;--field:#0b241c;--hover:#24503b;--line:#79623d;--muted:#d6c6a1;--tab-active:#24503b;--tab-idle:#0b281d;--text:#fff4dc;--accent:#e9c779;color:#fff4dc}
body.christmas #christmasTheme{background:#70242e;color:#fff4dc;border:1px solid #e9c779}
</style><body>''')
anchor='</body>'
assert s.count(anchor)==1
s=s.replace(anchor,'''<script>
(()=>{
const section=document.querySelector('[data-page="appearance"]');
if(!section)return;
const button=document.createElement('button');
button.id='christmasTheme';button.type='button';button.setAttribute('role','switch');
let enabled=false;
try{enabled=localStorage.getItem('hwigoat.christmas.theme')==='1';}catch{}
function apply(){document.body.classList.toggle('christmas',enabled);button.setAttribute('aria-checked',String(enabled));button.textContent='크리스마스 테마 '+(enabled?'켜짐':'꺼짐');}
button.onclick=()=>{enabled=!enabled;try{localStorage.setItem('hwigoat.christmas.theme',enabled?'1':'0');}catch{}apply();};
const heading=document.createElement('h2');heading.textContent='1.2.6 크리스마스 테마 업데이트';section.append(heading,button);apply();
})();
</script></body>''')
s=s.replace('1.2.5d','1.2.6')
p.write_text(s,encoding='utf-8')
p=root/'test_ui.py'
s=p.read_text(encoding='utf-8')
old="    assert 'Hwigoat Rust 1.2.5d' in diag and 'naver.com' not in diag"
assert s.count(old)==1, "Unexpected diagnostic regression assertion"
s=s.replace(old,"    assert 'Hwigoat Rust 1.2.6' in diag, 'Candidate diagnostic version mismatch'\n    assert 'naver.com' not in diag, 'Diagnostic leaked browsing URL'",1)
anchor="    # Real browser mouse gestures"
assert s.count(anchor)==1
s=s.replace(anchor,'''    # Optional palette; default and toggle must not change the ordinary theme.
    assert not page.locator('body').evaluate("e=>e.classList.contains('christmas')")
    page.locator('#christmasTheme').evaluate('e=>e.click()')
    assert page.locator('body').evaluate("e=>getComputedStyle(e).getPropertyValue('--toolbar').trim()")=='#123b2c'
    page.locator('#christmasTheme').evaluate('e=>e.click()')
    assert not page.locator('body').evaluate("e=>e.classList.contains('christmas')")
'''+anchor)
p.write_text(s,encoding='utf-8')

