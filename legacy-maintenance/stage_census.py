"""Isolated exact early-cohort candidate. Doesn't sign, publish or modify feeds."""
from pathlib import Path
import shutil
import sys

from stage_local_recovery import HERE, edit, project

def main():
    if len(sys.argv) != 5:
        raise SystemExit("stage_early.py STOCK_STAGE WORK NEXT_PACKAGE FIRST_PARTY_SETUP_SHA256")
    stock, work, package = (str(Path(x).resolve()) for x in sys.argv[1:4])
    project(stock, work, package, sys.argv[4])
    output = Path(work)
    back = output/"return.go"
    source = back.read_text(encoding="utf-8")
    start = source.index('func verifiedDelivery(root string) bool {')
    left = source.index('\n\tv := recordedVersion(root)', start)
    right = source.index('\n\tkey, e := trustedKey()', left)
    source = source[:left] + ('\n\tv := recordedVersion(root)\n\tif !verifiedEarlyStockIdentity(root, v) {'
                              '\n\t\treturn false\n\t}') + source[right:]
    back.write_text(source, encoding="utf-8")
    shutil.copyfile(HERE/"early_cohorts_windows.go.txt", output/"early_cohorts_windows.go")
    print("Staged opt-in isolated early eligibility. Existing pending/self signature and close checks unchanged.")

if __name__ == "__main__":
    main()
