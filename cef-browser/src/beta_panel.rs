//! Native Views chrome. This is not HTML and receives no messages from page scripts.
use super::{Action, State, beta_downloads::Operation};
use cef::*;
use std::{
    cell::{Cell, RefCell},
    collections::BTreeMap,
    rc::Rc,
};

#[derive(Clone, Copy, Eq, PartialEq)]
pub(super) enum Section {
    Settings,
    Bookmarks,
    History,
    Downloads,
    Tabs,
}

#[derive(Default)]
pub(super) struct NativePanel {
    pub(super) section: Cell<Option<Section>>,
    pub(super) root: RefCell<Option<Panel>>,
    download_button: RefCell<Option<LabelButton>>,
    download_rows: RefCell<Option<Panel>>,
    download_row_views: RefCell<BTreeMap<u32, Panel>>,
    download_empty: RefCell<Option<LabelButton>>,
    download_labels: RefCell<BTreeMap<u32, LabelButton>>,
    download_actions: RefCell<BTreeMap<u32, Vec<(LabelButton, Operation, bool)>>>,
    reveal_buttons: RefCell<BTreeMap<u32, (LabelButton, bool, bool)>>,
    update_label: RefCell<Option<LabelButton>>,
    check_update_button: RefCell<Option<LabelButton>>,
    update_unavailable: Cell<Option<&'static str>>,
    restart_button: RefCell<Option<LabelButton>>,
    clear_armed: Cell<bool>,
    search_field: RefCell<Option<Textfield>>,
    visible_links: RefCell<Vec<String>>,
}

fn line(state:&State,text: &str) -> Option<LabelButton> {
    let control = label_button_create(None, Some(&CefString::from(text)))?;
    control.set_enabled(0);
    state.style_native_button(&control,None);
    Some(control)
}

fn append(panel: &Panel, label: &LabelButton) {
    panel.add_child_view(Some(&mut View::from(label)));
}

fn heading(state:&State,panel: &Panel, text: &str) {
    if let Some(label) = line(state,text) {
        append(panel, &label);
    }
}

fn abbr(text: &str) -> String {
    text.chars()
        .filter(|ch| !ch.is_control())
        .take(84)
        .collect()
}

impl NativePanel {
    pub(super) fn install_buttons(&self, state: &Rc<State>, toolbar: &Panel, fixture: bool) {
        if !fixture {
            super::append_button(state, toolbar, "시크릿", Action::AddPrivate);
            super::append_button(
                state,
                toolbar,
                "즐겨찾기",
                Action::Panel(Section::Bookmarks),
            );
            super::append_button(state, toolbar, "기록", Action::Panel(Section::History));
            super::append_button(state, toolbar, "설정", Action::Panel(Section::Settings));
        }
        let mut delegate =
            super::ToolbarButton::new(state.clone(), if fixture {Action::Panel(Section::Downloads)} else {Action::ToggleRecentDownloads});
        let button = label_button_create(Some(&mut delegate), Some(&CefString::from("다운로드")));
        if let Some(button) = button {
            state.style_native_button(&button,None);
            append(toolbar, &button);
            self.download_button.replace(Some(button));
        }
    }

    pub(super) fn style_download_button(&self,state:&State){if let Some(button)=self.download_button.borrow().as_ref(){state.style_native_button(button,None);}}

    pub(super) fn download_anchor(&self)->Option<(Option<i32>,i32)> {
        let button=self.download_button.borrow().clone()?;
        let size=button.size();
        let mut point=Point{x:size.width,y:size.height};
        if button.convert_point_to_window(Some(&mut point))==0{return None;}
        Some((Some(point.x),point.y+8))
    }

