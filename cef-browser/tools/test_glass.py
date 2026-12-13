"""Offline browser-level test. Uses the built shell and actual transport.
Route all requests to an in-memory command/picker fixture, never a web server.
Set GLASS_CHROMIUM to an installed Playwright-compatible Chromium if necessary.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from glass_preview import ROOT, SRC, chrome, factories, mock
from playwright.sync_api import sync_playwright

BASE = "https://hwigoat.localhost"


def run(process=None):
    def worker(m):
        process.stdin.write(json.dumps(m) + "\n")
        process.stdin.flush()
        raw = process.stdout.readline().strip()
        assert raw, "Rust fixture exited"
        return raw

    doc = chrome()
    assert "function createGlass" not in doc and "createFilePanel" not in doc
    assert (
        "backdrop-filter:blur(24px)" not in "".join(doc.split())
        and "data:image/webp" not in doc
    )
    theme, panel = factories(False).split("function makePanel")
    metrics = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("GLASS_CHROMIUM"))
        page = browser.new_page(
            viewport={"width": 1440, "height": 900},
            locale="ko-KR",
            reduced_motion="reduce",
        )
        page.set_default_timeout(6000)
        log = []
        errors = []
        images = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "console", lambda e: errors.append(e.text) if e.type == "error" else None
        )

        def route(r):
            url = r.request.url
            if url == BASE + "/chrome":
                r.fulfill(content_type="text/html; charset=utf-8", body=doc)
            elif url == BASE + "/fjord.webp":
                images.append(url)
                r.fulfill(
                    content_type="image/webp", body=(SRC / "fjord.webp").read_bytes()
                )
            elif url.startswith(BASE + "/command?"):
                m = json.loads(parse_qs(urlsplit(url).query)["message"][0])
                log.append(m)
                if m["action"] == "future_glass" and not js("!!window.hwGlass"):
                    js("void (window.makeTheme=" + theme + ")")
                if m["action"] == "files_open":
                    js("void (window.makePanel=function makePanel" + panel + ")")
                if process and (
                    m["action"].startswith("files_") or m["action"] == "private"
                ):
                    # Match CEF's JSON delivery without transferring 50k rows
                    # through a second Python JSON encoder.
                    raw = worker(m)
                    if raw != "null":
                        js("void window.hwGlass?.files?.receive(..." + raw + ")")
                    else:
                        page.evaluate("m=>window.demoCommand(m)", m)
                else:
                    page.evaluate("m=>window.demoCommand(m)", m)
                r.fulfill(body="OK")
            else:
                errors.append(url)
                r.abort()

        page.route("**/*", route)
        page.add_init_script(mock())
        page.add_init_script("""(()=>{
          window.marks={};
          const generation={};
          const watch=(key,done,start=performance.now())=>{
            const current=generation[key]=1+(generation[key]||0);
            const check=()=>{if(current!==generation[key])return;if(done())marks[key]=performance.now()-start;else requestAnimationFrame(check)};
            requestAnimationFrame(check);
          };
          watch('initial',()=>!!document.querySelector('#cefPreviewHome:not([hidden])'),0);
          addEventListener('click',e=>{
            if(e.target.closest('#glassToggle')){
              const was=!!window.hwGlass;
              watch(was?'off':'on',()=>!!window.hwGlass!==was);
            }
            if(e.target.closest('[data-fg=folder]'))watch('open',()=>!!document.querySelector('#fgFiles'));
            if(e.target.closest('#filesPick'))watch('first',()=>!!document.querySelector('.fl-row'));
            if(e.target.closest('.fl-row')?.textContent.includes('50,000')){
              const ready=()=>document.querySelector('#filesLabel')?.textContent.includes('50,000');
              watch('large_first',()=>ready()&&document.querySelector('.fl-row bdi')?.textContent.includes('여행 기록'));
              watch('large_done',()=>ready()&&document.querySelector('.fl-foot span')?.textContent==='50,000개 항목');
            }
          },true);
          addEventListener('input',e=>{
            if(e.target.id==='filesQuery'&&e.target.value){
              const q=e.target.value;
              watch('search',()=>document.querySelector('.fl-row bdi')?.textContent.includes(q)&&document.querySelector('.fl-foot span')?.textContent==='검색 결과 1개');
            }
          },true);
        })()""")
        js = page.evaluate
        click = page.click
        press = page.keyboard.press

        def wait(condition, timeout=6000):
            # Evaluate through the isolated test driver, keeping the UI CSP intact.
            until = time.monotonic() + timeout / 1000
            while not js(condition):
                assert time.monotonic() < until, (
                    condition,
                    errors,
                    log[-3:],
                    page.locator("body").inner_text()[:450],
                )
                page.wait_for_timeout(12)

        page.goto(BASE + "/chrome#default")
        wait("window.__hwigoatReadyAck && marks.initial")
        assert not images and not js(
            '!!window.hwGlass||!!document.querySelector("#fgHome,#glassStyle,#filesStyle")'
        )
        metrics["startup_ms"] = js("marks.initial")
        click("[data-a=panel]")
        page.wait_for_selector("#glassToggle")
        assert not images
        for i in range(7):
            for key in ("on", "off"):
                js("delete marks." + key)
                click("#glassToggle")
                wait("marks." + key)
                metrics.setdefault("toggle_" + key + "_ms", []).append(
                    js("marks." + key)
                )
        assert not js('!!document.querySelector("#fgHome,#glassStyle")')
        assert not images
        click("#glassToggle")
        wait("!!window.hwGlass")
        click("[data-a=panel_close]")
        page.wait_for_selector("#fgHome")
        page.wait_for_timeout(180)
        assert js(
            "getComputedStyle(document.querySelector('.fg-scene')).backgroundImage.includes('/fjord.webp')"
        )
        assert images and not js("!!window.hwGlass.files")
        assert js("document.getAnimations().length") == 0
        # Compare actual text with the lightest tab background gradient
        # endpoint, and the address placeholder with the field background.
        metrics["contrast"] = js(r"""(()=>{
          const rgb=x=>x.match(/\d+/g).slice(0,3).map(Number);
          const lum=a=>a.map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4)
             .reduce((v,x,i)=>v+x*[.2126,.7152,.0722][i],0);
          const ratio=(a,b)=>+( (lum(rgb(a))+.05)/(lum(rgb(b))+.05) ).toFixed(2);
          const css=(s,p)=>getComputedStyle(document.querySelector(s),p);
          return [ratio(css('.tab.active .name').color,css('.tab.active').backgroundImage),
            ratio(css('#address','::placeholder').color,css('#nav').backgroundColor)];
        })()""")
        assert min(metrics["contrast"]) >= 4.5
        assert js(
            "getComputedStyle(document.querySelector('.fg-center form')).backdropFilter.includes('blur')"
        )
        js("hwGlass.idle(true)")
        assert (
            js(
                "getComputedStyle(document.querySelector('.fg-center form')).backdropFilter"
            )
            == "none"
        )
        js("hwGlass.idle(false)")
        assert not any(x["action"].startswith("files_") for x in log)
        click("[data-fg=folder]")
        page.wait_for_selector("#filesPick")
        assert not any(x["action"] == "files_pick" for x in log)
        assert not js('document.querySelectorAll(".fl-row").length')
        click("#filesPick")
        wait("marks.first")
        assert js('document.querySelectorAll(".fl-row").length') == 13
        assert not js("document.getElementById('filesList').querySelector('img')")
        assert page.is_disabled("#filesUp")
        press("Enter")
        wait("document.querySelector('#filesLabel').textContent==='기획 문서'")
        press("Alt+ArrowLeft")
        page.wait_for_selector("text=디자인 자료")
        click('[data-by="3"]')
        wait("document.querySelector('.fl-file bdi')?.textContent==='공간 설계도.pdf'")
        click('[data-by="3"]')
        wait("document.querySelector('.fl-file bdi')?.textContent==='풍경 영상.mp4'")
        click('[data-by="1"]')
        click("text=보관함 50,000")
        wait("marks.large_first")
        js("hwGlass.idle(true)")
        page.wait_for_timeout(150)
        count = len(log)
        page.wait_for_timeout(140)
        assert count == len(log)
        js("hwGlass.idle(false)")
        click("#filesStop")
        wait("document.querySelector('.fl-foot span').textContent.includes('중지')")
        n = js("document.querySelector('.fl-foot span').textContent")
        page.wait_for_timeout(80)
        assert js("document.querySelector('.fl-foot span').textContent") == n
        press("Alt+ArrowLeft")
        page.wait_for_selector("text=디자인 자료")
        js("delete marks.large_first;delete marks.large_done")
        click("text=보관함 50,000")
        wait("marks.large_done", timeout=25000)
        metrics.update(
            js(
                "({panel_ms:marks.open,first_ms:marks.first,large_first_ms:marks.large_first,large_done_ms:marks.large_done})"
            )
        )
        metrics["mounted_rows"] = js("document.querySelectorAll('.fl-row').length")
        assert metrics["mounted_rows"] <= 30
        press("End")
        wait(
            "document.querySelector('.fl-row[aria-selected=true] bdi')?.textContent==='여행 기록 50000.jpg'"
        )
        press("Home")
        for i in range(7):
            press("Control+f")
            js("delete marks.search")
            page.fill("#filesQuery", f"여행 기록 {40001 + i}")
            wait("marks.search")
            metrics.setdefault("search_ms", []).append(js("marks.search"))
            assert js("document.querySelectorAll('.fl-row').length") == 1
        assert not any("여행 기록" in x["value"] for x in log)
        press("Escape")
        wait("document.querySelector('.fl-foot span').textContent==='50,000개 항목'")
        page.set_viewport_size({"width": 740, "height": 540})
        assert js(
            "document.querySelector('#fgFiles').scrollWidth<=document.querySelector('#fgFiles').clientWidth"
        )
        js("hwGlass.idle(true)")
        assert (
            js("getComputedStyle(document.querySelector('#fgFiles')).backdropFilter")
            == "none"
        )
        js("hwGlass.idle(false)")
        press("Escape")
        wait("!document.querySelector('#filesStyle,#fgFiles')")
        click("[data-fg=folder]")
        click("#filesPick")
        page.wait_for_selector("text=디자인 자료")
        click("#privateButton")
        wait(
            "document.querySelector('#fgHome').hidden&&!document.querySelector('#fgFiles')"
        )
        assert not js("document.body.innerText.includes('디자인 자료')")
        click("#tabs .tab:first-child .select")
        page.wait_for_selector("[data-fg=folder]")
        assert not js("!!window.hwGlass.files")
        click("[data-fg=download]")
        page.wait_for_selector("#panel")
        press("Escape")
        page.fill(".fg-center input", "휘고트")
        press("Enter")
        wait("document.getElementById('notice').textContent.length>0")
        assert any(m["action"] == "navigate" and m["value"] == "휘고트" for m in log)
        click("[data-fg=settings]")
        click("#glassToggle")
        wait("!window.hwGlass")
        press("Escape")
        page.wait_for_selector("#cefPreviewHome:not([hidden])")
        assert not js(
            '!!document.querySelector("#fgHome,#fgFiles,#glassStyle,#filesStyle")'
        )
        assert not errors, errors
        print(
            json.dumps(
                {"browser": browser.version, "rust_worker": bool(process), **metrics},
                ensure_ascii=False,
                indent=2,
            )
        )
        browser.close()


def real_folder():
    # Use a temporary manifest and a copy of the project lock for offline runs.
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        manifest = d / "Cargo.toml"
        fixture = (ROOT / "tools/glass_fixture.rs").as_posix()
        manifest.write_text(
            '[package]\nname="glass-fixture"\nedition="2024"\nversion="0.1.0"\n'
            '[dependencies]\nserde_json="1"\n[[bin]]\nname="glass-fixture"\npath='
            + json.dumps(fixture, ensure_ascii=False)
            + "\n",
            encoding="utf8",
        )
        shutil.copyfile(ROOT / "Cargo.lock", d / "Cargo.lock")
        cargo = [
            "cargo",
            "build",
            "--offline",
            "--release",
            "--manifest-path",
            str(manifest),
            "--message-format=json",
        ]
        output = subprocess.run(
            cargo, check=True, stdout=subprocess.PIPE, text=True
        ).stdout
        exe = next(
            m["executable"]
            for m in map(json.loads, output.splitlines())
            if m.get("executable")
        )
        root = d / "샘플 폴더"
        root.mkdir()
        for name in [
            "기획 문서",
            "디자인 자료",
            "보관함 50,000",
            "여행 사진",
            "프로젝트",
        ]:
            (root / name).mkdir()
        special = "메모.txt" if os.name == "nt" else "<img src=x onerror=alert(1)>.txt"
        for i, name in enumerate(
            [
                "공간 설계도.pdf",
                "데스크톱 시안.png",
                "바다의 노래.flac",
                "배경 이미지.webp",
                "새 탭 디자인.fig",
                "일정표.xlsx",
                special,
                "풍경 영상.mp4",
            ]
        ):
            (root / name).write_bytes(b"x" * (i + 1))
        (root / "기획 문서" / "비공개.txt").touch()
        for i in range(50000):
            (root / "보관함 50,000" / f"여행 기록 {50000 - i:05}.jpg").touch()
        with subprocess.Popen(
            [exe, root],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf8",
        ) as proc:
            try:
                run(proc)
            finally:
                proc.stdin.close()
        assert proc.returncode == 0


if __name__ == "__main__":
    if "--real" in sys.argv:
        real_folder()
    else:
        run()
