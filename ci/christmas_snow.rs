//! Host-owned, input-transparent decoration. No WebView, page script, or network.
use std::{ffi::c_void, ptr, time::{Duration, Instant}};

pub const IDLE: Duration = Duration::from_secs(5);
const FRAME: Duration = Duration::from_millis(50); // 20 fps, 24 small flakes
const CLASS: &str = "HwigoatChristmasSnow126";

#[repr(C)] #[derive(Clone, Copy, Default, PartialEq, Eq)]
pub struct Rect { pub left:i32, pub top:i32, pub right:i32, pub bottom:i32 }
#[repr(C)] #[derive(Default)] struct Point { x:i32, y:i32 }
#[repr(C)] struct LastInput { size:u32, time:u32 }
#[repr(C)] struct Paint { dc:isize, erase:i32, rect:Rect, restore:i32, update:i32, reserved:[u8;32] }
#[repr(C)] struct Class {
    style:u32, proc:Option<unsafe extern "system" fn(isize,u32,usize,isize)->isize>,
    class_extra:i32, window_extra:i32, instance:isize, icon:isize, cursor:isize,
    brush:isize, menu:*const u16, name:*const u16,
}
#[link(name="user32")] extern "system" {
    fn RegisterClassW(class:*const Class)->u16;
    fn CreateWindowExW(ex:u32,class:*const u16,name:*const u16,style:u32,x:i32,y:i32,w:i32,h:i32,owner:isize,menu:isize,instance:isize,param:*mut c_void)->isize;
    fn DestroyWindow(hwnd:isize)->i32;
    fn DefWindowProcW(hwnd:isize,msg:u32,w:usize,l:isize)->isize;
    fn SetWindowPos(hwnd:isize,after:isize,x:i32,y:i32,w:i32,h:i32,flags:u32)->i32;
    fn SetLayeredWindowAttributes(hwnd:isize,key:u32,alpha:u8,flags:u32)->i32;
    fn GetForegroundWindow()->isize;
    fn IsWindowVisible(hwnd:isize)->i32;
    fn IsIconic(hwnd:isize)->i32;
    fn GetClientRect(hwnd:isize,rect:*mut Rect)->i32;
    fn ClientToScreen(hwnd:isize,point:*mut Point)->i32;
    fn GetLastInputInfo(info:*mut LastInput)->i32;
    fn SystemParametersInfoW(action:u32,param:u32,value:*mut c_void,flags:u32)->i32;
    fn BeginPaint(hwnd:isize,paint:*mut Paint)->isize;
    fn EndPaint(hwnd:isize,paint:*const Paint)->i32;
    fn FillRect(dc:isize,rect:*const Rect,brush:isize)->i32;
    fn InvalidateRect(hwnd:isize,rect:*const Rect,erase:i32)->i32;
    fn UpdateWindow(hwnd:isize)->i32;
}
#[link(name="kernel32")] extern "system" {
    fn GetModuleHandleW(name:*const u16)->isize;
    fn GetLastError()->u32;
    fn GetTickCount()->u32;
    fn GetTickCount64()->u64;
}
#[link(name="gdi32")] extern "system" {
    fn GetStockObject(index:i32)->isize;
    fn SelectObject(dc:isize,object:isize)->isize;
    fn Ellipse(dc:isize,left:i32,top:i32,right:i32,bottom:i32)->i32;
}

// WS_EX_LAYERED | WS_EX_TRANSPARENT makes hit testing pass through even to
// WebView2's child windows. NOACTIVATE and HTTRANSPARENT are independent guards.
unsafe extern "system" fn window_proc(hwnd:isize,msg:u32,w:usize,l:isize)->isize {
    match msg {
        0x0084 => -1, // WM_NCHITTEST: HTTRANSPARENT
        0x0021 => 3,  // WM_MOUSEACTIVATE: MA_NOACTIVATE
        0x0014 => 1,  // WM_ERASEBKGND: background is painted with color key
        0x000f => {
            let mut paint:Paint=std::mem::zeroed();
            let dc=BeginPaint(hwnd,&mut paint);
            if dc!=0 {
                let mut r=Rect::default();
                if GetClientRect(hwnd,&mut r)!=0 {
                    FillRect(dc,&r,GetStockObject(4)); // BLACK_BRUSH = transparent color key
                    let old_brush=SelectObject(dc,GetStockObject(0)); // WHITE_BRUSH
                    let old_pen=SelectObject(dc,GetStockObject(8)); // NULL_PEN
                    let width=(r.right-r.left).max(1) as f64;
                    let height=(r.bottom-r.top).max(1) as f64;
                    let seconds=(GetTickCount64()%600_000) as f64/1000.0;
                    for i in 0..24u32 {
                        let seed=i.wrapping_mul(2654435761);
                        let x=((seed%997) as f64/997.0*width+8.0*(seconds*0.5+i as f64).sin()).clamp(0.0,width-1.0) as i32;
                        let y=(((seed%787) as f64/787.0*height+seconds*(10.0+(i%5) as f64*3.0))%height) as i32;
                        let radius=1+(i%2) as i32;
                        Ellipse(dc,x-radius,y-radius,x+radius+1,y+radius+1);
                    }
                    SelectObject(dc,old_pen);SelectObject(dc,old_brush);
                }
            }
            EndPaint(hwnd,&paint);0
        }
        _ => DefWindowProcW(hwnd,msg,w,l),
    }
}