    pub(super) fn release_details(&self) {
        let root=self.root.borrow().clone();
        self.download_rows.borrow_mut().take();
        self.download_row_views.borrow_mut().clear();
        self.download_empty.borrow_mut().take();
        self.download_labels.borrow_mut().clear();
        self.download_actions.borrow_mut().clear();
        self.reveal_buttons.borrow_mut().clear();
        self.update_label.borrow_mut().take();
        self.check_update_button.borrow_mut().take();
        self.update_unavailable.set(None);
        self.restart_button.borrow_mut().take();
        self.visible_links.borrow_mut().clear();
        self.search_field.borrow_mut().take();
        if let Some(root)=root { root.remove_all_child_views(); }
    }

    pub(super) fn focus_tab_search(&self) {
        if self.section.get()!=Some(Section::Tabs){return;}
        let field=self.search_field.borrow().clone();
        if let Some(field)=field{field.request_focus();}
    }

    pub(super) fn paint(&self, state: &Rc<State>, section: Section) {
        let Some(root) = self.root.borrow().clone() else {
            return;
        };
        self.release_details();

        let Some(scroll) = scroll_view_create(None) else {
            return;
        };
        let Some(rows) = panel_create(None) else {
            return;
        };
        rows.set_to_box_layout(Some(&BoxLayoutSettings {
            horizontal: 0,
            cross_axis_alignment: AxisAlignment::START,
            inside_border_horizontal_spacing: 20,
            inside_border_vertical_spacing: 16,
            between_child_spacing: 5,
            ..Default::default()
        }));
        if state.native_theme_enabled(){let bg=if state.native_light(){0xfff7f8fa}else{0xff101010};rows.set_background_color(bg);scroll.set_background_color(bg);}
        scroll.set_content_view(Some(&mut View::from(&rows)));
        root.add_child_view(Some(&mut View::from(&scroll)));
        super::append_button(state, &rows, "웹페이지로 돌아가기", Action::ClosePanel);
        match section {
            Section::Settings => {
                heading(state,&rows, "Hwigoat Rust 1.3.0 · 통합 CEF · 설정");
                heading(state,&rows,&state.work_status());
                let names=if state.window_active(super::MAIN_WINDOW).is_some_and(|tab|!state.policy_private(tab)) {
                    state.work_names()
                } else {
                    Vec::new()
                };
                state.work_choices.replace(names.clone());
                for (i,name) in names.iter().enumerate(){super::append_button(state,&rows,&format!("작업본 다시 열기: {name}"),Action::OpenWork(i));}
                let (light, restore, startup, home) = state.profile.borrow().as_ref().map_or(
                    (true, false, false, String::new()),
                    |p| {
                        (
                            p.saved.light,
                            p.restore_enabled(),
                            p.saved.auto_update,
                            p.home().map(abbr).unwrap_or_default(),
                        )
                    },
                );
                super::append_button(
                    state,
                    &rows,
                    if light {
                        "어두운 브라우저 테두리로 전환"
                    } else {
                        "밝은 브라우저 테두리로 전환"
                    },
                    Action::ToggleTheme,
                );
                super::append_button(
                    state,
                    &rows,
                    if restore {
                        "시작 시 탭 복원 끄기"
                    } else {
                        "시작 시 탭 복원 켜기"
                    },
                    Action::ToggleRestore,
                );
                super::append_button(state, &rows, "현재 페이지를 홈으로 설정", Action::SetHome);
                if !home.is_empty() {
                    heading(state,&rows, &format!("홈: {home}"));
                    super::append_button(state, &rows, "홈 설정 지우기", Action::ClearHome);
                }
                super::append_button(
                    state,
                    &rows,
                    if startup {
                        "시작 시 업데이트 확인 끄기"
                    } else {
                        "시작 시 업데이트 확인 켜기"
                    },
                    Action::ToggleAutoUpdate,
                );
                if let Some(label) = line(state,"") {
                    append(&rows, &label);
                    self.update_label.replace(Some(label));
                }
                self.update_unavailable.set(state.update.borrow().unavailable_reason());
                let mut check = super::ToolbarButton::new(state.clone(), Action::CheckUpdate);
                if let Some(button) = label_button_create(
                    Some(&mut check),
                    Some(&CefString::from("서명된 개발판 업데이트 확인")),
                ) {
                    state.style_native_button(&button,None);
                    append(&rows, &button);
                    self.check_update_button.replace(Some(button));
                }
                let mut delegate = super::ToolbarButton::new(state.clone(), Action::RestartUpdate);
                if let Some(button) = label_button_create(
                    Some(&mut delegate),
                    Some(&CefString::from("업데이트 적용 후 다시 시작")),
                ) {
                    append(&rows, &button);
                    self.restart_button.replace(Some(button));
                }
                self.refresh_update(state);
                heading(state,
                    &rows,
                    match state.profile.borrow().as_ref() {
                        Some(p) if p.is_preview() => "미리보기 전용 CEF 프로필 · 기존 WebView2 데이터는 가져오지 않습니다.",
                        Some(_) => "설치용 CEF 프로필 · 기존 세션 정보는 조건에 따라 가져오며, WebView2 사이트 데이터는 별도로 유지됩니다.",
                        None => "CEF 프로필을 사용할 수 없습니다.",
                    },
                );
            }
            Section::Bookmarks | Section::History => {
                let history = section == Section::History;
                heading(state,
                    &rows,
                    if history {
                        "방문 기록"
                    } else {
                        "즐겨찾기"
                    },
                );
                if history {
                    if self.clear_armed.get() {
                        super::append_button(
                            state,
                            &rows,
                            "확인: 이 개발판의 방문 기록 삭제",
                            Action::ClearHistory,
                        );
                    } else {
                        super::append_button(
                            state,
                            &rows,
                            "방문 기록 지우기…",
                            Action::ArmHistoryClear,
                        );
                    }
                } else {
                    super::append_button(
                        state,
                        &rows,
                        "현재 페이지 즐겨찾기 추가 / 제거",
                        Action::BookmarkActive,
                    );
                }
                let profile = state.profile.borrow();
                if let Some(profile) = profile.as_ref() {
                    let entries = if history {
                        &profile.saved.history
                    } else {
                        &profile.saved.bookmarks
                    };
                    if entries.is_empty() {
                        heading(state,&rows, "아직 항목이 없습니다.");
                    }
                    for (i, entry) in entries.iter().take(30).enumerate() {
                        self.visible_links.borrow_mut().push(entry.url.clone());
                        let label = if entry.title.is_empty() {
                            abbr(&entry.url)
                        } else {
                            format!("{} · {}", abbr(&entry.title), abbr(&entry.url))
                        };
                        let action = if history {
                            Action::OpenHistory(i)
                        } else {
                            Action::OpenBookmark(i)
                        };
                        super::append_button(state, &rows, &label, action);
                        if !history {
                            super::append_button(
                                state,
                                &rows,
                                "이 즐겨찾기 제거",
                                Action::RemoveBookmark(i),
                            );
                        }
                    }
                }
            }
            Section::Tabs => {
                if !state.native_theme_enabled(){return;}
                let Some(active)=state.window_active(super::MAIN_WINDOW) else{return;};
                let private=state.policy_private(active);
                heading(state,&rows,"현재 창 탭 검색");
                let Some(results)=panel_create(None) else{return;};
                results.set_to_box_layout(Some(&BoxLayoutSettings{horizontal:0,cross_axis_alignment:AxisAlignment::START,between_child_spacing:5,..Default::default()}));
                let entries:Vec<_>={
                    let tabs=state.tabs.borrow();
                    let captions=state.captions.borrow();
                    tabs.iter().filter(|(id,_)|!state.detached.borrow().contains_key(id)&&state.policy_private(*id)==private)
                        .map(|(id,t)|(id,captions.get(&id).cloned().unwrap_or_else(||t.url.host_str().unwrap_or("새 탭").to_owned()),t.url.as_str().to_owned())).collect()
                };
                let mut matches=Vec::new();
                for (id,title,url) in entries {
                    let label=format!("{}{} · {}",if id==active{"현재 · "}else{""},abbr(&title),abbr(&url));
                    let mut delegate=super::ToolbarButton::new(state.clone(),Action::SelectNativeSearch(id,private));
                    if let Some(button)=label_button_create(Some(&mut delegate),Some(&CefString::from(label.as_str()))){
                        state.style_native_button(&button,Some(id==active));
                        append(&results,&button);
                        matches.push((format!("{title} {url}").to_lowercase(),button,id));
                    }
                }
                let mut delegate=TabSearchField::new(results.clone(),matches,Rc::downgrade(state),private);
                if let Some(field)=textfield_create(Some(&mut delegate)){
                    field.set_placeholder_text(Some(&CefString::from("제목 또는 주소 검색")));
                    field.set_accessible_name(Some(&CefString::from("탭 검색")));
                    rows.add_child_view(Some(&mut View::from(&field)));
                    self.search_field.replace(Some(field));
                }
                rows.add_child_view(Some(&mut View::from(&results)));
                if !private {
                    heading(state,&rows,"최근 닫은 일반 탭");
                    let closed=state.closed_tabs.borrow();
                    if closed.entries.is_empty(){heading(state,&rows,"최근 닫은 탭이 없습니다.");}
                    else if state.tabs.borrow().iter().count()>=super::MAX_TABS {
                        heading(state,&rows,"탭 상한에 도달했습니다.");
                    } else {
                        for (id,entry) in closed.entries.iter().rev(){
                            if !super::beta_profile::durable_site(&entry.url){continue;}
                            let label=format!("복원: {}",abbr(&entry.url));
                            super::append_button(state,&rows,&label,Action::RestoreNativeClosed(*id));
                        }
                    }
                }
            }
            Section::Downloads => {
                heading(state,&rows, "이 앱 실행 중 받은 파일 · 다운로드");
                if state.native_theme_enabled() && state.window_active(super::MAIN_WINDOW).is_some_and(|id|!state.policy_private(id)) {
                    super::append_button(state,&rows,"완료·취소된 다운로드 기록 지우기",Action::ClearNativeFinishedDownloads);
                }
                if let Some(list)=panel_create(None) {
                    list.set_to_box_layout(Some(&BoxLayoutSettings{horizontal:0,cross_axis_alignment:AxisAlignment::START,between_child_spacing:5,..Default::default()}));
                    rows.add_child_view(Some(&mut View::from(&list)));
                    self.download_rows.replace(Some(list));
                    self.sync_download_rows(state);
                }
            }
        }
        root.layout();
    }

