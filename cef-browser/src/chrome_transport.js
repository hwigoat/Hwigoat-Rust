// Only the bundled chrome document receives this adapter. All requests are
// answered by its dedicated native client, never by an HTTP server.
(()=>{
  'use strict';
  const queue=[];
  let running=false;
  const ignored=new Set(['tab_geometry','window_drag','drag_geometry','update_status']);
  async function flush(){
    if(running)return;
    running=true;
    try{
      while(queue.length){
        const raw=queue.shift();
        try{
          const res=await fetch('/command?message='+encodeURIComponent(raw),{
            method:'GET',cache:'no-store',credentials:'omit',mode:'same-origin',redirect:'error',referrerPolicy:'no-referrer'
          });
          if(res.status!==200||await res.text()!=='OK')throw new Error('Rejected chrome command ('+res.status+')');
        }catch(error){
          // Do not retry non-idempotent commands. The original ready timer
          // retries initialization, and later input can be submitted again.
          console.error('Hwigoat chrome command transport failed',String(error));
        }
      }
    }finally{running=false;}
  }
  window.ipc=Object.freeze({postMessage(raw){
    if(typeof raw!=='string'||raw.length>32768)return;
    const m=JSON.parse(raw);
    if(ignored.has(m.action))return;
    if((m.action==='ready'||m.action==='ui_rendered')&&queue.some(x=>JSON.parse(x).action===m.action))return;
    if(queue.length>=128){console.error('Hwigoat chrome command queue full');return;}
    queue.push(raw);void flush();
  }});
})();