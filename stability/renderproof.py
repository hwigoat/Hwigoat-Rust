"""Observe only this runner's own clean, normal browser process tree.
Never store or print command lines, URLs or user data.
"""
from webproof import g, win, tree, tmp, save, time
import psutil

def classify(pid):
    args=psutil.Process(pid).cmdline()
    disabled=[s.split('=',1)[1].split(',') for s in args if s.startswith('--disable-features=')]
    return dict(extension='--extension-process' in args,
                pdf='--pdf-renderer' in args,
                spare_suppressed=any('SpareRendererForSitePerProcess' in line for line in disabled),
                client=next((int(a.split('=')[1]) for a in args if a.startswith('--renderer-client-id=') and a.split('=')[1].isdigit()),None))

def evidence():
    # Cross-site only via normal user navigation. No command-line override or
    # mutation of Chromium process limits, sandbox settings or memory flags.
    g.video.PAGE=b"""<!doctype html><title>Renderer lifetime</title><h1>Loaded</h1>
    <script>fetch(location.pathname+'/sample',{method:'POST',body:'{"loaded":true}'})</script>"""
    with g.video.serve(b'','vp9') as (url,q), g.running(tmp/'lifetime') as (g.app,g.h):
        time.sleep(2)
        tree('clean-start',classify)
        time.sleep(12)
        tree('after-idle',classify)
        win.navigate(g.h,url)
        assert q.get(timeout=18)['loaded']
        time.sleep(3)
        tree('one-page',classify)
        win.ctrl(g.h,0x54)
        time.sleep(1)
        tree('second-empty-tab',classify)
        # Ctrl+1 selects the first tab. Leave the new tab alive while
        # closing the first so the browser itself stays open.
        win.ctrl(g.h,0x31);time.sleep(1)
        win.ctrl(g.h,0x57);time.sleep(3)
        tree('after-close',classify)
        time.sleep(32)
        tree('after-35s',classify)
        save('completed',clean_profile=True)
evidence()
