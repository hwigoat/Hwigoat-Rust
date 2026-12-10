//! Native, window-local recent downloads panel. It never participates in page layout.
use super::{DownloadOperation, Shared, State, TabId, chrome_bridge};
use cef::*;
use std::{cell::Cell, rc::Weak};

const WIDTH: i32 = 436;
const MARGIN: i32 = 8;
const ROWS: usize = 5;

#[derive(Clone, Copy)]
enum Command { Close, All, Pause, Resume, Cancel, Reveal }

impl Command {
    fn name(self) -> &'static str {
        match self {
            Self::Close => "download_preview_close", Self::All => "open_downloads",
            Self::Pause => "download_pause", Self::Resume => "download_resume",
            Self::Cancel => "download_cancel", Self::Reveal => "download_reveal",
        }
    }
}

wrap_task! {
    struct Invoke { state: Weak<State>, tab: TabId, id: u32, command: Command }
    impl Task {
        fn execute(&self) {
            if let Some(state) = self.state.upgrade() {
                state.recent_action(self.tab,self.id,self.command.name());
            }
        }
    }
}

wrap_button_delegate! {
    struct Control { state: Weak<State>, target: Shared<Cell<(TabId,u32)>>, command: Shared<Cell<Command>> }
    impl ViewDelegate {
        fn preferred_size(&self, _view:Option<&mut View>) -> Size { Size{width:64,height:28} }
    }
    impl ButtonDelegate {
        fn on_button_pressed(&self, _button:Option<&mut Button>) {
            let (tab,id) = self.target.get();
            let mut task = Invoke::new(self.state.clone(),tab,id,self.command.get());
            let _ = post_task(ThreadId::UI,Some(&mut task));
        }
    }
}

struct Row {
    panel: Panel,
    title: LabelButton,
    primary: LabelButton,
    primary_command: Shared<Cell<Command>>,
    cancel: LabelButton,
    target: Shared<Cell<(TabId,u32)>>,
}

pub(super) struct RecentDownloads {
    panel: Panel,
    overlay: OverlayController,
    rows: Vec<Row>,
    header: LabelButton,
    close: LabelButton,
    all: LabelButton,
    target: Shared<Cell<(TabId,u32)>>,
    light: Cell<Option<bool>>,
}

fn button(state:&Shared<State>, target:&Shared<Cell<(TabId,u32)>>, command:Command, text:&str)
-> Option<(LabelButton,Shared<Cell<Command>>)> {
    let command=Shared::new(Cell::new(command));
    let mut delegate=Control::new(Shared::downgrade(state),target.clone(),command.clone());
    let button=label_button_create(Some(&mut delegate),Some(&CefString::from(text)))?;
    button.set_accessible_name(Some(&CefString::from(text)));
    Some((button,command))
}

fn text(button:&LabelButton,value:&str) {
    if CefString::from(&button.text()).to_string()!=value {
        button.set_text(Some(&CefString::from(value)));
        button.set_accessible_name(Some(&CefString::from(value)));
    }
}

fn button_style(button:&LabelButton,light:bool,surface:bool) {
    let (fg,bg)=match (light,surface) {
        (true,true)=>(0xff202124,0xfff4f5f7), (true,false)=>(0xff202124,0xffe6e9ee),
        (false,true)=>(0xfff2f2f4,0xff151515), (false,false)=>(0xfff2f2f4,0xff303036),
    };
    button.set_enabled_text_colors(fg);
    button.set_background_color(bg);
}

fn bounds(width:i32,height:i32,anchor_y:i32)->Option<Rect> {
    let width=WIDTH.min(width.saturating_sub(2*MARGIN));
    let y=anchor_y.saturating_sub(8).max(0);
    let height=height.saturating_sub(y).saturating_sub(MARGIN).min(236);
    if width < 248 || height < 80 { return None; }
    Some(Rect{x:0,y,width,height})
}

impl RecentDownloads {
    pub(super) fn install(state:&Shared<State>, window:&Window)->Option<Self> {
        let panel=panel_create(None)?;
        let outer=panel.set_to_box_layout(Some(&BoxLayoutSettings{
            cross_axis_alignment:AxisAlignment::STRETCH,inside_border_horizontal_spacing:8,
            inside_border_vertical_spacing:5,between_child_spacing:2,..Default::default()
        }))?;
        let target=Shared::new(Cell::new((0,0)));
        let (header,_)=button(state,&target,Command::Close,"최근 다운로드")?;
        header.set_focusable(0);
        header.set_horizontal_alignment(HorizontalAlignment::LEFT);
        let (close,_)=button(state,&target,Command::Close,"닫기")?;
        let (all,_)=button(state,&target,Command::All,"모든 다운로드")?;
        let line=|panel:&Panel, title:&LabelButton, right:&[&LabelButton]|->Option<()>{
            let p=panel_create(None)?;
            let l=p.set_to_box_layout(Some(&BoxLayoutSettings{
                horizontal:1,cross_axis_alignment:AxisAlignment::STRETCH,between_child_spacing:4,..Default::default()
            }))?;
            let mut view=View::from(title);
            p.add_child_view(Some(&mut view));
            l.set_flex_for_view(Some(&mut view),1);
            for b in right { p.add_child_view(Some(&mut View::from(*b))); }
            panel.add_child_view(Some(&mut View::from(&p)));
            Some(())
        };
        line(&panel,&header,&[&close])?;
        let mut rows=Vec::with_capacity(ROWS);
        for _ in 0..ROWS {
            let p=panel_create(None)?;
            let target=Shared::new(Cell::new((0,0)));
            let (title,_)=button(state,&target,Command::Close,"")?;
            title.set_focusable(0);
            title.set_horizontal_alignment(HorizontalAlignment::LEFT);
            let (primary,primary_command)=button(state,&target,Command::Pause,"일시정지")?;
            let (cancel,_)=button(state,&target,Command::Cancel,"취소")?;
            line(&p,&title,&[&primary,&cancel])?;
            p.set_to_fill_layout();
            panel.add_child_view(Some(&mut View::from(&p)));
            rows.push(Row{panel:p,title,primary,primary_command,cancel,target});
        }
        panel.add_child_view(Some(&mut View::from(&all)));
        let _=outer;
        let overlay=window.add_overlay_view(Some(&mut View::from(&panel)),DockingMode::CUSTOM,1)?;
        overlay.set_visible(0);
        Some(Self{panel,overlay,rows,header,close,all,target,light:Cell::new(None)})
    }

