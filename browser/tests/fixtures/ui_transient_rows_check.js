(() => {
    const original=state;
    const oldFilter=$('filter').value, oldSearch=$('tabSearch').value;
    const page={url:"https://example.invalid/test", title:"Synthetic row"};
    const history=Array.from({length:500},(_,i)=>({url:page.url+i,title:"Synthetic history "+i}));
    const bookmarks=[{url:page.url+"-b", title:"Synthetic bookmark"}];
    const shortcuts=Array.from({length:16},(_,i)=>({url:page.url+"-s"+i,title:"Synthetic shortcut "+i}));
    const tabs=Array.from({length:80},(_,i)=>({id:1000+i,url:page.url+i,title:"Synthetic tab "+i,sleep:i>0}));
    const has=(id,n)=>$(id).children.length===n;
    const noRows=()=>["history","bookmarks","tabSearchResults","shortcutList"].every(id=>has(id,0));
    const fixture={...original,tabs,active:1000,url:tabs[0].url,panel:false,bookmarks:[],history:[],shortcuts};
    function show(page,extra={}) {
        // Simulate the existing trusted renderState protocol with synthetic rows.
        window.renderState({...fixture,panel:true,panel_page:page,...extra});
    }
    try {
        $('filter').value="";
        $('tabSearch').value="";
        window.renderState(fixture);
        if(!noRows()||!has('quick',16)) return false;
        show("library",{history,bookmarks});
        if(!has('history',500)||!has('bookmarks',1))return false;
        $('filter').value="Synthetic history 49";lists();
        const filtered=history.filter(e=>(e.title+' '+e.url).toLowerCase().includes($('filter').value.toLowerCase())).length;
        if(!has('history',filtered))return false;
        selectSettings("tabSearchSection",false,false);
        if(!has('history',0)||!has('bookmarks',0)||!has('tabSearchResults',80))return false;
        $('tabSearch').value="Synthetic tab 7";renderTabSearch();
        if(!has('tabSearchResults',11))return false;
        selectSettings("shortcutSection",false,false);
        if(!has('tabSearchResults',0)||!has('shortcutList',16)||!has('quick',16))return false;
        window.renderState(fixture);
        if(!noRows()||!has('quick',16))return false;
        show("library",{history,bookmarks});
        if($('filter').value!=="Synthetic history 49"||!has('history',filtered))return false;
        window.renderState(fixture);
        show("tabs");
        if($('tabSearch').value!=="Synthetic tab 7"||!has('tabSearchResults',11))return false;
        window.renderState(fixture);
        show("shortcuts",{shortcuts:shortcuts.slice(0,8)});
        if(!has('shortcutList',8)||!has('quick',8))return false;
        window.renderState(fixture);
        return noRows()&&has('quick',16);
    } finally {
        $('filter').value=oldFilter;
        $('tabSearch').value=oldSearch;
        window.renderState(original);
    }
})()
