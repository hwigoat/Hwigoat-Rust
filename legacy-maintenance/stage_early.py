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
    edit(output/"return.go",
         "} else if v != stockID && v != compatible125d && v != canonical125d {",
         "} else if v != stockID && v != compatible125d && v != canonical125d && !verifiedEarlyStockIdentity(root, v) {")
    shutil.copyfile(HERE/"early_cohorts_windows.go.txt", output/"early_cohorts_windows.go")
    print("Staged opt-in isolated early eligibility. Existing pending/self signature and close checks unchanged.")

if __name__ == "__main__":
    main()
