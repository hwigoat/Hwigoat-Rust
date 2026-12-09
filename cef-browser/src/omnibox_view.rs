//! The browser process owns these Views. A page cannot populate or activate them.
use super::{Action, State};
use crate::{
    TabId,
    omnibox::{MAX_SUGGESTIONS, SubmitGate, Suggestion},
};
use cef::*;
use std::{
    cell::{Cell, RefCell},
    rc::{Rc as Shared, Weak},
};

const ROW_HEIGHT: i32 = 28;

#[derive(Default)]
pub(super) struct OmniboxView {
    overlay: RefCell<Option<OverlayController>>,
    rows: RefCell<Vec<LabelButton>>,
    results: RefCell<Vec<Suggestion>>,
    owner: Cell<Option<TabId>>,
    selected: Cell<Option<usize>>,
    pub(super) editing: Cell<bool>,
    last_edit: RefCell<String>,
    submit_gate: RefCell<SubmitGate>,
}

impl OmniboxView {
    fn install(&self, state: &Shared<State>, window: &Window) {
        let Some(panel) = panel_create(None) else {
            return;
        };
        panel.set_background_color(0xFFF5F7FC);
        let Some(layout) = panel.set_to_box_layout(Some(&BoxLayoutSettings {
            cross_axis_alignment: AxisAlignment::STRETCH,
            ..Default::default()
        })) else {
            return;
        };
        let mut rows = Vec::new();
        for index in 0..MAX_SUGGESTIONS {
            let mut delegate = SuggestionButton::new(Shared::downgrade(state), index);
            let Some(button) = label_button_create(Some(&mut delegate), None) else {
                return;
            };
            // Clicking a result must not steal focus from the editing textfield.
            button.set_focusable(0);
            button.set_visible(0);
            button.set_horizontal_alignment(HorizontalAlignment::LEFT);
            let mut view = View::from(&button);
            panel.add_child_view(Some(&mut view));
            layout.set_flex_for_view(Some(&mut view), 1);
            rows.push(button);
        }
        if let Some(overlay) =
            window.add_overlay_view(Some(&mut View::from(&panel)), DockingMode::CUSTOM, 0)
        {
            overlay.set_visible(0);
            self.rows.replace(rows);
            self.overlay.replace(Some(overlay));
        }
    }

    pub(super) fn destroy(&self) {
        self.dismiss();
        self.rows.borrow_mut().clear();
        if let Some(overlay) = self.overlay.borrow_mut().take()
            && overlay.is_valid() != 0
        {
            overlay.destroy();
        }
    }

    pub(super) fn dismiss(&self) {
        self.owner.set(None);
        self.selected.set(None);
        self.results.borrow_mut().clear();
        if let Some(overlay) = self.overlay.borrow().as_ref()
            && overlay.is_valid() != 0
        {
            overlay.set_visible(0);
        }
    }

    pub(super) fn reset(&self) {
        self.editing.set(false);
        self.last_edit.borrow_mut().clear();
        self.dismiss();
    }

    pub(super) fn changed(&self, text: &str) -> bool {
        if self.last_edit.borrow().as_str() == text {
            return false;
        }
        self.last_edit.replace(text.to_owned());
        true
    }

    pub(super) fn show(&self, state: &Shared<State>, tab: TabId, results: Vec<Suggestion>, input: &Textfield) {
        if results.is_empty() {
            self.dismiss();
            return;
        }
        // Only the native production address bar owns this overlay.
        // Do not allocate Views until a nonempty suggestion list is needed.
        if state.fixture_origin.is_some() || state.chrome.borrow().is_some() {
            self.dismiss();
            return;
        }
        if self.overlay.borrow().is_none() {
            let Some(window) = state.window.borrow().clone() else { return; };
            self.install(state, &window);
            if self.overlay.borrow().is_none() {
                self.dismiss();
                // Permit retry on the next edit, without changing submit gating.
                self.last_edit.borrow_mut().clear();
                return;
            }
        }
        if self.owner.get() != Some(tab) || self.results.borrow().as_slice() != results.as_slice() {
            self.owner.set(Some(tab));
            self.selected.set(None);
            self.results.replace(results);
            self.paint();
        }
        self.place(input);
    }

