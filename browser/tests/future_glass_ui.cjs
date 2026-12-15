'use strict';
// npm install playwright; npx playwright install chromium
// Or set CHROMIUM to the path of a system Chromium and use its packaged Playwright.
const assert=require('node:assert/strict');
const {resolve}=require('node:path');
const {pathToFileURL}=require('node:url');
const {chromium}=require('playwright');

(async()=>{
  const browser=await chromium.launch(process.env.CHROMIUM?{executablePath:process.env.CHROMIUM,args:['--no-sandbox']}:{});
  try {
    const page=await browser.newPage({viewport:{width:1200,height:820}});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.addInitScript(()=>{
      window.calls=[];
      window.ipc={postMessage(message){const x=JSON.parse(message);window.calls.push(x);
        if(x.action==='ready')window.__hwigoatReadyAck=true;
      }};
    });
    await page.goto(pathToFileURL(resolve(__dirname,'../src/future_glass.html')).href);
    await page.waitForFunction(()=>window.calls.some(x=>x.action==='ready'));
    assert.equal(await page.locator('#workspace').isVisible(),false,'regular surface starts without an overlay');
    assert.deepEqual(await page.locator('.rail').boundingBox(),{x:0,y:0,width:236,height:820});
    assert.deepEqual(await page.locator('.top').boundingBox(),{x:236,y:0,width:964,height:58});
    await page.evaluate(()=>window.renderState({
      future_overlay:false, future_files:false, active:2, url:'https://example.org/watch',
      tabs:[{id:2,title:'Current',url:'https://example.org/watch',playing:true},
        {id:7,title:'<img src=x onerror="window.bad=1"> 즐겨찾기',url:'https://example.net/',private:true}],
    }));
    assert.equal(await page.locator('.tab-select[aria-current=page]').count(),1);
    assert.equal(await page.locator('#currentUrl').textContent(),'https://example.org/watch');
    await page.press('body','Control+l');
    assert.equal(await page.locator('#query').inputValue(),'https://example.org/watch');
    await page.fill('#query','https://news.example.org');
    await page.press('#query','Enter');
    assert.equal(await page.locator('#workspace').isVisible(),false);
    assert.equal(await page.evaluate(()=>window.calls.find(x=>x.action==='navigate').value),'https://news.example.org');
    await page.press('body','Control+Shift+a');
    await page.fill('#query','즐겨찾기');
    assert.equal(await page.locator('.result').count(),1);
    await page.press('#query','Enter');
    assert.equal(await page.evaluate(()=>window.calls.find(x=>x.action==='select').id),7);
    assert.equal(await page.evaluate(()=>window.bad),undefined,'untrusted tab labels are literal text');
    await page.click('#files');
    const request=await page.evaluate(()=>window.calls.filter(x=>x.action==='future_search').at(-1).id);
    await page.fill('#query','보고서');
    assert.equal(await page.locator('.result').count(),0,'old rows clear as soon as text changes');
    await page.evaluate(request=>window.renderFutureFiles({request,root:'C:\\Fixture',rows:[{id:13,name:'stale',relative:'stale',folder:false}]}),request);
    assert.equal(await page.locator('.result').count(),0,'out-of-order results are ignored');
    await page.waitForFunction(()=>window.calls.some(x=>x.action==='future_search'&&x.value==='보고서'));
    const fileRequest=await page.evaluate(()=>window.calls.filter(x=>x.action==='future_search').at(-1).id);
    await page.evaluate(request=>window.renderFutureFiles({request,root:'C:\\Fixture',indexed:3,matches:2,partial:false,status:'ready',
      rows:[{id:17,name:'보고서.pdf',relative:'검증\\보고서.pdf',folder:false},
      {id:0,name:'<img src=x onerror="window.bad=2">',relative:'검증\\그림',folder:true}]}),fileRequest);
    assert.equal(await page.locator('.result').count(),2);
    await page.press('#query','ArrowDown');
    await page.press('#query','Enter');
    assert.equal(await page.evaluate(()=>window.calls.find(x=>x.action==='future_open').id),0);
    assert.equal(await page.evaluate(()=>window.bad),undefined,'untrusted filenames are literal text');
    assert.equal(await page.locator('#query').inputValue(),'','opening a folder clears the search text');
    assert.equal(await page.locator('.result').count(),0);
    await page.evaluate(()=>window.renderFutureFiles({request:0,root:'C:\\Fixture',rows:[],indexed:3,status:'ready',folder:0,folder_name:'문서'}));
    await page.waitForFunction(id=>window.calls.some(x=>x.action==='future_search'&&x.id>id),fileRequest);
    const folderRequest=await page.evaluate(()=>window.calls.filter(x=>x.action==='future_search').at(-1).id);
    await page.evaluate(request=>window.renderFutureFiles({request,root:'C:\\Fixture',rows:[],indexed:3,matches:0,status:'ready',folder:0,folder_name:'문서'}),folderRequest);
    assert.equal(await page.locator('#scope').textContent(),'C:\\Fixture / 문서');
    await page.click('#parent');
    assert.equal(await page.evaluate(()=>window.calls.at(-1).action),'future_parent');
    await page.click('#pick');
    assert.equal(await page.locator('.result').count(),0,'folder selection disables previous result tokens');
    assert.equal(await page.evaluate(()=>window.calls.at(-1).action),'future_select_folder');
    await page.evaluate(()=>window.renderFutureFiles({request:0,root:'D:\\Fixture',rows:[],indexed:8,status:'ready'}));
    await page.waitForFunction(id=>window.calls.some(x=>x.action==='future_search'&&x.id>id),folderRequest);
    await page.setViewportSize({width:500,height:550});
    const queryRect=await page.locator('#query').boundingBox();
    assert.ok(queryRect.x>=236&&queryRect.x+queryRect.width<500,'small windows retain usable field');
    await page.evaluate(()=>window.renderState({future_overlay:false,tabs:[]}));
    assert.equal(await page.locator('#workspace').isVisible(),false);
    assert.deepEqual(errors,[]);
    console.log('Future Glass UI: geometry, keyboard, tabs, file-scope requests, stale reply rejection, and escaped labels passed');
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