    // Reconcile only the visible IDs. Existing row controls retain identity and focus.
    fn sync_download_rows(&self,state:&Rc<State>) {
        let Some(list)=self.download_rows.borrow().clone() else{return;};
        let records=state.downloads.borrow();
        let ids:Vec<u32>=records.entries.keys().rev().take(20).copied().collect();
        let stale:Vec<u32>=self.download_row_views.borrow().keys().filter(|id|!ids.contains(id)).copied().collect();
        let mut changed=false;
        for id in stale {
            if let Some(row)=self.download_row_views.borrow_mut().remove(&id){list.remove_child_view(Some(&mut View::from(&row)));changed=true;}
            self.download_labels.borrow_mut().remove(&id);
            self.download_actions.borrow_mut().remove(&id);
            self.reveal_buttons.borrow_mut().remove(&id);
        }
        if ids.is_empty(){
            if self.download_empty.borrow().is_none(){
                if let Some(label)=line(state,"아직 받은 파일이 없습니다."){append(&list,&label);self.download_empty.replace(Some(label));changed=true;}
            }
        }else if let Some(label)=self.download_empty.borrow_mut().take(){
            list.remove_child_view(Some(&mut View::from(&label)));changed=true;
        }
        let mut index=0;
        for id in ids {
            if self.download_row_views.borrow().contains_key(&id){index+=1;continue;}
            let Some(entry)=records.entries.get(&id)else{continue;};
            let Some(row)=panel_create(None)else{continue;};
            row.set_to_box_layout(Some(&BoxLayoutSettings{horizontal:0,cross_axis_alignment:AxisAlignment::START,between_child_spacing:5,..Default::default()}));
            if let Some(label)=line(state,&download_text(entry)){append(&row,&label);self.download_labels.borrow_mut().insert(id,label);}
            let mut delegate=super::ToolbarButton::new(state.clone(),Action::RevealNativeDownload(id));
            if let Some(button)=label_button_create(Some(&mut delegate),Some(&CefString::from("폴더에서 보기"))){
                state.style_native_button(&button,None);
                let complete=entry.status=="Complete";
                let available=entry.revealable();
                button.set_enabled(i32::from(available && state.window_active(super::MAIN_WINDOW).is_some_and(|tab|!state.policy_private(tab))));
                append(&row,&button);
                self.reveal_buttons.borrow_mut().insert(id,(button,complete,available));
            }
            let allowed=state.window_active(super::MAIN_WINDOW).is_some_and(|tab|!state.policy_private(tab));
            let mut actions=Vec::new();
            for (label,op) in [("일시 정지",Operation::Pause),("계속",Operation::Resume),("취소",Operation::Cancel)]{
                let mut delegate=super::ToolbarButton::new(state.clone(),Action::NativeDownload(id,op));
                if let Some(button)=label_button_create(Some(&mut delegate),Some(&CefString::from(label))){
                    state.style_native_button(&button,None);
                    let enabled=allowed && entry.supports(op);
                    button.set_enabled(i32::from(enabled));
                    append(&row,&button);
                    actions.push((button,op,enabled));
                }
            }
            self.download_actions.borrow_mut().insert(id,actions);
            list.add_child_view_at(Some(&mut View::from(&row)),index);
            self.download_row_views.borrow_mut().insert(id,row);
            index+=1;
            changed=true;
        }
        if changed{list.layout();if let Some(root)=self.root.borrow().as_ref(){root.layout();}}
    }

