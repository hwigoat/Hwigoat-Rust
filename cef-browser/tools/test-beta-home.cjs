// Exercise the bundled new-tab adapter without network access.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function adapter(mount=true){
  const nodes = new Map();
  class Node {
    constructor(tag){
      this.tagName=tag;
      this.children=[];
      this.style={};
      this.dataset={};
      this.hidden=false;
      this.value='';
      this.textContent='';
      this.classList={values:new Set(),add: (...xs)=>xs.forEach(x=>this.classList.values.add(x)),
        toggle:(x,on)=>{if(on)this.classList.values.add(x);else this.classList.values.delete(x);}};
    }
    remove(){nodes.delete(this.id);}
    set id(x){this._id=x;nodes.set(x,this);}
    get id(){return this._id;}
    setAttribute(k,v){this[k]=v;}
    append(...xs){this.children.push(...xs);}
    replaceChildren(...xs){this.children=xs;}
    querySelectorAll(){return [];}
  }
  const body=new Node('body');
  const caption=new Node('div');caption.id='windowControls';
  const commands=[];
  const window={renderState:()=>{},__hwigoatReadyAck:true};
  const document={body,createElement:x=>new Node(x),getElementById:x=>nodes.get(x)||null,querySelectorAll:()=>[]};
  const source=fs.readFileSync(path.join(__dirname,'../src/chrome_adapter.js'),'utf8');
  const ctx={document,window,listKey:'',settingsPage:'library',$:document.getElementById,send:(...args)=>commands.push(args)};
  vm.runInNewContext(source,ctx);
  if(!mount)return {window,nodes,ctx};
  window.renderState({active:1,blank:true});
  const home=nodes.get('cefPreviewHome');
  const [brand,heading,note,form,actions,privacy]=home.children[0].children;
  return {window,home,heading,form,input:form.children[0],actions,privacy,commands};
}
test('normal new tab offers only implemented actions and submits nonempty input',()=>{
  const a=adapter();
  a.window.renderState({active:1,blank:true});
  assert.equal(a.home.hidden,false);
  assert.equal(a.heading.textContent,'Hwigoat The Next');
  assert.equal(a.actions.hidden,false);
  assert.equal(a.privacy.hidden,true);
  a.actions.children[0].onclick();
  assert.deepEqual(a.commands,[['open_tabs']]);
  a.input.value='   ';
  a.form.onsubmit({preventDefault(){}});
  assert.equal(a.commands.length,1);
  a.input.value='  example.org  ';
  a.form.onsubmit({preventDefault(){}});
  assert.deepEqual(a.commands[1],['navigate','example.org']);
  assert.equal(a.input.value,'');
});
test('private tab hides normal shortcuts and clears draft on ownership change',()=>{
  const a=adapter();
  a.window.renderState({active:1,blank:true});
  a.input.value='normal draft';
  a.window.renderState({active:1,blank:true});
  assert.equal(a.input.value,'normal draft');
  a.window.renderState({active:2,blank:true,private_active:true});
  assert.equal(a.input.value,'');
  assert.equal(a.actions.hidden,true);
  assert.equal(a.privacy.hidden,false);
  assert.equal(a.heading.textContent,'시크릿 탭');
  a.input.value='private draft';
  a.window.renderState({active:1,blank:true});
  assert.equal(a.input.value,'');
});
test('new tab does not overlap page, panel, fullscreen or download overlay',()=>{
  const a=adapter();
  for(const s of [{blank:false},{blank:true,panel:true},{blank:true,fullscreen:true},{blank:true,download_preview:true}]){
    a.window.renderState({active:1,...s});
    assert.equal(a.home.hidden,true);
  }
});

test('video and navigation allocate neither home nor the checkpoint list',()=>{
  const {window,nodes}=adapter(false);
  for(let i=0;i<5;i++)window.renderState({active:1,blank:false,work_names:['sensitive']});
  assert.equal(nodes.has('cefPreviewHome'),false);
  assert.equal(nodes.has('cefWorkRecovery'),false);
  window.renderState({active:1,panel:true,private_active:true});
  assert.equal(nodes.has('cefWorkRecovery'),false);
  window.renderState({active:1,panel:true,work_names:['sample']});
  assert.equal(nodes.get('cefWorkRecovery').children.length,2);
  window.renderState({active:1,blank:false});
  assert.equal(nodes.has('cefWorkRecovery'),false);
  window.renderState({active:2,blank:true});
  const first=nodes.get('cefPreviewHome');
  assert.equal(first.hidden,false);
  window.renderState({active:3,blank:false});
  assert.equal(first.hidden,true);
  window.renderState({active:4,blank:true});
  assert.equal(nodes.get('cefPreviewHome'),first);
});

test('closing library releases duplicate list rows and serialized history',()=>{
  const {window,nodes,ctx}=adapter(false);
  for(const id of ['bookmarks','history']){
    const box=ctx.document.createElement('div');box.id=id;box.append('fixture');
  }
  ctx.listKey='private list snapshot';
  window.renderState({active:1,panel:true});
  assert.equal(nodes.get('history').children.length,1);
  window.renderState({active:1,panel:false});
  assert.equal(nodes.get('history').children.length,0);
  assert.equal(nodes.get('bookmarks').children.length,0);
  assert.equal(ctx.listKey,'');
});
