"""Small 1.2.5b patch (updater version 1.2.6): clip existing trusted chrome over the unchanged page."""
from pathlib import Path
import sys

root = Path(sys.argv[1])

def edit(name, pairs):
    path = root / name
    source = path.read_text(encoding="utf-8")
    for before, after in pairs:
        if source.count(before) != 1:
            raise RuntimeError(f"{name}: expected one {before[:85]!r}, got {source.count(before)}")
        source = source.replace(before, after, 1)
    path.write_text(source, encoding="utf-8")

edit("project/src/main.rs", [
    ("last_layout:Cell<Option<(u32,u32,u64,u32,bool)>>", "last_layout:Cell<Option<(u32,u32,u64,u32,bool,bool)>>"),
    (" + if self.panel{0}else{if self.download_preview{264}else{self.suggest_height+if self.upgrade_banner&&self.suggest_height==0{76}else{0}}}", " + if self.panel{0}else{self.suggest_height+if self.upgrade_banner&&self.suggest_height==0{76}else{0}}"),
    ("fn layout(&self){self.layout_impl(true);}", '''// Crop the existing WebView child to the toolbar plus the popup. The rest
// of the page stays under its own controller, with unchanged size and input.
fn download_overlay_region(&self, bar:u32, width:u32)->bool {
    let chrome=self.chrome.controller();
    let mut parent=Default::default();
    if unsafe{chrome.ParentWindow(&mut parent)}.is_err(){return false;}
    let hwnd=parent.0 as isize;
    if hwnd==0{return false;}
    let scale=self.window.scale_factor();
    let px=|v:f64| (v*scale).round() as i32;
    let width=width as i32;
    let right=(width-px(12.0)).max(1);
    let left=(right-px(440.0)).max(px(12.0)).min(right-1);
    let top=px(bar as f64+8.0);
    let bottom=px(bar as f64+256.0);
    unsafe{
        let chrome_region=CreateRectRgn(0,0,width,px(bar as f64));
        let popup_region=CreateRectRgn(left,top,right,bottom);
        if chrome_region==0||popup_region==0{
            if chrome_region!=0{DeleteObject(chrome_region);}
            if popup_region!=0{DeleteObject(popup_region);}
            return false;
        }
        let combined=CombineRgn(chrome_region,chrome_region,popup_region,2); // RGN_OR
        DeleteObject(popup_region);
        if combined==0||SetWindowPos(hwnd,0,0,0,0,0,0x0001|0x0002|0x0010)==0
            ||SetWindowRgn(hwnd,chrome_region,1)==0{
            DeleteObject(chrome_region);
            return false;
        }
        // Successful SetWindowRgn transfers ownership of chrome_region.
    }
    true
}
fn clear_overlay_region(&self)->bool{
    let mut parent=Default::default();
    if unsafe{self.chrome.controller().ParentWindow(&mut parent)}.is_err(){return false;}
    let hwnd=parent.0 as isize;
    hwnd!=0&&unsafe{SetWindowRgn(hwnd,0,1)}!=0
}
fn layout(&self){self.layout_impl(true);}'''),
    ('''    let key=(size.width,size.height,self.window.scale_factor().to_bits(),bar,self.panel);
    let resized=self.last_layout.get()!=Some(key);
    if resized{''','''    let popup=self.download_preview&&!self.panel&&!self.fullscreen.active();
    let key=(size.width,size.height,self.window.scale_factor().to_bits(),bar,self.panel,popup);
    let previous=self.last_layout.get();
    let resized=previous.map(|(w,h,d,b,p,_)|(w,h,d,b,p))!=Some((key.0,key.1,key.2,key.3,key.4));
    if previous!=Some(key){'''),
    ('''        let bounds_ok=!want_visible||self.chrome.set_bounds(rect(&self.window,0,if self.panel{None}else{Some(bar)})).is_ok();''','''        let mut bounds_ok=!popup||self.download_overlay_region(bar,size.width);
        if bounds_ok&&want_visible{
            bounds_ok=self.chrome.set_bounds(rect(&self.window,0,if self.panel{None}else{Some(bar+if popup{264}else{0})})).is_ok();
        }
        if !popup&&previous.is_some_and(|old|old.5){
            bounds_ok=self.clear_overlay_region()&&bounds_ok;
        }
        if popup&&!bounds_ok{
            let _=self.chrome.set_bounds(rect(&self.window,0,Some(bar)));
            let _=self.clear_overlay_region();
        }'''),
    ('"download_preview":self.download_preview,"downloads":downloads', '"download_preview":self.download_preview,"download_preview_top":self.bar(),"downloads":downloads'),
    ('''        if open!=self.download_preview{self.download_preview=open;self.layout_transient();self.sync();}''','''        if open!=self.download_preview{
            self.download_preview=open;self.layout_transient();
            if open&&!self.last_layout.get().is_some_and(|layout|layout.5){
                self.download_preview=false;self.layout_transient();
            }
            self.sync();
        }'''),
    ('''    if id!=0&&self.active_id()!=Some(id){return;}
    if escape{''','''    if id!=0&&self.active_id()!=Some(id){return;}
    if escape&&self.download_preview{
        self.download_preview=false;self.layout_transient();self.sync();return;
    }
    if escape{'''),
    ('''    fn GetWindowRect(hwnd:isize,rect:*mut NativeRect)->i32;''','''    fn GetWindowRect(hwnd:isize,rect:*mut NativeRect)->i32;
    fn SetWindowRgn(hwnd:isize,region:isize,redraw:i32)->i32;'''),
    ('''#[repr(C)]
#[derive(Clone,Copy,Default)]
struct NativeRect''','''#[link(name="gdi32")] extern "system"{
    fn CreateRectRgn(left:i32,top:i32,right:i32,bottom:i32)->isize;
    fn CombineRgn(dest:isize,first:isize,second:isize,mode:i32)->i32;
    fn DeleteObject(object:isize)->i32;
}
#[repr(C)]
#[derive(Clone,Copy,Default)]
struct NativeRect'''),
])

