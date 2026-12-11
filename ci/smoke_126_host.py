"""Actual Windows/WebView2 entry-point checks in a disposable profile.
No product IPC injection, site script injection, accounts, or updater changes.
The local fixture deliberately exercises History API navigation and a muted
canvas video. It is not a claim of YouTube streaming or codec validation.
"""
from __future__ import annotations
import ctypes as C
from ctypes import wintypes as W
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import threading
import time
import uuid

exe=Path(sys.argv[1]).resolve(strict=True)
support=Path(sys.argv[2]).resolve(strict=True)
out=Path(sys.argv[3]).resolve();out.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(support))
from compare import Windows,bind
w=Windows();u=C.WinDLL('user32');k=C.WinDLL('kernel32')
window_pid=bind(u,'GetWindowThreadProcessId',W.DWORD,W.HWND,C.POINTER(W.DWORD))
get_class=bind(u,'GetClassNameW',C.c_int,W.HWND,W.LPWSTR,C.c_int)
get_long=bind(u,'GetWindowLongPtrW',C.c_ssize_t,W.HWND,C.c_int)
get_owner=bind(u,'GetWindow',W.HWND,W.HWND,W.UINT)
cursor=bind(u,'SetCursorPos',W.BOOL,C.c_int,C.c_int)
mouse=bind(u,'mouse_event',None,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
spi=bind(u,'SystemParametersInfoW',W.BOOL,W.UINT,W.UINT,C.c_void_p,W.UINT)
to_screen=bind(u,'ClientToScreen',W.BOOL,W.HWND,C.POINTER(W.POINT))
dpi=bind(u,'GetDpiForWindow',W.UINT,W.HWND)
clip_open=bind(u,'OpenClipboard',W.BOOL,W.HWND)
clip_close=bind(u,'CloseClipboard',W.BOOL)
clip_sequence=bind(u,'GetClipboardSequenceNumber',W.DWORD)
clip_get=bind(u,'GetClipboardData',W.HANDLE,W.UINT)
lock=bind(k,'GlobalLock',C.c_void_p,W.HANDLE)
unlock=bind(k,'GlobalUnlock',W.BOOL,W.HANDLE)
checks=[];events=[];requests=[];stages=[];guard=threading.Lock();app=None;hwnd=None

def check(value,message):
    if not value:raise AssertionError(message)
    checks.append(message);print('PASS:',message,flush=True)

def until(predicate,message,seconds=15):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        result=predicate()
        if result:return result
        time.sleep(.05)
    raise AssertionError(message)

def overlays():
    found=[]
    @w.callback
    def visit(h,_):
        pid=W.DWORD();window_pid(h,C.byref(pid))
        text=C.create_unicode_buffer(128);get_class(h,text,len(text))
        if app and pid.value==app.pid and text.value=='HwigoatChristmasSnow126' and w.visible(h):found.append(h)
        return True
    w.enum(visit,0);return found

def click_point(x,y):
    check(w.foreground()==hwnd,'Native input targets the test browser')
    check(bool(cursor(round(x),round(y))),'Native pointer moved')
    mouse(2,0,0,0,0);mouse(4,0,0,0,0);return time.monotonic()

def key(vk):w.keys((vk,0,0),(vk,0,2))
def chord(*vks):w.keys(*[(v,0,0) for v in vks],*[(v,0,2) for v in reversed(vks)])

def clipboard():
    if not clip_open(None):return None
    try:
        handle=clip_get(13)
        if not handle:return None
        ptr=lock(handle)
        if not ptr:return None
        try:return C.wstring_at(ptr)
        finally:unlock(handle)
    finally:clip_close()

def copy_address(expected):
    # A click in an already focused address is legitimately caret placement.
    # Exercise the requested page -> address click path without Ctrl+A or IPC.
    click_ui('Local page draft')
    point=uia(expected,address=True);click_point(point['x'],point['y'])
    time.sleep(.15)
    sequence=clip_sequence();w.ctrl(hwnd,0x43)
    return until(lambda:clipboard() if clip_sequence()!=sequence else None,
        'Native address click and Ctrl+C did not produce a new Unicode clipboard value',3)

def uia(name, address=False):
    script=r'''
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$r=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]::new([long]$env:TEST_HWND))
$c=[System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty,$env:TEST_NAME)
if($env:TEST_ADDRESS -eq '1'){
    $edit=[System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty,[System.Windows.Automation.ControlType]::Edit)
    $combo=[System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty,[System.Windows.Automation.ControlType]::ComboBox)
    $c=[System.Windows.Automation.OrCondition]::new($edit,$combo)
}
$items=@($r.FindAll([System.Windows.Automation.TreeScope]::Descendants,$c) | Where-Object {$_.Current.IsEnabled -and -not $_.Current.IsOffscreen -and $_.Current.BoundingRectangle.Width -gt 0})
$matchedTypes=($items | ForEach-Object {$_.Current.ControlType.ProgrammaticName}) -join ', '
if($env:TEST_ADDRESS -eq '1'){
    $items=@($items | Where-Object {
        $pattern=$null
        $_.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$pattern) -and $pattern.Current.Value -ceq $env:TEST_NAME
    })
}
if($env:TEST_SWITCH -eq '1'){
    $items=@($items | Where-Object {$_.Current.ControlType.ProgrammaticName -in @('ControlType.Button','ControlType.CheckBox')})
}
if($items.Count -ne 1){throw ('Expected one visible actionable control: '+$env:TEST_NAME+'; got '+$items.Count+'; matched types: '+$matchedTypes)}
$b=$items[0].Current.BoundingRectangle
@{x=$b.X+$b.Width/2;y=$b.Y+$b.Height/2;type=$items[0].Current.ControlType.ProgrammaticName} | ConvertTo-Json -Compress
'''
    data=sp.check_output(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],env=dict(os.environ,TEST_HWND=str(hwnd),TEST_NAME=name,TEST_ADDRESS='1' if address else '0',TEST_SWITCH='1' if name in (THEME,SNOW) else '0'),timeout=15,creationflags=sp.CREATE_NO_WINDOW)
    return json.loads(data.decode('utf-8-sig'))

