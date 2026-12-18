"""Use trusted native pointer controls against the actual ephemeral maintenance browser."""
import ast
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import threading

stock=Path(sys.argv[1]).resolve()
local=Path(os.environ["LOCALAPPDATA"]).resolve()
assert os.environ.get("GITHUB_ACTIONS")=="true" and local.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve())
assert "UPDATE_SIGNING_KEY" not in os.environ
assert sp.check_output(["git","-C",str(stock),"rev-parse","HEAD"],text=True).strip()=="ca4eb58ff76f4893758b5427ddc0fd9b3c1438a3"

# Reuse only named helpers from the hash-pinned official native UI test. Its
# top-level fixture setup and historic lanes are deliberately not executed.
original=(stock/"opt-in"/"windows.py").read_text(encoding="utf-8")
tree=ast.parse(original)
imports=[node for node in tree.body if isinstance(node,(ast.Import,ast.ImportFrom))]
wanted={"digest","until","processes","window","get","close","control","Fixture","dialog"}
helpers=[node for node in tree.body if isinstance(node,(ast.FunctionDef,ast.ClassDef)) and node.name in wanted]
assert len(helpers)==len(wanted)
exec(compile(ast.Module(body=imports,type_ignores=[]),"<pinned-ui-imports>","exec"),globals())
prefix=original[original.index("u=C.WinDLL("):original.index("stock='261211_1.2.6'")]
extra1="u.GetClassNameW.argtypes=[W.HWND,W.LPWSTR,C.c_int]"
extra2=original[original.index("u.GetDlgItem.argtypes"):original.index("def dialog(")]
exec(prefix+"\n"+extra1+"\n"+extra2,globals())
exec(compile(ast.Module(body=helpers,type_ignores=[]),"<pinned-native-ui>","exec"),globals())

root=local/"HwigoatRustSetup"
app=local/"Programs"/"Hwigoat Rust"/"Hwigoat Rust.exe"
session=local/"HwigoatRust"/"session.json"
receipt=(root/"installed-version.txt").read_bytes()
agent=(root/"update-agent-1.2.8.exe")
assert receipt.strip()==b"1.2.8"
app_hash=digest(app)
agent_hash=digest(agent)
recovery_case=os.environ.get("MAINTENANCE_RECOVERY_CASE","embedded")
retained=root/"local-retained-christmas-browser-v1.exe"
stock_agent=root/"update-agent-261211_1.2.6.exe"
def recovery_state():
    if recovery_case=="present":
        assert digest(retained)=="739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53"
        assert digest(stock_agent)=="e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21"
    elif recovery_case=="absent":
        assert not retained.exists() and not stock_agent.exists()
recovery_state()
hits=[]
server=ThreadingHTTPServer(("127.0.0.1",0),Fixture)
threading.Thread(target=server.serve_forever,daemon=True).start()
url=f"http://127.0.0.1:{server.server_port}/legacy-window"
marker={"url":"https://example.org/kept-maintenance","title":"Retained through managed transition"}
session.write_text(json.dumps({"auto_update":False,"tabs":[{"url":url,"title":"Legacy maintenance fixture"}],"bookmarks":[marker]}),encoding="utf-8")
assert not (local/"HwigoatTheNextUpdater").exists()
p=sp.Popen([str(app)],env=dict(os.environ,HWIGOAT_PB_UI_PROBE="1"),cwd=app.parent)
try:
    w=get(app)
    assert w[1].pid==p.pid
    until(lambda:any(path=="/legacy-window" for path,ua in hits),"real old WebView2 content")
    until(lambda:control(w[0],"설치 안내 보기",False),"one-time native maintenance invitation",45)
    control(w[0],"설치 안내 보기")
    until(lambda:control(w[0],"확인하고 설치 시작",False),"native legacy setup choice",25)
    control(w[0],"확인하고 설치 시작")
    assert p.wait(55)==0,"old browser did not close normally after confirmation"
    preserved=session.read_bytes()
    archive=until(lambda:next(iter(root.glob(".managed-setup-*/Hwigoat-Next-Setup.exe")),None),"authenticated successor launched exact embedded setup",65)
    dialog(archive,"휘고트 브라우저 설치",7)
    marker_path=root/"next-managed-result.txt"
    until(lambda:marker_path.is_file() and marker_path.read_text().strip()=="setup complete","verified separate managed Setup completion",100)
    updater=local/"HwigoatTheNextUpdater"
    helpers=list(updater.glob("launcher/*/Hwigoat-Next.exe"))
    assert len(helpers)==1
    helper=helpers[0]
    assert sp.check_output([str(helper),"--status"],timeout=15).strip()==b"1.3.1d"
    assert sp.check_output([str(helper),"--auto-updates"],timeout=15).strip()==b"Automatic updates: off"
    assert receipt==(root/"installed-version.txt").read_bytes()
    assert app_hash==digest(app) and agent_hash==digest(agent)
    assert session.read_bytes()==preserved and marker in json.loads(preserved)["bookmarks"]
    assert not (local/"HwigoatTheNext131WebView2"/"session.json").exists()
    recovery_state()
    print("LOCAL RECOVERY STATE PRESERVED:",recovery_case,flush=True)
    print("PASS: real legacy maintenance browser UI started separately authenticated managed Setup after a normal close; 1.2.8 receipt and profile retained, 1.3.1d verified, default-off, no automatic import.",flush=True)
finally:
    if p.poll() is None:
        w=window(app)
        if w and w[1].pid==p.pid:
            close(w)
    server.shutdown()