    pub(super) fn disable_reveal(&self,id:u32) {
        if let Some((button,_,available))=self.reveal_buttons.borrow_mut().get_mut(&id) {
            *available=false;
            button.set_enabled(0);
        }
    }

    pub(super) fn refresh_downloads(&self, state: &Rc<State>) {
        if self.section.get()==Some(Section::Downloads) && state.chrome.borrow().is_none()
            && state.window_active(super::MAIN_WINDOW).is_some_and(|tab|!state.policy_private(tab)) {
            self.sync_download_rows(state);
        }
        let records = state.downloads.borrow();
        if let Some(button) = self.download_button.borrow().as_ref() {
            let active = records.entries.values().filter(|item| item.active).count();
            let text = if active == 0 {
                "다운로드".to_owned()
            } else {
                format!("다운로드 ({active})")
            };
            button.set_text(Some(&CefString::from(text.as_str())));
        }
        let allowed=state.window_active(super::MAIN_WINDOW).is_some_and(|tab|!state.policy_private(tab));
        for (id, (button, was_complete, available)) in self.reveal_buttons.borrow_mut().iter_mut() {
            let entry=records.entries.get(id);
            let complete=entry.is_some_and(|d|d.status=="Complete");
            if complete && !*was_complete { *available=entry.is_some_and(|d|d.revealable()); }
            if !complete { *available=false; }
            *was_complete=complete;
            button.set_enabled(i32::from(allowed && *available));
        }
        for (id, actions) in self.download_actions.borrow_mut().iter_mut() {
            for (button, op, previous) in actions {
                let enabled=allowed && records.entries.get(id).is_some_and(|entry|entry.supports(*op));
                if enabled != *previous {
                    button.set_enabled(i32::from(enabled));
                    *previous=enabled;
                }
            }
        }
        for (id, label) in self.download_labels.borrow().iter() {
            if let Some(item) = records.entries.get(id) {
                label.set_text(Some(&CefString::from(download_text(item).as_str())));
            }
        }
    }