def click_ui(name):
    point=uia(name);clicked=click_point(point['x'],point['y']);time.sleep(.3);return clicked

def browser_state():
    """Read chrome controls without focusing/editing them or querying page JS."""
    script=r'''
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$r=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]::new([long]$env:TEST_HWND))
$all=$r.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
$names=@([string][char]0xc8fc+[char]0xc18c+[char]0xcc3d)
$fields=@($all | Where-Object { $_.Current.Name -in $names -and $_.Current.IsEnabled -and -not $_.Current.IsOffscreen })
$address=$null
foreach($f in $fields){
  $v=$null
  if($f.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$v)){
    $b=$f.Current.BoundingRectangle
    $address=@{value=$v.Current.Value;focused=$f.Current.HasKeyboardFocus;x=$b.X+$b.Width/2;y=$b.Y+$b.Height/2;top=$b.Y;type=$f.Current.ControlType.ProgrammaticName}
    break
  }
}
$tabs=@()
foreach($t in $all){
  if($t.Current.ControlType -ne [System.Windows.Automation.ControlType]::TabItem -or $t.Current.IsOffscreen){continue}
  if($null -ne $address -and $t.Current.BoundingRectangle.Y -ge $address.top){continue}
  $v=$null;$selected=$null
  if($t.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern,[ref]$v)){$selected=$v.Current.IsSelected}
  $tabs+=@{name=$t.Current.Name;selected=$selected}
}
$f=[System.Windows.Automation.AutomationElement]::FocusedElement
@{title=$r.Current.Name;address=$address;tabs=$tabs;focus=if($null -ne $f){@{pid=$f.Current.ProcessId;type=$f.Current.ControlType.ProgrammaticName;name=$f.Current.Name}}else{$null}} | ConvertTo-Json -Depth 6 -Compress
'''
    raw=sp.check_output(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
        env=dict(os.environ,TEST_HWND=str(hwnd)),timeout=15,creationflags=sp.CREATE_NO_WINDOW)
    return json.loads(raw.decode('utf-8-sig'))