    pub(super) fn place(&self, input: &Textfield) {
        if self.owner.get().is_none() {
            return;
        }
        let Some(overlay) = self.overlay.borrow().clone() else {
            return;
        };
        let size = input.size();
        let mut bottom = Point {
            x: 0,
            y: size.height,
        };
        if input.convert_point_to_window(Some(&mut bottom)) == 0 || size.width <= 0 {
            overlay.set_visible(0);
            return;
        }
        let bounds = Rect {
            x: bottom.x,
            y: bottom.y + 2,
            width: size.width,
            height: self.results.borrow().len() as i32 * ROW_HEIGHT,
        };
        let previous = overlay.bounds();
        if (previous.x, previous.y, previous.width, previous.height)
            != (bounds.x, bounds.y, bounds.width, bounds.height)
        {
            overlay.set_bounds(Some(&bounds));
        }
        if overlay.is_visible() == 0 {
            overlay.set_visible(1);
        }
    }

    fn paint(&self) {
        let results = self.results.borrow();
        for (idx, button) in self.rows.borrow().iter().enumerate() {
            if let Some(result) = results.get(idx) {
                let prefix = if self.selected.get() == Some(idx) {
                    "› "
                } else {
                    "  "
                };
                button.set_text(Some(&CefString::from(
                    format!("{prefix}{}", result.label()).as_str(),
                )));
                button.set_visible(1);
            } else {
                button.set_text(None);
                button.set_visible(0);
            }
        }
    }

    fn step(&self, down: bool) -> bool {
        let len = self.results.borrow().len();
        if len == 0 {
            return false;
        }
        let next = match (self.selected.get(), down) {
            (None, true) => Some(0),
            (None, false) => Some(len - 1),
            (Some(i), true) if i + 1 < len => Some(i + 1),
            (Some(i), false) if i > 0 => Some(i - 1),
            _ => None,
        };
        self.selected.set(next);
        self.paint();
        true
    }

    pub(super) fn selected(&self) -> Option<usize> {
        self.selected.get()
    }

    pub(super) fn result(&self, tab: TabId, index: usize) -> Option<String> {
        (self.owner.get() == Some(tab))
            .then(|| self.results.borrow().get(index).map(|r| r.url.clone()))
            .flatten()
    }

    pub(super) fn keyboard(&self, state: &Shared<State>, event: &KeyboardInputEvent) -> bool {
        // CEF Views resolves dispatch after the platform input method. An IME
        // process/compose event, a character, or a key-up is not a submission.
        if event.type_ != KeyEventType::RAWKEYDOWN || event.is_system_key != 0 {
            return false;
        }
        use cef::sys::cef_event_flags_t as Flags;
        let modified = Flags::CEF_EVENTFLAG_SHIFT_DOWN.0
            | Flags::CEF_EVENTFLAG_CONTROL_DOWN.0
            | Flags::CEF_EVENTFLAG_ALT_DOWN.0
            | Flags::CEF_EVENTFLAG_COMMAND_DOWN.0
            | Flags::CEF_EVENTFLAG_ALTGR_DOWN.0;
        if i64::from(event.modifiers) & i64::from(modified) != 0 {
            return false;
        }
        let key = event.dom_key;
        let is = |key_code: DomKey| {
            let code: cef::sys::cef_dom_key_t = key_code.into();
            key == code as u32
        };
        if is(DomKey::ENTER) && event.windows_key_code == 13 {
            let repeat =
                i64::from(event.modifiers) & i64::from(Flags::CEF_EVENTFLAG_IS_REPEAT.0) != 0;
            if self
                .submit_gate
                .borrow_mut()
                .accept(true, repeat, event.timestamp)
            {
                state.act(Action::Navigate);
            }
            return true;
        }
        if is(DomKey::ARROW_DOWN) {
            return self.step(true);
        }
        if is(DomKey::ARROW_UP) {
            return self.step(false);
        }
        if is(DomKey::ESCAPE) && self.editing.get() {
            state.restore_address();
            return true;
        }
        false
    }
}

wrap_button_delegate! {
    struct SuggestionButton { state: Weak<State>, index: usize }
    impl ViewDelegate {}
    impl ButtonDelegate {
        fn on_button_pressed(&self, _button: Option<&mut Button>) {
            if let Some(state) = self.state.upgrade() {
                state.open_suggestion(self.index);
            }
        }
    }
}