    pub(super) fn refresh_update(&self, state: &State) {
        if self.section.get() != Some(Section::Settings) { return; }
        let update = state.update.borrow();
        let snapshot = update.snapshot();
        let preview = state.fixture_origin.is_none() && state.chrome.borrow().is_none()
            && state.profile.borrow().as_ref().is_some_and(super::beta_profile::Profile::is_preview);
        let reason = if !preview {
            Some("이 프로필에서는 개발판 업데이트를 사용할 수 없습니다.")
        } else {
            self.update_unavailable.get()
        };
        let busy = update.is_checking();
        let available = reason.is_none() && !busy;
        if let Some(label) = self.update_label.borrow().as_ref() {
            let status = if busy || snapshot.can_restart() {
                match reason {
                    Some(reason) => format!("{} · {reason}", snapshot.status),
                    None => snapshot.status.clone(),
                }
            } else if let Some(reason) = reason {
                reason.to_owned()
            } else if snapshot.phase == super::beta_update::UpdatePhase::Unavailable {
                format!("{} · 업데이트 확인을 다시 시도할 수 있습니다.", snapshot.status)
            } else {
                snapshot.status.clone()
            };
            label.set_text(Some(&CefString::from(format!("자동 패치 상태 · {status}").as_str())));
        }
        if let Some(button) = self.check_update_button.borrow().as_ref() {
            button.set_enabled(i32::from(available));
        }
        if let Some(button) = self.restart_button.borrow().as_ref() {
            button.set_enabled(i32::from(available && snapshot.can_restart()));
        }
    }