def stage(name):
    state=browser_state()
    with guard:
        latest={e['token']:e.copy() for e in events}
        report=dict(stage=name,ui=state,requests=list(requests),documents=list(latest.values()),
            alive=app is not None and app.poll() is None)
    stages.append(report)
    print('NAVIGATION_STAGE:',json.dumps(report,ensure_ascii=True),flush=True)
    return state

def page_signal(*,url=None,token=None,visible=None,since=0):
    # Never select an old visible report after that document became hidden.
    with guard:
        latest={e['token']:e for e in events}
        for e in reversed(list(latest.values())):
            if e['received']<max(since,time.monotonic()-2):continue
            if url is not None and e['url']!=url:continue
            if token is not None and e['token']!=token:continue
            if visible is not None and e['visible']!=visible:continue
            return e.copy()
    return None

def has_tabs(count):
    data=browser_state()
    return data if len(data['tabs'])==count and sum(t['selected'] is True for t in data['tabs'])==1 else None


MENU='\uc124\uc815 \ubc0f \uae30\ub85d'
BACK='\uc6f9\ud398\uc774\uc9c0\ub85c \ub3cc\uc544\uac00\uae30'
THEME='\ud06c\ub9ac\uc2a4\ub9c8\uc2a4 \ud14c\ub9c8'
SNOW='\uc720\ud734 \ub208 \ud6a8\uacfc'

def last():
    with guard:return next((e.copy() for e in reversed(events) if e['visible']),events[-1].copy() if events else None)

def capture(label):
    if not hwnd or not w.visible(hwnd):return
    from PIL import ImageGrab
    r=W.RECT()
    if w.rect(hwnd,C.byref(r)):ImageGrab.grab(bbox=(r.left,r.top,r.right,r.bottom)).save(out/(label+'.png'))

BODY=b'''<!doctype html><meta charset=utf-8><title>1.2.6 local media and address fixture</title>
<style>body{margin:0;background:#203647;color:white;min-height:2500px;font:18px sans-serif}header{position:fixed;top:8px;left:12px;z-index:2}button{padding:8px;margin:4px}video{position:fixed;top:100px;left:16px;width:320px;height:180px}input{position:fixed;top:300px;left:16px;width:300px}</style>
<header><button id=next>Next local video</button><button id=hash>Change fragment</button><button id=full>Local video fullscreen</button></header>
<video id=v muted autoplay playsinline controls></video><input id=draft aria-label="Local page draft">
<script>
const token=crypto.randomUUID(),v=document.getElementById('v'),canvas=document.createElement('canvas');
canvas.width=320;canvas.height=180;const ctx=canvas.getContext('2d');let frames=0,clicks=0,resizes=0,paint=0;
setInterval(()=>{ctx.fillStyle='#102030';ctx.fillRect(0,0,320,180);ctx.fillStyle='#c09030';ctx.fillRect((++paint*4)%300,70,20,20)},33);
v.srcObject=canvas.captureStream(30);v.play().catch(()=>{});
if(v.requestVideoFrameCallback){const frame=()=>{frames++;v.requestVideoFrameCallback(frame)};v.requestVideoFrameCallback(frame)}
addEventListener('resize',()=>resizes++);addEventListener('click',()=>clicks++);
document.getElementById('next').onclick=()=>history.pushState({},'', '/watch?v=fixture_NEXT&list=Mix%2F1&t=17&dup=1&dup=2#chapter');
document.getElementById('hash').onclick=()=>location.hash='new-fragment';
document.getElementById('full').onclick=()=>v.requestFullscreen();
const report=()=>fetch('/sample',{method:'POST',body:JSON.stringify({token,url:location.href,w:innerWidth,h:innerHeight,scroll:scrollY,resizes,frames,time:v.currentTime,paused:v.paused,clicks,visible:document.visibilityState==='visible',draft:document.getElementById('draft').value})}).catch(()=>{});
setInterval(report,100);addEventListener('load',report);document.addEventListener('visibilitychange',report);
</script>'''

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if not self.path.startswith(('/watch','/start')):return self.send_error(404)
        with guard:requests.append(dict(path=self.path,received=time.monotonic()))
        self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(BODY)));self.end_headers();self.wfile.write(BODY)
    def do_POST(self):
        n=int(self.headers.get('Content-Length','0'))
        if self.path!='/sample' or not 0<n<4096:return self.send_error(400)
        item=json.loads(self.rfile.read(n));item['received']=time.monotonic()
        with guard:
            events.append(item)
            if len(events)>3000:del events[:1000]
        self.send_response(204);self.end_headers()