edit("project/src/ui.html", [
    ('#downloadPreview{height:264px;padding:8px 12px;background:var(--toolbar);display:flex;justify-content:flex-end;border-bottom:1px solid var(--line)}', '#downloadPreview{position:absolute;z-index:80;right:12px;top:calc(var(--download-top,88px) + 8px);width:min(440px,calc(100% - 24px));height:248px;display:block}'),
    ("$('downloadPreview').hidden=!preview;$('downloadButton').setAttribute", "if(preview)$('downloadPreview').style.setProperty('--download-top',(Number(s.download_preview_top)||88)+'px');\n    $('downloadPreview').hidden=!preview;$('downloadButton').setAttribute"),
    ('&&s.upgrade_banner&&!s.panel&&!s.download_preview&&!s.fullscreen', '&&s.upgrade_banner&&!s.panel&&!s.fullscreen'),
])

edit("test_ui.py", [
    ("    assert page.locator('#downloadPreview').bounding_box()['height']==264\n", ""),
    ("    page.screenshot(path=str(Path(__file__).parent/'downloads-preview.png'))", '''    pop=page.locator('#downloadPreview')
    box=pop.bounding_box()
    assert box['y']==96 and box['width']==440 and box['height']==248, box
    assert pop.evaluate("e=>getComputedStyle(e).position")=='absolute'
    assert box['x']+box['width'] == page.evaluate('innerWidth')-12, box
    page.screenshot(path=str(Path(__file__).parent/'downloads-preview.png'))''')
])

# Existing clients require a strictly newer three-number version.
edit("setup.go", [('const version = "1.2.5"', 'const version = "1.2.6"')])
edit("project/Cargo.toml", [('version = "1.2.5"', 'version = "1.2.6"')])
ui = root / "project/src/ui.html"
source = ui.read_text(encoding="utf-8")
assert source.count("1.2.5 RC") == 4
ui.write_text(source.replace("1.2.5 RC", "1.2.5b"), encoding="utf-8")
tests = root / "test_ui.py"
source = tests.read_text(encoding="utf-8")
tests.write_text(source.replace("1.2.5 RC", "1.2.5b"), encoding="utf-8")

