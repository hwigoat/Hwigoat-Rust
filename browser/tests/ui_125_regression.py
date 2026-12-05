"""Test browser chrome in Chromium with mocked Rust IPC (not WebView2)."""
from pathlib import Path
import os, shutil
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=shutil.which('chromium') or None, args=['--no-sandbox'])
    page = browser.new_page(viewport={'width': 1280, 'height': 820})
    errors=[]
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.evaluate('window.messages=[];window.telemetry=[];window.ipc={postMessage:s=>{const m=JSON.parse(s);(["tab_geometry","drag_hover","drag_cancel","suggest_query","suggest_height","panel_section"].includes(m.action)?telemetry:messages).push(m)}};window.__hwigoatReadyAck=true;')
    page.set_content((Path(__file__).resolve().parents[1]/'src/ui.html').read_text(encoding='utf-8'))
    state = dict(tabs=[dict(id=1,title='NAVER',url='https://www.naver.com/',private=False,sleep=False,low=False),dict(id=2,title='Example',url='https://example.com/',private=False,sleep=False,low=True)],active=1,url='https://www.naver.com/',bookmarks=[],history=[],shortcuts=[],memory_saver=True,auto_release=False,engine_groups=1,loaded=2,low_count=1,light=False,notice='',panel=False)
    def render(**changes):
        state.update(changes)
        page.evaluate('s=>window.renderState(s)', state)
    def section(id):
        page.evaluate('id=>window.focusSection(id)',id)
    render()
    assert page.locator('body').evaluate("e=>getComputedStyle(e).backgroundColor")=='rgb(0, 0, 0)'
    assert not page.locator('#quick').is_visible()
    assert page.locator('.toolbar').bounding_box()['y'] + page.locator('.toolbar').bounding_box()['height'] == 88
    assert page.locator('#tabs .tab').count()==2
    assert page.locator('#windowControls').is_visible()
    assert page.locator('#feedbackButton').count()==0
    page.locator('#videoEngineButton').click()
    assert page.evaluate("messages.at(-1).action")=='open_video_engine'
    render(download_preview=True,native_drawer=True,downloads=[])
    assert not page.locator('.toolbar').is_visible()
    assert page.locator('#downloadPreview').is_visible()
    render(download_preview=False,native_drawer=False)
    # Real browser mouse gestures, mocked native IPC. A click must not start a drag.
    page.evaluate('messages.length=0')
    page.locator('#dragArea').click()
    assert page.evaluate('messages.length')==0
    page.locator('#dragArea').dblclick()
    assert page.evaluate('messages.map(m=>m.action)')==['window_maximize']
    render(maximized=True)
    page.evaluate('messages.length=0')
    page.locator('#dragArea').dblclick()
    assert page.evaluate('messages.map(m=>m.action)')==['window_maximize']
    render(maximized=False)
    page.evaluate('messages.length=0')
    b=page.locator('#dragArea').bounding_box(); x=b['x']+b['width']/2;y=b['y']+b['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+2,y);assert page.evaluate('messages.length')==0
    page.mouse.move(x+12,y,steps=4);page.mouse.move(x+20,y);page.mouse.up()
    assert page.evaluate('messages.map(m=>m.action)')==['window_drag']
    page.evaluate('messages.length=0')
    page.locator('#tabs .select').first.click()
    assert page.evaluate('messages.map(m=>m.action)')==['select']
    page.locator('#dragArea').click(button='right')
    assert page.evaluate('messages.map(m=>m.action)')==['select']
    page.locator('#maximize').click()
    assert page.evaluate('messages.at(-1).action')=='window_maximize'
    render(maximized=True)
    assert page.locator('#maximize').get_attribute('aria-label')=='이전 크기로 복원'
    render(native_frame=True)
    assert not page.locator('#windowControls').is_visible()
    render(native_frame=False,maximized=False)
    assert page.locator('.strip .brand').count()==0
    assert page.locator('#tabs').bounding_box()['x']==8
    assert page.locator('#tabs .tab').first.bounding_box()['x']==8
    page.locator('[data-a=panel]').first.click()
    assert page.evaluate('messages.at(-1).action')=='panel'
    render(panel=True)
    assert page.locator('[data-page=appearance]').is_visible()
    page.locator('#settingsSearch').fill('업데이트')
    assert page.locator('[data-category=about]').is_visible()
    assert not page.locator('[data-category=keyboard]').is_visible()
    page.locator('#settingsSearch').press('Enter')
    assert page.locator('[data-page=about]').is_visible()
    assert page.evaluate("telemetry.filter(m=>m.action==='panel_section').at(-1).value")=='about'
    page.locator('#settingsSearch').fill('')
    page.locator('[data-a=update_status]').click()
    assert page.evaluate('messages.at(-1).action')=='update_status'
    page.locator('#updateToggle').click()
    assert page.evaluate('messages.at(-1).action')=='auto_update'
    render(auto_update=False)
    assert page.locator('#updateToggle').get_attribute('aria-pressed')=='false'
    page.locator('[data-a=open_claude]').click()
    assert page.evaluate('messages.at(-1).action')=='open_claude'
    assert page.locator('.settings-head .emblem').is_visible()
    assert page.locator('#feedbackLink').input_value()=='https://discord.com/channels/1213126669385338920/1575778721946796062'
    diag=page.locator('#diagnostics').input_value()
    assert 'Hwigoat Rust 1.3.0 개발판' in diag and 'naver.com' not in diag
    page.locator('#copyDiagnostics').click()
    assert page.locator('#copyStatus').inner_text()
    section('performanceSection')
    page.locator('[data-mode=standard]').click()
    assert page.evaluate('messages.at(-1).value')=='standard'
    assert page.locator('[data-mode=aggressive]').count()==0
    page.locator('[data-mode=balanced]').click()
    assert page.evaluate('messages.at(-1).value')=='balanced'
    section('shortcutSection')
    page.locator('[data-a=add_shortcut]').click()
    assert page.evaluate('messages.at(-1).action')=='add_shortcut'
    page.locator('#shortcutTitle').fill('Example')
    page.locator('#shortcutUrl').fill('https://example.com/')
    page.locator('#shortcutForm button').click()
    assert page.evaluate('JSON.parse(messages.at(-1).value).title')=='Example'
    render(shortcuts=[dict(title='Example',url='https://example.com/')])
    assert page.locator('#quick').is_visible()
    assert page.locator('#quick button').count()==1
    assert page.locator('#quick').evaluate('e=>e.getBoundingClientRect().bottom+window.scrollY') == 118
    page.locator('#shortcutList .remove').click()
    assert page.evaluate('messages.at(-1).action')=='delete_shortcut'
    render(shortcuts=[])
    assert not page.locator('#quick').is_visible()
    section('performanceSection')
    assert '런타임 그룹 1개' in page.locator('#stats').inner_text()
    assert page.locator('#autoRelease').get_attribute('aria-checked')=='false'
    page.once('dialog',lambda d:d.accept())
    page.locator('#autoRelease').click()
    assert page.evaluate('messages.at(-1).action')=='auto_release'
    render(auto_release=True)
    assert page.locator('#autoRelease').get_attribute('aria-checked')=='true'
    page.locator('[data-a=engine_tasks]').click()
    assert page.evaluate('messages.at(-1).action')=='engine_tasks'
    page.locator('#memoryToggle').click()
    assert page.evaluate('messages.at(-1).action')=='memory_saver'
    render(memory_saver=False,low_count=0)
    assert page.locator('#memoryToggle').get_attribute('aria-checked')=='false'
    assert page.locator('#autoRelease').is_disabled()
    render(panel=False, light=True)
    assert page.locator('body').get_attribute('class')=='light'
    assert page.locator('body').evaluate("e=>getComputedStyle(e).backgroundColor")=="rgb(231, 231, 231)"
    # Initial click selects all; second click moves caret; state refresh preserves edits.
    address = page.locator('#address')
    address.evaluate('e=>e.blur()')
    render(url='https://www.naver.com/')
    address.click()
    assert address.evaluate('e=>[e.selectionStart,e.selectionEnd]') == [0,len(address.input_value())]
    address.click(position={'x':35,'y':10})
    assert address.evaluate('e=>e.selectionStart===e.selectionEnd')
    address.evaluate('e=>e.blur()')
    address.click()
    page.keyboard.type('example.com')
    assert address.input_value()=='example.com'
    render(notice='refresh while editing')
    assert address.input_value()=='example.com'
    page.keyboard.press('Control+l')
    assert address.evaluate('e=>[e.selectionStart,e.selectionEnd]') == [0,len(address.input_value())]
    # Settings back and incognito controls use explicit, non-toggle commands.
    render(panel=True)
    page.locator('[data-a=back]').click()
    assert page.evaluate('messages.at(-1).action')=='back'
    page.locator('[data-a=panel_close]').click()
    assert page.evaluate('messages.at(-1).action')=='panel_close'
    page.keyboard.press('Alt+ArrowLeft')
    assert page.evaluate('messages.at(-1).action')=='panel_close'
    page.keyboard.press('Escape')
    assert page.evaluate('messages.at(-1).action')=='panel_close'
    render(panel=False)
    page.locator('#privateButton').click()
    assert page.evaluate('messages.at(-1).action')=='private'
    page.keyboard.press('Control+Shift+n')
    assert page.evaluate('messages.at(-1).action')=='private'
    regular_tabs=state['tabs']
    render(tabs=[dict(id=7,title='Private',url='https://example.org/',private=True,sleep=False,low=False)],active=7,private_active=True)
    assert page.locator('#privateBadge').is_visible()
    assert page.locator('#tabs .private-tab').count()==1
    page.locator('#tabs .close').click()
    assert page.evaluate('messages.at(-1).action')=='close' and page.evaluate('messages.at(-1).id')==7
    render(tabs=regular_tabs,active=1,private_active=False,url='https://www.naver.com/')
    assert not page.locator('#privateBadge').is_visible()
    render(panel=True,update_status='Update 1.3.0 ready')
    section('updateSection')
    assert page.locator('#updateState').inner_text()=='Update 1.3.0 ready'
    progress=page.locator('#upgradeProgress')
    transfer=page.locator('#upgradeTransfer')
    current=dict(phase='downloading',version='1.3.1',message='',request='1-2')
    render(auto_update=True,upgrade=current)
    assert progress.is_visible() and progress.get_attribute('value') is None
    assert not transfer.is_visible()
    render(upgrade=dict(current,received=0,total=256*1024**2))
    assert progress.get_attribute('value')=='0'
    render(upgrade=dict(current,received=64*1024**2,total=256*1024**2))
    assert progress.get_attribute('value')=='25'
    assert progress.get_attribute('aria-label')=='브라우저 업데이트 다운로드 진행률'
    assert transfer.inner_text()=='64 MB / 256 MB · 25%'
    assert not page.locator('#upgradeCenterActions').is_visible()
    render(upgrade=dict(current,received=3,total=1))
    assert progress.get_attribute('value') is None and not transfer.is_visible()
    render(upgrade=dict(current,received=None,total=1))
    assert progress.get_attribute('value') is None and not transfer.is_visible()
    render(upgrade=dict(current,phase='verifying',received=1,total=1))
    assert not progress.is_visible() and '검증 중' in page.locator('#upgradePhase').inner_text()
    render(upgrade=dict(current,phase='error',message='<strong>not markup</strong>'))
    assert '업데이트하지 못했습니다' in page.locator('#upgradePhase').inner_text()
    assert not page.locator('#upgradeCenterActions').is_visible()
    render(panel=False,download_preview=True,native_drawer=True,upgrade=dict(current,received=1,total=2))
    assert page.locator('#recentUpdate').is_visible()
    assert page.locator('#recentUpdateProgress').get_attribute('value')=='50'
    assert not page.locator('#upgradeBanner').is_visible()
    page.locator('#recentUpdate [data-a=open_update_center]').click()
    assert page.evaluate('messages.at(-1).action')=='open_update_center'
    render(download_preview=False,native_drawer=False,panel=True,panel_page='about')
    assert page.locator('#upgradeProgress').is_visible()
    assert not page.locator('#recentUpdate').is_visible()
    render(cef_update_preview=True,upgrade=dict(current,phase='unavailable'))
    assert '자동 업데이트를 사용할 수 없습니다' in page.locator('#upgradePhase').inner_text()
    assert '다시 시작을 눌러야 전환' in page.locator('#upgradeDownloadNote').inner_text()
    assert not progress.is_visible()
    assert not page.locator('#upgradeCenterActions').is_visible()
    render(upgrade=dict(current,phase='error'))
    assert '개발판을 다시 열면 재확인' in page.locator('#upgradePhase').inner_text()
    render(auto_update=False,upgrade=dict(current,phase='ready'))
    assert '자동 업데이트 꺼짐' in page.locator('#upgradePhase').inner_text()
    assert not page.locator('#upgradeCenterActions').is_visible()
    render(panel=False,panel_page='appearance',update_status='',auto_update=True,upgrade=dict(phase='checking',version='',message='',request='1-2'),upgrade_banner=False)
    assert not page.locator('#upgradeBanner').is_visible()
    render(upgrade=dict(phase='ready',version='1.3.0',message='verified',request='1-2'),upgrade_banner=True)
    assert page.locator('#upgradeBanner').is_visible()
    assert page.locator('#upgradeBanner').bounding_box()['height']==76
    page.locator('#upgradeBanner [data-a=upgrade_later]').click()
    assert page.evaluate('messages.at(-1).action')=='upgrade_later'
    render(upgrade_banner=False)
    assert not page.locator('#upgradeBanner').is_visible()
    render(panel=True)
    section('updateSection')
    assert page.locator('#upgradeCenterActions').is_visible()
    assert page.locator('#upgradeCenterActions [data-a=upgrade_now]').inner_text()=='다시 시작'
    assert '기존 설치는 바뀌지 않습니다' in page.locator('#upgradeRestartNote').inner_text()
    page.locator('#upgradeCenterActions [data-a=upgrade_now]').click()
    assert page.evaluate('messages.at(-1).action')=='upgrade_now'
    render(auto_update=False)
    assert not page.locator('#upgradeCenterActions').is_visible()
    render(panel=False,auto_update=True,cef_update_preview=False,upgrade={},upgrade_banner=False)
    # New-window command must not open another tab in the same window.
    assert page.locator('#newWindowButton').is_visible()
    page.locator('#newWindowButton').click()
    assert page.evaluate('messages.at(-1).action')=='new_window'
    page.keyboard.press('Control+n')
    assert page.evaluate('messages.at(-1).action')=='new_window'
    page.keyboard.press('Control+Shift+n')
    assert page.evaluate('messages.at(-1).action')=='private'
    # Tear off a tab, without accidentally selecting or closing it.
    page.evaluate('messages.length=0')
    t=page.locator('#tabs .select').first
    b=t.bounding_box();x=b['x']+b['width']/2;y=b['y']+b['height']/2
    tab_id=page.locator('#tabs .tab').first.evaluate('e=>Number(e.dataset.tabId)')
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+2,y)
    assert page.evaluate('messages.length')==0
    page.mouse.move(x,y+65,steps=6)
    assert page.locator('#tabs .detach-ready').count()==1
    page.mouse.up()
    assert page.evaluate('messages.map(m=>m.action)')==['detach_tab']
    assert page.evaluate('messages.at(-1).id')==tab_id
    assert page.locator('#tabs .is-dragging').count()==0
    # Returning to the strip requests an in-window drop (native decides reorder/no-op).
    page.evaluate('messages.length=0')
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x,y+65,steps=5);page.mouse.move(x,y,steps=5);page.mouse.up()
    assert page.evaluate('messages.map(m=>m.action)')==['detach_tab']
    assert page.evaluate('messages.at(-1).value')=='inside'
    page.evaluate('messages.length=0')
    t.click()
    assert page.evaluate('messages.map(m=>m.action)')==['select']
    # Geometry telemetry and a native-requested docking indicator.
    g=page.evaluate("JSON.parse(telemetry.filter(m=>m.action==='tab_geometry').at(-1).value)")
    assert g['zones'] and g['tabs']
    assert max(z['bottom'] for z in g['zones']) >= 54
    assert min(z['top'] for z in g['zones']) <= 0
    assert g['zones'][-1]['append']
    assert g['zones'][-1]['right'] <= page.locator('#windowControls').bounding_box()['x']+1
    assert page.evaluate("telemetry.some(m=>m.action==='drag_hover')")
    page.evaluate('id=>window.showTabDropPreview(id)',g['tabs'][0]['id'])
    assert page.locator('#tabDropMarker').is_visible()
    assert page.locator('#tabDropHint').inner_text()=='여기에 탭 놓기'
    page.evaluate('window.clearTabDropPreview()')
    assert not page.locator('#tabDropMarker').is_visible()
    render(light=False)
    assert page.locator('.tab.active').evaluate('e=>getComputedStyle(e).backgroundColor')=='rgb(32, 32, 32)'
    render(light=True)
    assert page.locator('.tab.active').evaluate('e=>getComputedStyle(e).backgroundColor')=='rgb(255, 255, 255)'
    render(light=False)
    # In-strip drag ghost follows the cursor without changing real drop geometry.
    page.evaluate('messages.length=0;telemetry.length=0')
    t=page.locator('#tabs .select').first
    b=t.bounding_box();x=b['x']+b['width']/2;y=b['y']+b['height']/2
    real=page.locator('#tabs .tab').first.bounding_box()['x']
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+25,y,steps=5)
    ghost=page.locator('#tabDragGhost')
    ghost.wait_for(state='visible')
    page.wait_for_function("document.querySelector('#tabDragGhost').getBoundingClientRect().x>"+str(real+15))
    assert page.locator('#tabs .tab').first.bounding_box()['x']==real
    page.mouse.move(x+65,y,steps=5)
    page.wait_for_function("document.querySelector('#tabDragGhost').getBoundingClientRect().x>"+str(real+45))
    page.mouse.move(x+65,y+70,steps=5)
    assert not ghost.is_visible()
    page.mouse.move(x+65,y,steps=5)
    assert ghost.is_visible()
    page.keyboard.press('Escape');page.mouse.up()
    assert ghost.count()==0
    assert page.evaluate('messages.length')==0
    assert page.locator('#tabs .is-dragging').count()==0
    # Escape cancellation and native cleanup leave no stuck capture/marker.
    page.evaluate('messages.length=0;telemetry.length=0')
    t=page.locator('#tabs .select').first
    b=t.bounding_box();x=b['x']+b['width']/2;y=b['y']+b['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x,y+70,steps=8)
    page.mouse.move(x+30,y+78,steps=4)
    assert page.evaluate("telemetry.filter(m=>m.action==='drag_hover').length")==1
    page.keyboard.press('Escape');page.mouse.up()
    assert page.evaluate("telemetry.some(m=>m.action==='drag_cancel')")
    assert page.evaluate('messages.length')==0
    assert page.locator('#tabs .is-dragging').count()==0
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x,y+65,steps=6)
    page.evaluate('window.finishNativeTabDrag()');page.mouse.up()
    assert page.locator('#tabs .is-dragging').count()==0
    assert page.evaluate('messages.length')==0
    # Fullscreen UI command and F11 fallback; native events are tested by
    # Rust and require a Windows WebView2 runtime for end-to-end verification.
    render(panel=True,fullscreen=False)
    page.locator('#fullscreenButton').click()
    assert page.evaluate('messages.at(-1).action')=='fullscreen'
    page.keyboard.press('F11')
    assert page.evaluate('messages.at(-1).action')=='fullscreen'
    render(fullscreen=True)
    assert page.locator('#fullscreenButton').get_attribute('aria-pressed')=='true'
    assert page.locator('#fullscreenButton').inner_text()=='전체화면 종료 (F11)'
    render(panel=False,fullscreen=False)
    assert page.locator('#fullscreenButton').get_attribute('aria-pressed')=='false'
    # Release candidate shortcuts, tab search and bookmark state.
    render(panel=False,bookmarked=False)
    page.keyboard.press('Control+Tab')
    assert page.evaluate('messages.at(-1).action')=='next_tab'
    page.keyboard.press('Control+Shift+Tab')
    assert page.evaluate('messages.at(-1).action')=='previous_tab'
    page.keyboard.press('Control+2')
    assert page.evaluate('messages.at(-1).action')=='tab_number'
    assert page.evaluate('messages.at(-1).value')=='2'
    page.keyboard.press('Control+h')
    assert page.evaluate('messages.at(-1).action')=='open_history'
    page.keyboard.press('Control+Shift+o')
    assert page.evaluate('messages.at(-1).action')=='open_bookmarks'
    page.locator('#tabSearchButton').click()
    assert page.evaluate('messages.at(-1).action')=='open_tabs'
    render(panel=True)
    page.evaluate("window.focusSection('tabSearchSection')")
    page.locator('#tabSearch').fill('naver')
    assert page.locator('#tabSearchResults .entry').count()==1
    page.locator('#tabSearch').press('Enter')
    assert page.evaluate('messages.at(-1).action')=='select'
    page.locator('#tabSearch').fill('no matching tab 123')
    assert page.locator('#tabSearchResults .entry').count()==0
    page.locator('#tabSearch').fill('')
    assert page.locator('#tabSearchResults .entry').count()==len(state['tabs'])
    render(panel=False,bookmarked=True)
    assert page.locator('#bookmarkButton').get_attribute('aria-pressed')=='true'
    page.locator('#bookmarkButton').click()
    assert page.evaluate('messages.at(-1).action')=='bookmark'
    render(bookmarked=False,private_active=True)
    assert page.locator('#bookmarkButton').is_disabled()
    render(private_active=False)
    page.locator('#tabs .select').first.click(button='middle')
    assert page.evaluate('messages.at(-1).action')=='close'
    page.keyboard.press('F5')
    assert page.evaluate('messages.at(-1).action')=='reload'
    # Independent audio controls: sound state updates do not replace tab nodes.
    regular=[dict(t) for t in state['tabs']]
    a,b=[dict(t,muted=False,playing=True,audio_unsupported=False) for t in regular]
    render(panel=False,tabs=[a,b],active=a['id'])
    first=page.locator('#tabs .tab').first
    second=page.locator('#tabs .tab').nth(1)
    first_audio=first.locator('.audio-toggle');second_audio=second.locator('.audio-toggle')
    assert first_audio.get_attribute('data-audio')=='playing'
    assert second_audio.get_attribute('data-audio')=='playing'
    page.evaluate("window.audioTestNode=document.querySelectorAll('#tabs .audio-toggle')[1];messages.length=0")
    second_audio.click()
    assert page.evaluate('messages.map(m=>m.action)')==['mute_tab']
    assert page.evaluate('messages.at(-1).id')==b['id']
    b['muted']=True;render(tabs=[a,b])
    assert second_audio.get_attribute('aria-pressed')=='true'
    assert first_audio.get_attribute('aria-pressed')=='false'
    assert page.evaluate("window.audioTestNode===document.querySelectorAll('#tabs .audio-toggle')[1]")
    assert first.get_attribute('class').find('active')>=0
    b['playing']=False;render(tabs=[a,b])
    assert second_audio.get_attribute('data-audio')=='muted'
    second_audio.press('Enter')
    assert page.evaluate('messages.at(-1).action')=='mute_tab'
    b['muted']=False;render(tabs=[a,b])
    assert second_audio.get_attribute('data-audio')=='idle'
    render(panel=True);section('tabSearchSection');page.locator('#tabSearch').fill('')
    result=page.locator('#tabSearchResults .entry').nth(1).locator('.audio-toggle')
    result.click();assert page.evaluate('messages.at(-1).id')==b['id']
    assert page.evaluate('messages.at(-1).action')=='mute_tab'
    b['audio_unsupported']=True;render(tabs=[a,b])
    assert result.is_disabled() and second_audio.is_disabled()
    render(panel=False,tabs=regular,active=regular[0]['id'])
    # Preserve tab nodes, address selection and icon nodes during unrelated updates.
    page.evaluate("window.stableTab=document.querySelector('#tabs .tab');window.stableSite=document.querySelector('#siteIcon svg')")
    original_tabs=[dict(t) for t in state['tabs']]
    modified=[dict(t) for t in original_tabs];modified[0]['title']='Changed title'
    render(tabs=modified,notice='Status changed')
    assert page.evaluate("stableTab===document.querySelector('#tabs .tab') && stableSite===document.querySelector('#siteIcon svg')")
    render(tabs=original_tabs,notice='')
    # A busy tab title should not recreate other tabs, even in a long strip.
    many=[dict(id=100+i,title='Tab '+str(i),url='https://example.com/'+str(i),private=False,sleep=False,low=False) for i in range(20)]
    render(tabs=many,active=100,url=many[0]['url'])
    page.evaluate("window.stableNodes=Array.from(document.querySelectorAll('#tabs .tab'))")
    for i in range(8):
        many[8]['title']='Background '+str(i)
        render(tabs=many)
    assert page.evaluate("stableNodes.every((n,i)=>n===document.querySelectorAll('#tabs .tab')[i])")
    render(tabs=original_tabs,active=original_tabs[0]['id'],url=original_tabs[0]['url'])
    # Local address completion: mock a response from Rust and verify keyboard,
    # stale-response rejection, privacy scope and normal search fallback.
    render(panel=False,private_active=False)
    page.evaluate('messages.length=0;telemetry.length=0')
    address=page.locator('#address')
    address.fill('y')
    q=page.evaluate("telemetry.filter(m=>m.action==='suggest_query').at(-1)")
    payload=__import__('json').loads(q['value'])
    rows=[dict(url='https://www.youtube.com/',title='YouTube',completion='youtube.com')]
    page.evaluate('args=>window.renderSuggestions(...args)',[payload['seq'],state['active'],'y',rows])
    assert address.input_value()=='youtube.com'
    assert address.evaluate('e=>e.selectionStart')==1
    assert page.locator('#suggestions .suggestion').count()==1
    assert page.locator('#suggestions').is_visible()
    # A new query and a late response must not collapse/reopen the reserved drawer.
    page.evaluate('telemetry.length=0')
    address.fill('yo')
    assert page.locator('#suggestions').is_visible()
    assert page.locator('#suggestions').get_attribute('aria-busy')=='true'
    assert page.evaluate("telemetry.filter(m=>m.action==='suggest_height').length")==0
    q2=page.evaluate("telemetry.filter(m=>m.action==='suggest_query').at(-1)")
    seq2=__import__('json').loads(q2['value'])['seq']
    page.evaluate('args=>window.renderSuggestions(...args)',[payload['seq'],state['active'],'y',rows])
    assert address.input_value()=='yo'
    page.evaluate('args=>window.renderSuggestions(...args)',[seq2,state['active'],'yo',rows])
    assert page.evaluate("telemetry.filter(m=>m.action==='suggest_height').length")==0
    assert address.input_value()=='youtube.com'
    address.press('Enter')
    assert page.evaluate('messages.at(-1).value')=='https://www.youtube.com/'
    assert not page.locator('#suggestions').is_visible()
    address.fill('y');q=page.evaluate("telemetry.filter(m=>m.action==='suggest_query').at(-1)")
    old=__import__('json').loads(q['value'])
    address.fill('different')
    page.evaluate('args=>window.renderSuggestions(...args)',[old['seq'],state['active'],'y',rows])
    assert address.input_value()=='different' and not page.locator('#suggestions').is_visible()
    render(private_active=True)
    page.evaluate('telemetry.length=0')
    address.fill('y')
    assert page.evaluate("telemetry.filter(m=>m.action==='suggest_query').length")==0
    render(private_active=False)
    address.blur()
    page.locator('#downloadButton').click()
    assert page.evaluate('messages.at(-1).action')=='download_preview'
    page.keyboard.press('Control+j')
    assert page.evaluate('messages.at(-1).action')=='open_downloads'
    dl=[dict(id=11,name='sample.zip',received=512,total=1024,status='downloading',can_resume=False),dict(id=12,name='done.txt',received=12,total=12,status='complete',can_resume=False)]
    render(panel=False,download_preview=True,downloads=dl,download_count=1)
    assert page.locator('#downloadPreview').is_visible()
    assert page.locator('#recentDownloadBody #downloadList .download-row').count()==2
    assert page.locator('#downloadPreview').bounding_box()['height']==264
    page.screenshot(path=str(Path(__file__).parent/'downloads-preview.png'))
    page.evaluate("window.downloadRow=document.querySelector('#downloadList .download-row')")
    dl[0]['received']=768;render(downloads=dl)
    assert page.evaluate("downloadRow===document.querySelector('#downloadList .download-row')")
    assert page.locator('#downloadList progress').first.evaluate('e=>e.value')==75
    dl[0]['received']=512;render(downloads=dl)
    page.keyboard.press('Escape')
    assert page.evaluate('messages.at(-1).action')=='download_preview_close'
    render(download_preview=False)
    assert not page.locator('#downloadPreview').is_visible()
    render(download_preview=True)
    page.locator('#downloadPreview [data-a=open_downloads]').click()
    assert page.evaluate('messages.at(-1).action')=='open_downloads'
    render(panel=True,download_preview=False,downloads=dl,download_count=1)
    section('downloadSection')
    assert not page.locator('#downloadPreview').is_visible()
    assert page.locator('#downloadBadge').inner_text()=='1'
    assert page.locator('#downloadList .download-row').count()==2
    assert page.locator('#downloadList progress').first.evaluate('e=>e.value')==50
    page.locator('#downloadList .download-row').first.get_by_text('일시정지',exact=True).click()
    assert page.evaluate('messages.at(-1).action')=='download_pause'
    dl[0]['status']='paused';dl[0]['can_resume']=True
    render(downloads=dl)
    page.locator('#downloadList .download-row').first.get_by_text('재개',exact=True).click()
    assert page.evaluate('messages.at(-1).action')=='download_resume'
    page.locator('#downloadList .download-row').last.get_by_text('폴더에서 보기',exact=True).click()
    assert page.evaluate('messages.at(-1).id')==12
    assert page.evaluate('messages.at(-1).action')=='download_reveal'
    render(panel=False,downloads=[],download_count=0)
    # Transport warnings, additional shortcuts and per-result duplicate.
    render(panel=False,url='http://example.com/')
    assert page.locator('#siteIcon').get_attribute('data-transport')=='http'
    render(url='https://example.com/')
    assert page.locator('#siteIcon').get_attribute('data-transport')=='other'
    page.keyboard.press('Control+k')
    assert page.locator('#address').evaluate('e=>e===document.activeElement')
    page.keyboard.press('Alt+d')
    assert page.locator('#address').evaluate('e=>e.selectionStart===0 && e.selectionEnd===e.value.length')
    page.keyboard.press('Control+PageDown')
    assert page.evaluate('messages.at(-1).action')=='next_tab'
    page.keyboard.press('Control+PageUp')
    assert page.evaluate('messages.at(-1).action')=='previous_tab'
    render(panel=True,history=[dict(title='Example',url='https://example.com/')],bookmarks=[dict(title='Bookmark',url='https://www.naver.com/')])
    section('historySection')
    page.locator('#filter').fill('')
    for selector,expected in [('#history .entry button[title="https://example.com/"]','https://example.com/'),('#bookmarks .entry button[title="https://www.naver.com/"]','https://www.naver.com/')]:
        link=page.locator(selector)
        link.scroll_into_view_if_needed()
        page.evaluate('messages.length=0')
        link.click(button='middle')
        page.wait_for_function("messages.some(m=>m.action==='open_url_tab')")
        assert page.evaluate('messages.map(m=>m.action)')==['open_url_tab']
        assert page.evaluate('messages.at(-1).value')==expected
        page.evaluate('messages.length=0')
        link.click(button='right')
        assert page.evaluate('messages.length')==0
        link.click()
        assert page.evaluate('messages.map(m=>m.action)')==['navigate']
        assert page.evaluate('messages.at(-1).value')==expected
    section('tabSearchSection')
    page.locator('#tabSearch').fill('')
    page.locator('#tabSearchResults .duplicate').last.click()
    assert page.evaluate('messages.at(-1).action')=='duplicate_tab'
    assert page.evaluate('messages.at(-1).id')==state['tabs'][-1]['id']
    render(panel=False,history=[])
    page.locator('#address').fill('test query')
    page.locator('#address').press('Enter')
    assert page.evaluate('messages.at(-1).value')=='test query'
    page.set_viewport_size({'width':620,'height':400})
    assert page.locator('#address').bounding_box()['width']>80
    render(panel=True)
    section('performanceSection')
    assert page.locator('[data-page=performance]').is_visible()
    assert page.locator('.settings-sidebar').bounding_box()['width']<=180
    assert page.locator('.settings-content').bounding_box()['width']>400
    render(panel=False)
    render(panel=False,light=False,shortcuts=[])
    assert not errors, errors
    page.set_viewport_size({'width':1280,'height':820})
    render(panel=True,memory_saver=True,auto_release=False,release_minutes=10,low_count=1)
    section('updateSection')
    page.locator('#diagnostics').evaluate('e=>{e.scrollTop=0;e.setSelectionRange(0,0)}')
    section('shortcutSection')
    page.locator('#shortcutTitle').fill('')
    page.locator('#shortcutUrl').fill('')
    section('performanceSection')
    page.evaluate('window.scrollTo(0,0)')
    page.screenshot(path=str(Path(__file__).parent/'preview.png'),full_page=True)
    render(panel=False)
    page.screenshot(path=str(Path(__file__).parent/'frame.png'))
    browser.close()
    print('PASS: frame commands and fallback, feedback IPC/link, redacted diagnostics, memory modes and confirmation, shortcut add/delete, 88/118px layout, theme, narrow viewport, update progress and restart IPC; no JS exceptions')