root=Path(os.environ['RUNNER_TEMP'])/('christmas-native-'+uuid.uuid4().hex)
local=root/'local';(local/'HwigoatRust').mkdir(parents=True)
profile=local/'HwigoatRust/session.json'
original_motion=C.c_int()
check(bool(spi(0x1042,0,C.byref(original_motion),0)),'OS animation preference readable')

def set_motion(enabled):
    # Disposable runner setting only, restored in finally; no product override.
    check(bool(spi(0x1043,0,C.c_void_p(int(enabled)),2)),'Temporary runner animation preference applied')

def prefs():
    try:return json.loads(profile.read_text(encoding='utf-8-sig'))
    except (OSError,ValueError):return {}

def start():
    global app,hwnd
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('HWIGOAT_')}
    env['LOCALAPPDATA']=str(local)
    app=sp.Popen([str(exe)],cwd=exe.parent,env=env)
    hwnd=w.get_window(app);w.focus(hwnd,app)
    until(lambda:last() and last()['received']>launched and last()['frames']>3 and last()['time']>0,'Real local video did not render')

def close():
    global app,hwnd
    check(bool(w.message(hwnd,0x0010,0,0)),'Normal browser close requested')
    check(app.wait(timeout=15)==0,'Normal browser close completed')
    app=None;hwnd=None