    pub(super) fn link_at(&self, index: usize) -> Option<String> {
        self.visible_links.borrow().get(index).cloned()
    }

    pub(super) fn arm_clear(&self, yes: bool) {
        self.clear_armed.set(yes);
    }

    pub(super) fn clear(&self) {
        self.download_rows.borrow_mut().take();
        self.download_row_views.borrow_mut().clear();
        self.download_empty.borrow_mut().take();
        self.download_labels.borrow_mut().clear();
        self.download_actions.borrow_mut().clear();
        self.reveal_buttons.borrow_mut().clear();
        self.download_button.borrow_mut().take();
        self.update_label.borrow_mut().take();
        self.check_update_button.borrow_mut().take();
        self.update_unavailable.set(None);
        self.restart_button.borrow_mut().take();
        self.root.borrow_mut().take();
    }
}
wrap_textfield_delegate! {
    struct TabSearchField { results: Panel, matches: Vec<(String,LabelButton,super::TabId)>, state: std::rc::Weak<State>, private: bool }
    impl ViewDelegate {}
    impl TextfieldDelegate {
        fn on_keyboard_event(&self,field:Option<&mut Textfield>,event:Option<&KeyboardInputEvent>)->i32 {
            let (Some(field),Some(e))=(field,event) else{return 0;};
            let enter:cef::sys::cef_dom_key_t=DomKey::ENTER.into();
            if e.type_!=KeyEventType::RAWKEYDOWN || e.is_system_key!=0 || e.modifiers!=0
                || e.windows_key_code!=13 || e.dom_key!=enter as u32 {return 0;}
            let Some(state)=self.state.upgrade() else{return 0;};
            let query=CefString::from(&field.text()).to_string().to_lowercase();
            if let Some((_,_,id))=self.matches.iter().find(|(key,_,_)|key.contains(query.trim())){
                state.act(Action::SelectNativeSearch(*id,self.private));
            }
            1
        }
        fn on_after_user_action(&self,field:Option<&mut Textfield>){
            let Some(field)=field else{return;};
            let query=CefString::from(&field.text()).to_string().to_lowercase();
            for (key,button,_) in &self.matches {
                button.set_visible(i32::from(key.contains(query.trim())));
            }
            self.results.layout();
        }
    }
}

fn download_text(item: &super::beta_downloads::Download) -> String {
    let percent = item.percent.map(|p| format!(" · {p}%")).unwrap_or_default();
    let note=item.resume_unavailable_note();
    let suffix=if note.is_empty(){String::new()}else{format!(" · {note}")};
    format!("{} · {}{percent}{suffix}", item.name, item.status)
}
