#![deny(unsafe_code)]

#[cfg(feature = "cef-preview")]
mod launch;
#[cfg(feature = "cef-preview")]
mod metrics;
#[cfg(feature = "cef-preview")]
mod pip;
#[cfg(feature = "cef-preview")]
#[allow(unsafe_code)] // the Windows CEF bootstrap calls the exported FFI entry point
pub mod preview;

use std::collections::{BTreeMap, BTreeSet};
use url::Url;

pub type TabId = u64;

pub const BLANK_TAB: &str = "about:blank";

/// The existing Rust navigation policy is reused verbatim, with the CEF
/// adapter's additional guard against backslashes during URL normalization.
pub fn web_address(value: &str) -> Option<Url> {
    if value.chars().any(|c| c.is_control() || c == '\\') {
        return None;
    }
    let value = value.trim();
    if !hwigoat_browser_core::navigation::allowed(value) {
        return None;
    }
    Url::parse(value).ok()
}

/// Only the browser shell's own blank document is an internal target.
pub fn content_address(value: &str) -> Option<Url> {
    if value == BLANK_TAB {
        Url::parse(value).ok()
    } else {
        web_address(value)
    }
}

/// A predictable URL-only address field. Accept shorthand hostnames, but never
/// send invalid or free-form input to an external search provider.
pub fn typed_address(value: &str) -> Option<Url> {
    if let Some(url) = web_address(value) {
        return Some(url);
    }
    let value = value.trim();
    if value.is_empty()
        || value
            .chars()
            .any(|c| c.is_control() || c.is_whitespace() || c == '\\')
        || value.contains([':', '@'])
        || !value
            .split('/')
            .next()
            .is_some_and(|host| host.contains('.'))
    {
        return None;
    }
    web_address(&format!("https://{value}"))
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Ord, PartialOrd)]
pub enum Hold {
    Download,
    PictureInPicture,
    PictureInPicturePending,
    Media,
    FormEdit,
    Auth,
    Pinned,
    UnsavedHistory,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Pressure {
    Normal,
    Elevated,
    Critical,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Budget {
    pub warm_background: usize,
    pub min_idle_ms: u64,
}

impl Pressure {
    pub fn budget(self) -> Budget {
        match self {
            Self::Normal => Budget {
                warm_background: 4,
                min_idle_ms: 120_000,
            },
            Self::Elevated => Budget {
                warm_background: 2,
                min_idle_ms: 30_000,
            },
            Self::Critical => Budget {
                warm_background: 0,
                min_idle_ms: 2_000,
            },
        }
    }
}

#[derive(Debug)]
pub struct Tab {
    pub url: Url,
    pub resident: bool,
    /// Protected until the renderer adapter has enough lifecycle signals.
    pub observed: bool,
    pub holds: BTreeSet<Hold>,
    last_active_ms: u64,
}

#[derive(Default, Debug)]
pub struct Tabs {
    next: TabId,
    entries: BTreeMap<TabId, Tab>,
    active: Option<TabId>,
    last_clock: u64,
}

impl Tabs {
    pub fn create(&mut self, url: Url) -> TabId {
        self.next = self.next.checked_add(1).expect("tab sequence exhausted");
        self.entries.insert(
            self.next,
            Tab {
                url,
                resident: false,
                observed: false,
                holds: BTreeSet::new(),
                last_active_ms: self.last_clock,
            },
        );
        self.next
    }

    pub fn active(&self) -> Option<TabId> {
        self.active
    }
    pub fn get(&self, id: TabId) -> Option<&Tab> {
        self.entries.get(&id)
    }
    pub fn adjacent_to(&self, id: TabId) -> Option<TabId> {
        use std::ops::Bound::{Excluded, Unbounded};
        self.entries
            .range((Excluded(id), Unbounded))
            .next()
            .or_else(|| self.entries.range(..id).next_back())
            .map(|(&id, _)| id)
    }
    pub fn iter(&self) -> impl Iterator<Item = (TabId, &Tab)> {
        self.entries.iter().map(|(&id, t)| (id, t))
    }

    /// Returns whether an adapter must create a view. View creation is committed separately.
    pub fn activate(&mut self, id: TabId, now_ms: u64) -> Option<bool> {
        self.last_clock = self.last_clock.max(now_ms);
        let current = self.entries.get_mut(&id)?;
        current.last_active_ms = self.last_clock;
        let needs_view = !current.resident;
        if let Some(previous) = self.active.and_then(|p| self.entries.get_mut(&p)) {
            previous.last_active_ms = self.last_clock;
        }
        self.active = Some(id);
        Some(needs_view)
    }

    pub fn update_url(&mut self, id: TabId, url: Url) {
        if let Some(tab) = self.entries.get_mut(&id)
            && tab.url != url
        {
            tab.url = url;
            tab.observed = false;
        }
    }

    pub fn mark_resident(&mut self, id: TabId, resident: bool) {
        if let Some(tab) = self.entries.get_mut(&id) {
            tab.resident = resident;
            if !resident {
                tab.observed = false;
            }
        }
    }

    pub fn set_observation(&mut self, id: TabId, complete: bool, holds: BTreeSet<Hold>) {
        if let Some(tab) = self.entries.get_mut(&id) {
            tab.observed = complete;
            tab.holds = holds;
        }
    }

    pub fn set_hold(&mut self, id: TabId, hold: Hold, enabled: bool) {
        if let Some(tab) = self.entries.get_mut(&id) {
            if enabled {
                tab.holds.insert(hold);
            } else {
                tab.holds.remove(&hold);
            }
        }
    }

    pub fn close(&mut self, id: TabId) {
        if self.active == Some(id) {
            self.active = None;
        }
        self.entries.remove(&id);
    }

    /// An elapsed-time policy, not an eager timer: the host decides when to ask.
    /// Protected or unobserved views never get selected, even under critical pressure.
    /// Victim count is bounded by capacity and candidates are oldest-first.
    pub fn candidates(&self, pressure: Pressure, now_ms: u64) -> Vec<TabId> {
        let budget = pressure.budget();
        let warm = self
            .entries
            .iter()
            .filter(|(id, t)| Some(**id) != self.active && t.resident)
            .count();
        self.plan(
            now_ms,
            budget.min_idle_ms,
            warm.saturating_sub(budget.warm_background),
        )
    }

    fn plan(&self, now_ms: u64, min_idle_ms: u64, max: usize) -> Vec<TabId> {
        let mut eligible: Vec<_> = self
            .entries
            .iter()
            .filter_map(|(&id, t)| {
                (Some(id) != self.active
                    && t.resident
                    && t.observed
                    && t.holds.is_empty()
                    && now_ms.saturating_sub(t.last_active_ms) >= min_idle_ms)
                    .then_some((t.last_active_ms, id))
            })
            .collect();
        eligible.sort_unstable();
        eligible.into_iter().take(max).map(|(_, id)| id).collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn live_tabs(n: usize) -> Tabs {
        let mut t = Tabs::default();
        for i in 1..=n {
            let id = t.create(web_address(&format!("https://example.test/{i}")).unwrap());
            assert_eq!(t.activate(id, i as u64 * 5), Some(true));
            t.mark_resident(id, true);
            t.set_observation(id, true, BTreeSet::new());
        }
        t
    }

    #[test]
    fn integrated_address_policy_never_searches_unknown_input_or_treats_it_as_code() {
        assert_eq!(
            typed_address("example.org/path").unwrap().as_str(),
            "https://example.org/path"
        );
        assert_eq!(content_address(BLANK_TAB).unwrap().as_str(), BLANK_TAB);
        for url in [
            "a phrase",
            "about:blank",
            "javascript:alert(1)",
            "file:///temp/secret",
            "https://hwigoat.localhost/",
            "https://username:password@example.org/",
            "http://fake.org\\path",
            "\nhttps://example.org/",
        ] {
            assert!(typed_address(url).is_none(), "{url}");
        }
        assert!(content_address("about:config").is_none());
    }

    #[test]
    fn closing_tab_selects_nearest_following_then_preceding() {
        let mut tabs = Tabs::default();
        let url = content_address(BLANK_TAB).unwrap();
        let tabs_ids: Vec<_> = (0..3).map(|_| tabs.create(url.clone())).collect();
        assert_eq!(tabs.adjacent_to(tabs_ids[1]), Some(tabs_ids[2]));
        assert_eq!(tabs.adjacent_to(tabs_ids[2]), Some(tabs_ids[1]));
        tabs.close(tabs_ids[0]);
        tabs.close(tabs_ids[2]);
        assert_eq!(tabs.adjacent_to(tabs_ids[1]), None);
    }

    #[test]
    fn permits_only_web_addresses() {
        for s in [
            "https://example.test/a",
            "http://127.0.0.1:8000/a",
            "  https://한글.example/  ",
        ] {
            assert!(web_address(s).is_some(), "{s}");
        }
        for s in [
            "javascript:alert(1)",
            "data:text/html,x",
            "file:///tmp/a",
            "chrome://settings",
            "https://user:pw@a.test",
            "bad",
            "https://a.test/\nx",
            "https://a.test/\\x",
        ] {
            assert!(web_address(s).is_none(), "{s}");
        }
    }

    #[test]
    fn oldest_first_and_preserves_recent_views() {
        let mut t = live_tabs(7);
        assert_eq!(t.candidates(Pressure::Normal, 121_000), vec![1, 2]);
        assert_eq!(t.candidates(Pressure::Elevated, 31_000), vec![1, 2, 3, 4]);
        assert!(t.candidates(Pressure::Critical, 33).is_empty());
        t.activate(1, 10_000);
        t.activate(7, 10_001);
        let plan = t.candidates(Pressure::Critical, 11_000);
        assert_eq!(plan, vec![2, 3, 4, 5, 6]);
    }

    #[test]
    fn activity_is_protected_even_under_pressure() {
        let mut t = live_tabs(7);
        for (id, hold) in [
            (1, Hold::Media),
            (2, Hold::FormEdit),
            (3, Hold::Download),
            (4, Hold::Auth),
        ] {
            t.set_observation(id, true, BTreeSet::from([hold]));
        }
        t.set_observation(5, false, BTreeSet::new());
        assert_eq!(t.candidates(Pressure::Critical, 500_000), vec![6]);
    }

    #[test]
    fn closing_views_is_confirmed_outside_policy() {
        let mut t = live_tabs(2);
        assert_eq!(t.candidates(Pressure::Critical, 5_000), vec![1]);
        assert_eq!(t.activate(1, 5_001), Some(false));
        t.mark_resident(1, false);
        assert_eq!(t.activate(1, 5_002), Some(true));
        t.close(1);
        assert_eq!(t.active(), None);
        assert_eq!(t.activate(1, 5_003), None);
    }

    #[test]
    fn pip_hold_blocks_fixture_reclaim_until_closed() {
        let mut tabs = live_tabs(3);
        tabs.set_hold(1, Hold::PictureInPicture, true);
        tabs.set_hold(1, Hold::FormEdit, true);
        tabs.set_hold(2, Hold::PictureInPicture, true);
        assert!(tabs.candidates(Pressure::Critical, 500_000).is_empty());
        tabs.set_hold(1, Hold::PictureInPicture, false);
        tabs.set_hold(2, Hold::PictureInPicture, false);
        assert_eq!(tabs.candidates(Pressure::Critical, 500_000), vec![2]);
    }

    #[test]
    fn navigation_invalidates_old_safety_observation() {
        let mut t = live_tabs(2);
        t.update_url(1, web_address("https://example.test/new").unwrap());
        assert!(t.candidates(Pressure::Critical, 500_000).is_empty());
    }
}
