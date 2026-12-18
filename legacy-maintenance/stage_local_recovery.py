"""Stage a legacy successor with local-only stock recovery (never sign or publish)."""
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE=Path(__file__).resolve().parent


def edit(file, old, new):
    s=file.read_text(encoding="utf-8")
    if s.count(old)!=1: raise RuntimeError(f"unexpected patched source in {file.name}: {old!r}")
    file.write_text(s.replace(old,new),encoding="utf-8")


def project(stock_dir,work_dir,package_dir,expected_sha):
    subprocess.run([sys.executable,str(HERE/"stage.py"),stock_dir,work_dir,package_dir,expected_sha],check=True)
    work=Path(work_dir).resolve()
    back=work/"return.go"
    s=back.read_text(encoding="utf-8")
    s,n=re.subn(r'(?s)// The fixed, already published.*?(?=const shippedSetup)',"",s)
    if n!=1: raise RuntimeError("historic embedded recovery declaration not found")
    s,n=re.subn(r'(?s)// The stable receipt remains.*?(?=// Only the original protocol)',"",s)
    if n!=1: raise RuntimeError("historic recovery transaction not found")
    s=s.replace('\n\t_ "embed"',"")
    s=s.replace('stockHash != shippedExe || hashBytes(stockBrowser) != shippedExe || hashBytes(stockAgent) != shippedSetup','stockHash != shippedExe')
    if "stockAgent" in s or "stockBrowser" in s or "//go:embed" in s:
        raise RuntimeError("historic recovery PE references survived")
    back.write_text(s,encoding="utf-8")
    choice=work/"choice.go"
    s=choice.read_text(encoding="utf-8")
    # In this successor no new historical CEF distribution or startup path is
    # available. Already installed original legacy channels remain untouched.
    a=s.index('\tcase "--open-next":',s.index("func runChoice"))
    b=s.index('\n\t}\n\treturn false\n}',a)
    s=s[:a]+'\tcase "--open-next", "--optin-next":\n\t\tos.Exit(2)\n\t\treturn true'+s[b:]
    a=s.index("func restoreStock(")
    b=s.index("func convert(",a)
    s=s[:a]+'func restoreStock(root, exe string) error { return errLocalStockUnavailable }\n'+s[b:]
    if "stockAgent" in s or "stockBrowser" in s:
        raise RuntimeError("historic stock PE fallback still referenced")
    choice.write_text(s,encoding="utf-8")
    installer=work/"setup.go"
    edit(installer, '\tpaths := installTargets(base)', '\tpaths := installTargets(base)\n'+
        '\tif len(paths)==1 {\n'+
        '\t\tkept, recoveryErr := retainExistingStock(root,paths[0],stockPins())\n'+
        '\t\tif recoveryErr != nil || !kept { logf("Existing verified local recovery not available; no historical bytes imported from outside this installation.") }\n'+
        '\t}')
    edit(installer, 'if err=registerReturn(root);err!=nil{return err}',
        'if _, localErr := loadLocalStock(root,stockPins()); localErr == nil {\n'
        '\t\t\tif err=registerReturn(root);err!=nil{logf("Verified local recovery retained; optional shortcut could not be created.")}\n'
        '\t\t}')
    ready=work/"ready_windows.go"
    edit(ready,'{{"휘고트 1.2.6 복귀", "--return-stable"}, {"휘고트 베타 선택", "--choose-again"}}',
        '{{"휘고트 로컬 1.2.6 복구", "--return-stable"}, {"휘고트 관리판 다시 열기", "--choose-again"}}')
    for p in work.glob("*.go"):
        if "//go:embed christmas" in p.read_text(encoding="utf-8"):
            raise RuntimeError("historical executable embedding is forbidden")
    shutil.copyfile(HERE/"local_recovery.go.txt", work/"local_recovery.go")


if __name__=="__main__":
    if len(sys.argv)!=5:
        raise SystemExit("stage_local_recovery.py EXACT_STOCK_CHECKOUT NEW_OUTPUT_DIR AUDITED_NEXT_PACKAGE EXPECTED_SETUP_SHA256")
    project(*sys.argv[1:])
