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

def stock_shortcuts():
    # Inspect the actual links emitted by the pinned historical Setup. The
    # test never fabricates, prepoints, or overwrites one of those links.
    script=r"""
$ErrorActionPreference='Stop'
$ws=New-Object -ComObject WScript.Shell
$links=@(foreach($folder in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs')) | Select-Object -Unique) {
  if (!$folder) {continue}
  $p=Join-Path $folder 'Hwigoat Rust.lnk'
  if (![IO.File]::Exists($p)) {continue}
  $s=$ws.CreateShortcut($p)
  [PSCustomObject]@{path=$p;target=$s.TargetPath;args=$s.Arguments;working=$s.WorkingDirectory}
})
ConvertTo-Json -InputObject $links -Compress
"""
    return json.loads(sp.check_output(
        ["powershell.exe","-NoProfile","-NonInteractive","-Command",script],
        timeout=20,creationflags=sp.CREATE_NO_WINDOW))

links=stock_shortcuts()
original=[item for item in links if Path(item["target"]).resolve()==app and
          not item["args"] and Path(item["working"]).resolve()==app.parent]
assert original,"No untouched standard shortcut targeted the installed browser"
print("Verified untouched stock shortcut target and empty launch arguments",flush=True)
link=Path(original[0]["path"])
if os.environ.get("MAINTENANCE_FIXED_ENTRY_DIGEST") and (
        len(original)>1 or os.environ.get("MAINTENANCE_FLEET_NATIVE")!="1"):
    # In the disposable runner, make the second genuine historical shortcut
    # resemble a user-customized link. The migration must preserve that link.
    assert len(original)>1, "The negative ownership test needs separate Desktop and Programs links"
    untouched=original[0]
    altered=Path(original[1]["path"])
    command=r'''
$ErrorActionPreference='Stop'
$l=(New-Object -ComObject WScript.Shell).CreateShortcut($env:HWIGOAT_TEST_SECOND_LINK)
$l.Arguments='--owner-specific-fixture'
$l.Save()
'''
    sp.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",command],
           env=dict(os.environ,HWIGOAT_TEST_SECOND_LINK=str(altered)),check=True,timeout=20,
           creationflags=sp.CREATE_NO_WINDOW)
    links=stock_shortcuts()
    original=[item for item in links if Path(item["target"]).resolve()==app and
              not item["args"] and Path(item["working"]).resolve()==app.parent]
    assert untouched in original and any(item["path"]==str(altered) and
           item["args"]=="--owner-specific-fixture" for item in links)
old_win=None
managed_win=None
os.environ["HWIGOAT_PB_UI_PROBE"]="1"
try:
    os.startfile(str(link))
    old_win=get(app)
    until(lambda:any(path=="/legacy-window" for path,ua in hits),"real old WebView2 content")
    assert stock_shortcuts()==links, "Original links changed before confirmation"
    until(lambda:control(old_win[0],"확인하고 1.3.1d 설치",False),"one-time native maintenance invitation",45)
    assert not (local/"HwigoatTheNextUpdater").exists(), "The notice silently installed Next"
    control(old_win[0],"확인하고 1.3.1d 설치")
    assert old_win[1].wait(55) in (0,None),"old browser did not close normally after confirmation"
    old_win=None
    preserved=session.read_bytes()
    archive=until(lambda:next(iter(root.glob(".managed-setup-*/Hwigoat-Next-Setup.exe")),None),"authenticated successor launched exact embedded setup",65)
    dialog(archive,"휘고트 브라우저 설치",7)
    marker_path=root/"next-managed-result.txt"
    until(lambda:marker_path.is_file() and marker_path.read_text().strip()=="setup complete","verified separate managed Setup completion",100)
    updater=local/"HwigoatTheNextUpdater"
    helpers=list(updater.glob("launcher/*/Hwigoat-Next.exe"))
    assert len(helpers)==1
    worker=helpers[0]
    entry_digest=os.environ.get("MAINTENANCE_FIXED_ENTRY_DIGEST")
    worker_digest=os.environ.get("MAINTENANCE_FIXED_WORKER_DIGEST")
    assert bool(entry_digest)==bool(worker_digest)
    if entry_digest:
        helper=updater/"entry"/"Hwigoat-Next.exe"
        assert digest(helper)==entry_digest and digest(worker)==worker_digest
        assert worker.parent.name==worker_digest
    else:
        helper=worker
        assert not (updater/"entry").exists()
    assert sp.check_output([str(helper),"--status"],timeout=15).strip()==b"1.3.1d"
    assert sp.check_output([str(worker),"--auto-updates"],timeout=15).strip()==b"Automatic updates: off"
    assert receipt==(root/"installed-version.txt").read_bytes()
    assert app_hash==digest(app) and agent_hash==digest(agent)
    assert session.read_bytes()==preserved and marker in json.loads(preserved)["bookmarks"]
    assert not (local/"HwigoatTheNext131WebView2"/"session.json").exists()
    assert (root/"next-shortcut-result.txt").read_text().strip()=="ready"
    changed={item["path"]:item for item in stock_shortcuts()}
    assert changed[str(link)]["args"]=="--launch"
    assert Path(changed[str(link)]["target"]).resolve()==helper.resolve()
    assert Path(changed[str(link)]["working"]).resolve()==helper.parent.resolve()
    for item in links:
        if item not in original:
            assert changed[item["path"]]==item,"A shortcut that did not match legacy ownership was changed"
    # Start the same original .lnk via Windows again, not the helper EXE.
    os.environ.pop("HWIGOAT_PB_UI_PROBE",None)
    os.startfile(str(link))
    def visible_managed():
        for proc in psutil.process_iter(["exe","name"]):
            exe=proc.info["exe"]
            if exe and (proc.info["name"] or "").lower()=="hwigoat-rust.exe":
                path=Path(exe).resolve()
                if path.is_relative_to(updater):
                    w=window(path)
                    if w: return w
        return None
    managed_win=until(visible_managed,"same original shortcut opens managed 1.3.1d",75)
    assert not processes(app), "Original icon launched the legacy browser again"
    close(managed_win)
    managed_win=None
    assert session.read_bytes()==preserved and app_hash==digest(app) and agent_hash==digest(agent)
    print("PASS: inspected the unchanged historical shortcut before choice; opened signed Next 1.3.1d using that same icon after commit, no legacy profile or executable changes.",flush=True)
    recovery_state()
    print("LOCAL RECOVERY STATE PRESERVED:",recovery_case,flush=True)
    print("PASS: real legacy maintenance browser UI started separately authenticated managed Setup after a normal close; 1.2.8 receipt and profile retained, 1.3.1d verified, default-off, no automatic import.",flush=True)
finally:
    if old_win and old_win[1].is_running(): close(old_win)
    if managed_win and managed_win[1].is_running(): close(managed_win)
    os.environ.pop("HWIGOAT_PB_UI_PROBE",None)
    server.shutdown()