pub fn motion_allowed()->bool {
    let mut enabled=0i32;
    // Accessibility preference: fail closed when the query is unavailable.
    unsafe { SystemParametersInfoW(0x1042,0,(&mut enabled as *mut i32).cast(),0)!=0 && enabled!=0 }
}
fn system_idle()->Option<Duration> {
    let mut input=LastInput{size:std::mem::size_of::<LastInput>() as u32,time:0};
    if unsafe{GetLastInputInfo(&mut input)}==0{return None;}
    Some(Duration::from_millis(unsafe{GetTickCount()}.wrapping_sub(input.time) as u64))
}
pub fn foreground(owner:isize)->bool {
    owner!=0 && unsafe{GetForegroundWindow()==owner && IsWindowVisible(owner)!=0 && IsIconic(owner)==0}
}
fn content_rect(owner:isize,top:i32)->Option<Rect> {
    let mut r=Rect::default();let mut p=Point::default();
    if unsafe{GetClientRect(owner,&mut r)}==0 || unsafe{ClientToScreen(owner,&mut p)}==0{return None;}
    let top=top.max(0).min(r.bottom);
    let result=Rect{left:p.x,top:p.y+top,right:p.x+r.right,bottom:p.y+r.bottom};
    (result.right>result.left && result.bottom>result.top).then_some(result)
}

pub struct Snow {
    hwnd:isize, owner:isize, tab:Option<u64>, eligible:bool,
    reset:Instant, frame:Instant, bounds:Option<Rect>, failed:bool,
}
impl Default for Snow {
    fn default()->Self{Self{hwnd:0,owner:0,tab:None,eligible:false,reset:Instant::now(),frame:Instant::now(),bounds:None,failed:false}}
}
impl Snow {
    fn destroy(&mut self){
        if self.hwnd!=0{unsafe{DestroyWindow(self.hwnd);};self.hwnd=0;}
        self.bounds=None;
    }
    pub fn activity(&mut self){self.destroy();self.reset=Instant::now();}
    fn create(&mut self,owner:isize)->bool {
        let name:Vec<u16>=CLASS.encode_utf16().chain(Some(0)).collect();
        let instance=unsafe{GetModuleHandleW(ptr::null())};
        let class=Class{style:0,proc:Some(window_proc),class_extra:0,window_extra:0,instance,icon:0,cursor:0,brush:0,menu:ptr::null(),name:name.as_ptr()};
        if unsafe{RegisterClassW(&class)}==0 && unsafe{GetLastError()}!=1410{return false;}
        let hwnd=unsafe{CreateWindowExW(0x00080000|0x20|0x08000000|0x80,name.as_ptr(),name.as_ptr(),0x80000000|0x08000000,0,0,1,1,owner,0,instance,ptr::null_mut())};
        if hwnd==0{return false;}
        if unsafe{SetLayeredWindowAttributes(hwnd,0,176,1|2)}==0 {unsafe{DestroyWindow(hwnd);};return false;}
        self.hwnd=hwnd;true
    }
    // Called on the owning UI thread. Only the foreground, enabled window gets
    // a wake deadline; disabled/minimized/background windows retain no overlay.
    pub fn tick(&mut self,owner:isize,tab:Option<u64>,enabled:bool,top:i32)->Option<Instant> {
        let now=Instant::now();
        if !enabled || tab.is_none() || !foreground(owner) || !motion_allowed(){
            self.destroy();self.eligible=false;self.reset=now;self.failed=false;return None;
        }
        if !self.eligible || self.owner!=owner || self.tab!=tab{
            self.activity();self.owner=owner;self.tab=tab;self.eligible=true;self.failed=false;
        }
        let Some(idle)=system_idle() else{self.destroy();return None;};
        let idle=idle.min(self.reset.elapsed());
        if idle<IDLE {
            self.destroy();
            // No animation and no busy polling while waiting for the exact threshold.
            return Some(now+IDLE.saturating_sub(idle));
        }
        if self.failed{return None;}
        let Some(bounds)=content_rect(owner,top) else{self.destroy();return None;};
        if self.hwnd==0 && !self.create(owner){self.failed=true;return None;}
        if self.bounds!=Some(bounds){
            if unsafe{SetWindowPos(self.hwnd,0,bounds.left,bounds.top,bounds.right-bounds.left,bounds.bottom-bounds.top,0x0010|0x0040)}==0{
                self.destroy();self.failed=true;return None;
            }
            self.bounds=Some(bounds);self.frame=now;
        }
        if now>=self.frame {
            unsafe{InvalidateRect(self.hwnd,ptr::null(),0);UpdateWindow(self.hwnd);}
            self.frame=now+FRAME;
        }
        Some(self.frame)
    }
}
impl Drop for Snow {fn drop(&mut self){self.destroy();}}

#[cfg(test)] mod tests {
    use super::*;
    #[test] fn exact_five_second_policy(){
        assert_eq!(IDLE,Duration::from_millis(5000));
        for ms in [0,1,4999]{assert!(Duration::from_millis(ms)<IDLE);}
        assert!(Duration::from_millis(5000)>=IDLE);
    }
}