    pub(super) fn destroy(&self) {
        if self.overlay.is_valid()!=0 { self.overlay.destroy(); }
    }

    pub(super) fn hide(&self) {
        if self.overlay.is_valid()!=0 && self.overlay.is_visible()!=0 {
            self.overlay.set_visible(0);
            chrome_bridge::trace("recent-native: hidden");
        }
    }

    pub(super) fn show(&self,state:&State,window:&Window,tab:TabId,light:bool,anchor_y:i32,anchor_x:Option<i32>)->bool {
        if self.overlay.is_valid()==0 || window.is_minimized()!=0 { return false; }
        let size=window.size();
        let Some(mut r)=bounds(size.width,size.height,anchor_y) else { return false; };
        r.x=anchor_x.map(|x|(x-r.width).clamp(MARGIN,(size.width-r.width-MARGIN).max(MARGIN))).unwrap_or(size.width-r.width-MARGIN);
        self.target.set((tab,0));
        if self.light.replace(Some(light))!=Some(light) {
            self.panel.set_background_color(if light{0xfff4f5f7}else{0xff151515});
            button_style(&self.header,light,true); button_style(&self.close,light,false); button_style(&self.all,light,false);
            for row in &self.rows {
                button_style(&row.title,light,true);button_style(&row.primary,light,false);button_style(&row.cancel,light,false);
            }
        }
        let private=state.policy_private(tab);
        let fit=((r.height-68)/30).clamp(0,ROWS as i32) as usize;
        let downloads=state.downloads.borrow();
        let mut entries=downloads.entries.iter().rev().take(if private{0}else{fit});
        let mut visible=0;
        for row in &self.rows {
            let Some((&id,d))=entries.next() else {row.panel.set_visible(0);continue;};
            visible+=1;
            row.target.set((tab,id));
            let label=match d.status {
                "Complete"=>"완료", "Canceled"=>"취소됨", "Interrupted"=>"중단됨", "Paused"=>"일시정지",
                _=>"다운로드 중",
            };
            let name:String=d.name.chars().take(25).collect();
            let percent=d.percent.map(|p|format!(" {p}%")).unwrap_or_default();
            text(&row.title,&format!("{name} · {label}{percent}"));
            row.title.set_tooltip_text(Some(&CefString::from(d.name.as_str())));
            let primary=if d.supports(DownloadOperation::Resume) {Some((Command::Resume,"재개"))}
                else if d.supports(DownloadOperation::Pause) {Some((Command::Pause,"일시정지"))}
                else if d.completed_path.is_some() {Some((Command::Reveal,"폴더에서 보기"))}
                else {None};
            if let Some((cmd,label))=primary {row.primary_command.set(cmd);text(&row.primary,label);}
            row.primary.set_visible(i32::from(primary.is_some()));
            row.cancel.set_visible(i32::from(d.supports(DownloadOperation::Cancel)));
            row.panel.set_visible(1);
        }
        text(&self.header,if private{"시크릿 다운로드"}else if visible==0{"최근 다운로드 없음"}else{"최근 다운로드"});
        drop(downloads);
        r.height=(68+30*visible as i32).min(r.height);
        let was_visible=self.overlay.is_visible()!=0;
        let old=self.overlay.bounds();
        if (r.x,r.y,r.width,r.height)!=(old.x,old.y,old.width,old.height) {
            self.overlay.set_bounds(Some(&r));
        }
        if !was_visible {
            self.overlay.set_visible(1);
            self.close.request_focus();
            chrome_bridge::trace("recent-native: shown");
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn recent_bounds_fit_client_and_leave_room_for_controls(){
        let r=bounds(1200,800,88).unwrap();
        assert_eq!((r.y,r.width,r.height),(80,436,236));
        let r=bounds(320,200,88).unwrap();
        assert_eq!((r.width,r.height),(304,112));
        assert!(bounds(250,200,88).is_none());
        assert!(bounds(320,150,88).is_none());
    }
}