# Parse old numeric IDs, optional numeric revisions, and dated deployment
# IDs. Core version wins before date/suffix: an older app cannot become a
# "newer" update just by putting a newer date on it.
update_go=root/"update.go"
source=update_go.read_text(encoding="utf-8")
start=source.index("func parseVersion(")
end=source.index("func newer(",start)
source=source[:start]+"""func parseVersion(s string)([6]uint64,bool){
 var v [6]uint64
 if date,tail,dated:=strings.Cut(s,"_");dated{
   if len(date)!=6||len(tail)==0{return v,false}
   for _,d:=range date{if d<'0'||d>'9'{return v,false}}
   if _,e:=time.Parse("20060102","20"+date);e!=nil{return v,false}
   v[3],_=strconv.ParseUint(date,10,32)
   s=tail
   if strings.HasSuffix(s,"b"){v[5]=1;s=strings.TrimSuffix(s,"b")}
 }
 p:=strings.Split(s,".")
 if len(p)!=3&&len(p)!=4{return v,false}
 if v[5]!=0&&len(p)!=3{return v,false}
 for i,x:=range p{
   n,e:=strconv.ParseUint(x,10,32)
   if e!=nil||strconv.FormatUint(n,10)!=x{return v,false}
   if i<3{v[i]=n}else{if n==0{return v,false};v[4]=n}
 }
 return v,true
}
func releaseTagVersion(tag string)(string,bool){
 id:=strings.TrimPrefix(tag,"v")
 if id==tag&&!strings.Contains(id,"_"){return "",false}
 _,ok:=parseVersion(id)
 return id,ok
}
"""+source[end:]
orig='sort.SliceStable(releases,func(i,j int)bool{return newer(strings.TrimPrefix(releases[i].Tag_name,"v"),strings.TrimPrefix(releases[j].Tag_name,"v"))})'
assert source.count(orig)==1
source=source.replace(orig,'''sort.SliceStable(releases,func(i,j int)bool{
  a,aok:=releaseTagVersion(releases[i].Tag_name);b,bok:=releaseTagVersion(releases[j].Tag_name)
  if aok!=bok{return aok};return aok&&newer(a,b)
 })''')
orig='v:=strings.TrimPrefix(r.Tag_name,"v")\n  if r.Draft||r.Tag_name!="v"+v||!newer(v,floor){continue}'
assert source.count(orig)==1
source=source.replace(orig,'v,ok:=releaseTagVersion(r.Tag_name)\n  if r.Draft||!ok||!newer(v,floor){continue}')
update_go.write_text(source,encoding="utf-8")

update_tests=root/"update_test.go"
with update_tests.open("a",encoding="utf-8") as f:
    f.write("""
func TestNumericRevisionOrdering(t *testing.T){
 if id,ok:=releaseTagVersion("261208_1.3.0b");!ok||id!="261208_1.3.0b"{t.Fatal("dated release discovery")}
 if _,ok:=releaseTagVersion("1.2.6");ok{t.Fatal("legacy numeric tags remain prefixed")}

 for _, v := range []string{"1.2.6.0","1.2.6.00","1.2.6.01","1.2.6.1.2","1.2.6b","1.2.6.-1","1.2.6.4294967296","261332_1.3.0","261208_1.3.0bb","261208_1.3.0.1b","26-208_1.3.0"} {
   if _,ok:=parseVersion(v);ok{t.Errorf("accepted ambiguous or invalid revision: %s",v)}
 }
 for _, pair:=range [][2]string{{"1.2.6.1","1.2.6"},{"1.2.6.10","1.2.6.2"},{"1.2.7","1.2.6.999"},{"1.2.6","1.2.5.999"},{"261208_1.3.0","1.2.6"},{"261208_1.3.0b","261208_1.3.0"},{"261209_1.3.0","261208_1.3.0b"},{"261208_1.3.1","261231_1.3.0b"}}{
   if !newer(pair[0],pair[1])||newer(pair[1],pair[0])||newer(pair[0],pair[0]){t.Errorf("bad ordering: %v",pair)}
 }
 pub,priv,e:=ed25519.GenerateKey(nil);if e!=nil{t.Fatal(e)}
 m:=manifest{Version:"1.2.6.1",SHA256:strings.Repeat("a",64),Size:100,File:installerName("1.2.6.1")}
 data,_:=json.Marshal(m)
 sig:=[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(priv,data)))
 if _,e=verifyManifest(data,sig,pub,"1.2.6");e!=nil{t.Fatal(e)}
 if _,e=verifyManifest(data,sig,pub,"1.2.6.1");e==nil{t.Fatal("accepted replay")}
 if _,e=verifyManifest(data,sig,pub,"1.2.7");e==nil{t.Fatal("accepted downgrade")}
 m.Version="261208_1.3.0b";m.File=installerName(m.Version);data,_=json.Marshal(m)
 sig=[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(priv,data)))
 if _,e=verifyManifest(data,sig,pub,"261208_1.3.0");e!=nil{t.Fatal(e)}
 if _,e=verifyManifest(data,sig,pub,"261209_1.3.0");e==nil{t.Fatal("accepted stale dated revision")}
}
""")
