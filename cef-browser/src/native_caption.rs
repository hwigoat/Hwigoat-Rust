//! Window caption is implemented using native CEF Views, not HTML click/IPC.
//! The only renderer responsibility is reserving the 138-DIP title-row space.
use super::{Shared, State, chrome_bridge};
use cef::*;
use std::{cell::{Cell,RefCell},rc::Weak};

const BUTTON_WIDTH:i32=46;
const BAR_HEIGHT:i32=35;
const BAR_WIDTH:i32=3*BUTTON_WIDTH;

#[derive(Clone,Copy,PartialEq,Eq)]
enum CaptionAction { Minimize, ToggleMaximize, Close }

fn background(light:bool)->u32 { if light{0xFFDEE5F0}else{0xFF0B0B0D} }
fn foreground(light:bool)->u32 { if light{0xFF202124}else{0xFFF0F0F2} }
fn label(action:CaptionAction,maximized:bool)->(&'static str,&'static str){
    match action{
        CaptionAction::Minimize=>("─","최소화"),
        CaptionAction::ToggleMaximize if maximized=>("❐","이전 크기로 복원"),
        CaptionAction::ToggleMaximize=>("□","최대화"),
        CaptionAction::Close=>("×","닫기"),
    }
}

fn paint_button(button:&LabelButton,action:CaptionAction,light:bool){
    let status=button.state();
    let hot=status==ButtonState::HOVERED||status==ButtonState::PRESSED;
    let color=if hot&&action==CaptionAction::Close{0xFFC42B1C}
        else if status==ButtonState::PRESSED{if light{0xFFCDD2DA}else{0xFF38383D}}
        else if hot{if light{0xFFE5E8EC}else{0xFF29292D}}
        else{background(light)};
    if button.background_color()!=color{button.set_background_color(color);}
    button.set_enabled_text_colors(if hot&&action==CaptionAction::Close{0xFFFFFFFF}else{foreground(light)});
}

wrap_button_delegate! {
    struct CaptionButton {state:Weak<State>,action:CaptionAction,light:Shared<Cell<bool>>}
    impl ViewDelegate {
        fn preferred_size(&self,_view:Option<&mut View>)->Size{Size{width:BUTTON_WIDTH,height:BAR_HEIGHT}}
    }
    impl ButtonDelegate {
        fn on_button_pressed(&self,_button:Option<&mut Button>){
            // Run after the Views event callback: closing a window can
            // synchronously destroy its entire button/overlay hierarchy.
            let mut task=ApplyCaption::new(self.state.clone(),self.action);
            if post_task(ThreadId::UI,Some(&mut task))==0{
                chrome_bridge::trace("caption-native: action dispatch failed");
            }
        }
        fn on_button_state_changed(&self,button:Option<&mut Button>){
            if let Some(b)=button.and_then(|b|b.as_label_button()){
                paint_button(&b,self.action,self.light.get());
            }
        }
    }
}

wrap_task! {
    struct ApplyCaption {state:Weak<State>,action:CaptionAction}
    impl Task {
        fn execute(&self){
            let Some(s)=self.state.upgrade()else{return;};
            let window=s.window.borrow().clone();
            let Some(w)=window else{return;};
            if w.is_valid()==0||w.is_fullscreen()!=0{return;}
            match self.action{
                CaptionAction::Minimize=>{chrome_bridge::trace("caption-native: minimize requested");w.minimize();},
                CaptionAction::ToggleMaximize=>{
                    if w.is_maximized()!=0{
                        chrome_bridge::trace("caption-native: restore requested");w.restore();
                    }else{
                        chrome_bridge::trace("caption-native: maximize requested");w.maximize();
                    }
                },
                CaptionAction::Close=>{chrome_bridge::trace("caption-native: close requested");w.close();return;},
            }
            s.sync_chrome();
        }
    }
}

wrap_panel_delegate! {
    struct CaptionPanel {}
    impl ViewDelegate{
        fn preferred_size(&self,_view:Option<&mut View>)->Size{Size{width:BAR_WIDTH,height:BAR_HEIGHT}}
    }
    impl PanelDelegate{}
}

pub(super) struct NativeCaption {
    overlay:OverlayController,
    panel:Panel,
    buttons:Vec<(CaptionAction,LabelButton)>,
    light:Shared<Cell<bool>>,
    maximized:Cell<bool>,
    last_geometry:RefCell<String>,
}

