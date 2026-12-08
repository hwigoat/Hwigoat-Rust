const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

test('recent downloads prepend arrivals and retain focused rows on progress', () => {
    const html = fs.readFileSync(path.join(__dirname,'../../browser/src/ui.html'),'utf8');
    const start = html.indexOf('const downloadNodes=new Map();');
    const end = html.indexOf('const downloadBadge=document.createElement',start);
    assert.ok(start>=0&&end>start);
    let activeElement;
    class Node {
        constructor(){this.childNodes=[];this.dataset={};this.moves=0;}
        get firstChild(){return this.childNodes[0]??null;}
        get nextSibling(){
            if(!this.parentElement)return null;
            const children=this.parentElement.childNodes;
            return children[children.indexOf(this)+1]??null;
        }
        remove(){
            if(!this.parentElement)return;
            if(this.contains(activeElement))activeElement=null;
            const children=this.parentElement.childNodes;
            children.splice(children.indexOf(this),1);
            this.parentElement=null;
        }
        contains(node){return this===node||this.childNodes.some(child=>child.contains(node));}
        insertBefore(node, before){
            node.remove();
            const index=before===null?this.childNodes.length:this.childNodes.indexOf(before);
            assert.notEqual(index,-1);
            this.childNodes.splice(index,0,node);
            node.parentElement=this;
            this.moves++;
        }
        append(...nodes){for(const node of nodes)this.insertBefore(node,null);}
        setAttribute(){}
        removeAttribute(){}
        focus(){activeElement=this;}
    }
    const nodes=new Map();
    const $=id=>{if(!nodes.has(id))nodes.set(id,new Node());return nodes.get(id);};
    const ctx=vm.createContext({$,document:{createElement:()=>new Node()},button:()=>new Node(),
        icon:()=>new Node(),send:()=>{},settingsPage:'downloads'});
    vm.runInContext(html.slice(start,end)+';globalThis.render=renderDownloads;globalThis.downloadRows=downloadNodes;',ctx);
    const box=$('downloadList');
    const ids=()=>box.childNodes.map(node=>[...ctx.downloadRows].find(([,row])=>row.root===node)[0]);
    function paint(list, preview=true, received=5){
        ctx.render({download_preview:preview,panel:!preview,downloads:list.map(id=>({
            id,name:'Sample '+id,status:'downloading',total:20,received
        }))});
    }
    paint([5,4,3,2,1]);assert.deepEqual(ids(),['5','4','3','2','1']);
    const kept=ctx.downloadRows.get('4');
    paint([6,5,4,3,2,1]);assert.deepEqual(ids(),['6','5','4','3','2']);
    paint([7,6,5,4,3,2,1]);assert.deepEqual(ids(),['7','6','5','4','3']);
    assert.equal(ctx.downloadRows.get('4'),kept);
    const moves=box.moves;
    kept.controls.pause.focus();
    paint([7,6,5,4,3,2,1],true,10);
    assert.equal(kept.progress.value,50);
    assert.equal(box.moves,moves);
    assert.equal(activeElement,kept.controls.pause);
    paint([7,6,5,4,3,2,1],false);
    assert.equal(box.parentElement,$('fullDownloadBody'));
    assert.deepEqual(ids(),['7','6','5','4','3','2','1']);
    assert.equal(ctx.downloadRows.get('4'),kept);
});