try:
    set_motion(True)
    with ThreadingHTTPServer(('127.0.0.2',0),Handler) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        origin=f'http://127.0.0.2:{server.server_port}'
        initial=origin+'/start?v=initial&list=initial#first'
        entry=dict(url=initial,title='Local fixture')
        # Only test-page session metadata; new preferences remain absent/default OFF.
        profile.write_text(json.dumps(dict(tabs=[entry],active=0,windows=[dict(tabs=[entry],active=0)])),encoding='utf-8')
        launched=time.monotonic();start()
        check(not prefs().get('christmas_theme',False) and not prefs().get('idle_snow',False),'Both new preferences default OFF')
        time.sleep(5.4);check(not overlays(),'Default OFF never creates a snow layer')
        click_ui(MENU)
        click_ui(THEME);until(lambda:prefs().get('christmas_theme') is True,'Theme ON was not saved')
        click_ui(SNOW);until(lambda:prefs().get('idle_snow') is True,'Snow ON was not saved')
        click_ui(THEME);until(lambda:prefs().get('christmas_theme') is False,'Theme OFF was not saved')
        check(prefs().get('idle_snow') is True,'Snow remains ON independently of theme')
        capture('independent-switches')
        mark=click_ui(BACK)
        before=last()
        time.sleep(4.2);check(not overlays(),'No snow before five seconds')
        layer=until(lambda:overlays(),'No snow after five seconds',3)[0]
        check(time.monotonic()-mark>=5.0,'Snow appeared only after idle threshold')
        check(w.foreground()==hwnd,'Snow does not take foreground focus')
        styles=get_long(layer,-20)
        check(styles&0x00080000 and styles&0x20 and styles&0x08000000,'Snow is layered, click-through and nonactivating')
        check(get_owner(layer,4)==hwnd,'Snow belongs only to the requesting browser window')
        check(last()['frames']>before['frames'] and last()['time']>before['time'],'Local video continues while snow is visible')
        capture('five-second-snow')
        click_ui('Next local video')
        until(lambda:not overlays(),'Input did not immediately remove snow',1)
        expected=origin+'/watch?v=fixture_NEXT&list=Mix%2F1&t=17&dup=1&dup=2#chapter'
        until(lambda:last()['url']==expected,'Same-document navigation did not occur')
        check(copy_address(expected)==expected,'Native address selection/copy preserves full engine URL and query')
        chord(0x12,0x25);time.sleep(.4)
        check(copy_address(initial)==initial,'Native Back restores the full engine URL')
        chord(0x12,0x27);time.sleep(.4)
        check(copy_address(expected)==expected,'Native Forward restores the full engine URL')
        key(0x1b)
        # Clear focus via a real content click, then scroll the existing document.
        click_ui('Local page draft');w.keys(*[(0,ord(ch),fl) for ch in 'keep draft' for fl in (4,6)])
        mouse(0x800,0,0,C.c_uint32(-360).value,0);time.sleep(.3)
        baseline=last();check(baseline['draft']=='keep draft','Page input entered normally')
        point=uia(expected,address=True);click_point(point['x'],point['y']);time.sleep(.15)
        w.keys(*[(0,ord(ch),fl) for ch in '127.0.0.2' for fl in (4,6)])
        time.sleep(.6)
        check(bool(uia('\uc8fc\uc18c \ucd94\ucc9c')),'Suggestion list is visible through native accessibility')
        capture('suggestions-open')
        after=last()
        check((after['token'],after['w'],after['h'],after['scroll'],after['resizes'])==(baseline['token'],baseline['w'],baseline['h'],baseline['scroll'],baseline['resizes']),'Suggestion open keeps the same WebView bounds, scroll and document')
        key(0x28);key(0x26);key(0x1b);time.sleep(.3)
        after=last()
        check((after['w'],after['h'],after['scroll'],after['resizes'])==(baseline['w'],baseline['h'],baseline['scroll'],baseline['resizes']),'Suggestion arrows/Escape do not resize or scroll the page')
        check(after['draft']=='keep draft' and after['frames']>baseline['frames'],'Suggestion input preserves page draft and video')
        # Focus change and minimize must remove the layer, not suspend the video.
        click_ui('Local page draft');time.sleep(5.4);until(lambda:overlays(),'Snow did not restart')
        w.show(hwnd,6);until(lambda:not overlays(),'Minimized window retained snow',1)
        time.sleep(.2);w.focus(hwnd,app)
        check(not overlays(),'Restored window starts a new idle period')
        time.sleep(5.4);until(lambda:overlays(),'Restored active window did not resume snow')
        dh=None
        dialog=sp.Popen([sys.executable,'-c',"import ctypes; ctypes.windll.user32.MessageBoxW(0,'Disposable focus fixture','Christmas focus fixture',0)"],creationflags=sp.CREATE_NO_WINDOW)
        try:
            dh=w.get_window(dialog);w.fore(dh)
            until(lambda:w.foreground()!=hwnd,'Focus fixture failed')
            until(lambda:not overlays(),'Inactive window retained snow',1)
        finally:
            if dialog.poll() is None:
                if dh:w.message(dh,0x0010,0,0)
                else:dialog.terminate()
                dialog.wait(timeout=5)
        w.focus(hwnd,app)
        set_motion(False);key(0x10);time.sleep(5.4)
        check(not overlays(),'Reduced-motion OS preference suppresses snow')
        set_motion(True);key(0x10);time.sleep(5.4);until(lambda:overlays(),'Snow did not resume after motion preference allowed')
        # A second tab must reset the timer and leave the first live document intact.
        first_token=last()['token']
        stage('before-second-tab-after-native-dialog')
        # Foreground restoration need not restore a WebView child keyboard focus.
        # Re-enter through an actual visible page input, not parent HWND keys.
        click_ui('Local page draft')
        focused=stage('second-tab-content-focus')
        check(focused['focus'] and focused['focus']['name']=='Local page draft',
            'Second-tab shortcut begins in the actual content WebView')
        check(len(focused['tabs'])==1,'Exactly one tab precedes Ctrl+T')
        mark=time.monotonic();w.ctrl(hwnd,0x54)
        until(lambda:not overlays(),'New-tab input did not immediately stop old snow',1)
        until(lambda:has_tabs(2),'Ctrl+T did not create/select a second tab')
        stage('second-tab-created')
        other=origin+'/watch?v=SECOND&list=other#second'
        address=browser_state()['address']
        check(address is not None,'Second tab exposes the real browser address field')
        click_point(address['x'],address['y']);w.ctrl(hwnd,0x41)
        w.keys(*[(0,ord(ch),fl) for ch in other for fl in (4,6)])
        entered=browser_state()['address']
        check(entered is not None and entered['value']==other,'Second-tab address input contains the exact test URL')
        navigating=time.monotonic();key(13)
        until(lambda:any(r['path']=='/watch?v=SECOND&list=other' and r['received']>=navigating for r in requests),
            'Second-tab navigation did not request the expected loopback document')
        stage('second-tab-get-received')
        second=until(lambda:page_signal(url=other,since=navigating),
            'Second-tab GET arrived but its document did not report its actual URL')
        check(second['token']!=first_token,'Second tab has a distinct document identity')
        until(lambda:page_signal(token=second['token'],visible=True,since=navigating),
            'Second-tab document reports its URL but is not visible')
        until(lambda:page_signal(token=first_token,visible=False,since=mark),
            'Old tab did not report becoming hidden')
        until(lambda:browser_state()['address'] and browser_state()['address']['value']==other,
            'Active second-tab engine URL is not displayed in the address field')
        stage('second-tab-visible-and-address-confirmed')
        check(copy_address(other)==other,'Address copy is scoped to the second active tab')
        switched=time.monotonic();w.ctrl(hwnd,9)
        until(lambda:not overlays(),'Tab switch did not immediately remove snow',1)
        until(lambda:page_signal(token=first_token,visible=True,since=switched),'Original live tab was not restored')
        check(page_signal(token=first_token,visible=True)['draft']=='keep draft','Tab switch preserves original live input')
        check(copy_address(expected)==expected,'Returning tab keeps its own full URL')
        click_ui('Local page draft')
        # F11 follows the same owning-window path, never a site overlay injection.
        key(0x7a);time.sleep(.4);check(not overlays(),'Fullscreen transition clears old snow geometry')
        time.sleep(5.4);layer=until(lambda:overlays(),'Fullscreen snow did not become visible')[0]
        capture('fullscreen-snow')
        key(0x7a);time.sleep(.3)
        check(last()['draft']=='keep draft','Fullscreen preserves user page input')
        close()
        launched=time.monotonic();start()
        check(prefs().get('idle_snow') is True and prefs().get('christmas_theme') is False,'Independent ON/OFF choices survive normal restart')
        click_ui(MENU);click_ui(SNOW)
        until(lambda:prefs().get('idle_snow') is False,'Snow OFF not saved')
        click_ui(THEME);until(lambda:prefs().get('christmas_theme') is True,'Theme-only selection not saved')
        click_ui(BACK);time.sleep(5.4)
        check(not overlays(),'Snow OFF stays off while Christmas theme is ON')
        close();launched=time.monotonic();start()
        check(prefs().get('christmas_theme') is True and prefs().get('idle_snow') is False,'Theme-only choice survives normal restart')
        click_ui(MENU);click_ui(THEME);until(lambda:prefs().get('christmas_theme') is False,'Theme reset not saved');click_ui(BACK)
        close()
        server.shutdown();thread.join(timeout=5)
    (out/'report.json').write_text(json.dumps(dict(status='passed',checks=checks,navigation_stages=stages,scope='actual WebView2 normal entry; synthetic local media/History API; not YouTube service playback'),indent=2),encoding='utf-8')
except Exception as error:
    capture('failure')
    try:stage('failure')
    except Exception as diagnostic_error:print('Navigation diagnostic unavailable:',str(diagnostic_error),flush=True)
    (out/'report.json').write_text(json.dumps(dict(status='failed',error=str(error),checks=checks,navigation_stages=stages,last=last(),alive=app is not None and app.poll() is None),indent=2),encoding='utf-8')
    raise
finally:
    spi(0x1043,0,C.c_void_p(original_motion.value),2)
    if app and app.poll() is None:
        if hwnd:w.message(hwnd,0x0010,0,0)
        try:app.wait(timeout=10)
        except sp.TimeoutExpired:sp.run(['taskkill.exe','/T','/F','/PID',str(app.pid)],timeout=10,check=False)