impl NativeCaption {
    pub(super) fn install(state:&Shared<State>,window:&Window,light:bool)->Option<Self>{
        let mut delegate=CaptionPanel::new();
        let panel=panel_create(Some(&mut delegate))?;
        panel.set_background_color(background(light));
        let layout=panel.set_to_box_layout(Some(&BoxLayoutSettings{
            horizontal:1,cross_axis_alignment:AxisAlignment::STRETCH,..Default::default()
        }))?;
        let current=Shared::new(Cell::new(light));
        let mut buttons=Vec::with_capacity(3);
        for action in [CaptionAction::Minimize,CaptionAction::ToggleMaximize,CaptionAction::Close]{
            let mut delegate=CaptionButton::new(Shared::downgrade(state),action,current.clone());
            let (text,name)=label(action,false);
            let button=label_button_create(Some(&mut delegate),Some(&CefString::from(text)))?;
            let size=Size{width:BUTTON_WIDTH,height:BAR_HEIGHT};
            button.set_minimum_size(Some(&size));button.set_maximum_size(Some(&size));
            button.set_font_list(Some(&CefString::from("Segoe UI Symbol, 16px")));
            button.set_horizontal_alignment(HorizontalAlignment::CENTER);
            button.set_tooltip_text(Some(&CefString::from(name)));
            button.set_accessible_name(Some(&CefString::from(name)));
            // Native non-activating overlay leaves site/address focus intact.
            button.set_focusable(0);button.set_ink_drop_enabled(0);
            paint_button(&button,action,light);
            let mut view=View::from(&button);
            panel.add_child_view(Some(&mut view));
            layout.set_flex_for_view(Some(&mut view),1);
            buttons.push((action,button));
        }
        // CEF overlays have native hit testing and higher z-order than all
        // earlier BrowserViews. No page/renderer request can activate them.
        let overlay=window.add_overlay_view(Some(&mut View::from(&panel)),DockingMode::TOP_RIGHT,0)?;
        overlay.set_insets(Some(&Insets{top:4,left:0,bottom:0,right:0}));
        overlay.size_to_preferred_size();
        overlay.set_visible(1);
        chrome_bridge::trace("caption-native: overlay installed");
        Some(Self{overlay,panel,buttons,light:current,maximized:Cell::new(false),last_geometry:RefCell::new(String::new())})
    }

    pub(super) fn sync(&self,window:&Window,light:bool,full:bool){
        if self.overlay.is_valid()==0||window.is_valid()==0{return;}
        let show=!full&&window.is_fullscreen()==0;
        if (self.overlay.is_visible()!=0)!=show{self.overlay.set_visible(i32::from(show));}
        if self.light.replace(light)!=light{
            self.panel.set_background_color(background(light));
            for (action,button) in &self.buttons{paint_button(button,*action,light);}
        }
        let maximized=window.is_maximized()!=0;
        if self.maximized.replace(maximized)!=maximized{
            let button=&self.buttons[1].1;
            let (text,name)=label(CaptionAction::ToggleMaximize,maximized);
            button.set_text(Some(&CefString::from(text)));
            button.set_tooltip_text(Some(&CefString::from(name)));
            button.set_accessible_name(Some(&CefString::from(name)));
        }
        if !show||window.is_minimized()!=0||std::env::var_os("HWIGOAT_CHROME_DIAGNOSTICS").is_none(){return;}
        // A read-only diagnostic derived from native Views geometry. Test
        // drivers must use actual OS mouse input, not call these actions.
        let rect=self.overlay.bounds_in_screen();
        if rect.width<=0||rect.height<=0{return;}
        let mut lines=Vec::with_capacity(3);
        for (action,button) in &self.buttons{
            let r=button.bounds();
            if r.width<=0||r.height<=0{return;}
            let point=Point{x:rect.x+r.x+r.width/2,y:rect.y+r.y+r.height/2};
            #[cfg(target_os="windows")]
            let point=display_convert_screen_point_to_pixels(Some(&point));
            let mode=match action{
                CaptionAction::Minimize=>"minimize",
                CaptionAction::ToggleMaximize if maximized=>"restore",
                CaptionAction::ToggleMaximize=>"maximize",
                CaptionAction::Close=>"close",
            };
            lines.push(format!("caption-native: {mode} x={} y={}",point.x,point.y));
        }
        let next=lines.join("\n");
        if self.last_geometry.borrow().as_str()!=next{
            self.last_geometry.replace(next.clone());
            chrome_bridge::trace(&next);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn caption_reservation_and_state_labels_are_consistent(){
        assert_eq!(BAR_WIDTH,138);
        assert_eq!(label(CaptionAction::ToggleMaximize,false).1,"최대화");
        assert_eq!(label(CaptionAction::ToggleMaximize,true).1,"이전 크기로 복원");
        assert_ne!(background(false),foreground(false));
    }
}
