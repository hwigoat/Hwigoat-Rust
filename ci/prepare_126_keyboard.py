"""Use event-queue modifier state for native WebView2 accelerators.
Microsoft's AcceleratorKeyPressed contract recommends GetKeyState for Ctrl/Alt.
Retain GetAsyncKeyState for native drag/escape polling, and preserve every
browser_shortcut mapping, AltGr guard, key-up/repeat and IME policy.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/'project/src/main.rs'
s=p.read_text(encoding='utf-8')
for name,key in [('ctrl','0x11'),('shift','0x10'),('alt','0x12')]:
    old=f'let {name}=(unsafe{{GetAsyncKeyState({key})}})<0;'
    assert s.count(old)==1,(name,s.count(old))
    s=s.replace(old,f'let {name}=(unsafe{{GetKeyState({key})}})<0;',1)
old='    fn GetAsyncKeyState(key:i32)->i16;'
assert s.count(old)==1
s=s.replace(old,old+'\n    fn GetKeyState(key:i32)->i16;',1)
assert 'fn mouse_held()->bool{(unsafe{GetAsyncKeyState(0x01)})<0}' in s
assert 'fn escape_held()->bool{(unsafe{GetAsyncKeyState(0x1b)})<0}' in s
p.write_text(s,encoding='utf-8')
