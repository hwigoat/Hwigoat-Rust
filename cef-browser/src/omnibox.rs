//! Native omnibox decisions, independent of CEF views and networking.
use crate::web_address;
use url::Url;

const MAX_INPUT: usize = 8192;

fn bounded(value: &str) -> bool {
    value.len() <= MAX_INPUT
        && !value
            .chars()
            .any(|c| c.is_control() || c == '\\' || bidi(c))
}

fn bidi(c: char) -> bool {
    matches!(c, '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
}

fn valid_port(s: &str) -> bool {
    !s.is_empty() && s.bytes().all(|c| c.is_ascii_digit()) && s.parse::<u16>().is_ok()
}

fn authority_like(s: &str) -> bool {
    s.eq_ignore_ascii_case("localhost")
        || s.strip_prefix('[').is_some_and(|s| s.ends_with(']'))
        || s.contains('.')
}

pub(crate) fn target(raw: &str) -> Option<Url> {
    if !bounded(raw) {
        return None;
    }
    let value = raw.trim();
    if value.is_empty() {
        return None;
    }
    let lower = value.to_ascii_lowercase();
    if lower.starts_with("http:") || lower.starts_with("https:") {
        if value.contains(char::is_whitespace)
            || !lower.starts_with("http://") && !lower.starts_with("https://")
        {
            return None;
        }
        // Do not let the URL parser silently reinterpret https:////host.
        let authority = value.split_once("://")?.1.split(['/', '?', '#']).next()?;
        return (!authority.is_empty())
            .then(|| web_address(value))
            .flatten();
    }

    let authority = value.split(['/', '?', '#']).next()?;
    if !authority.is_empty() && !value.contains(char::is_whitespace) {
        if authority.contains('@') || value.starts_with("//") {
            return None;
        }
        let (host, port) = if let Some(host) = authority.strip_prefix('[') {
            let (_, rest) = host.split_once(']')?;
            let port = if rest.is_empty() {
                None
            } else {
                Some(rest.strip_prefix(':')?)
            };
            (&authority[..authority.len() - rest.len()], port)
        } else if let Some((host, port)) = authority.split_once(':') {
            (host, Some(port))
        } else {
            (authority, None)
        };
        if authority_like(host) {
            if port.is_some_and(|port| !valid_port(port)) {
                return None;
            }
            return web_address(&format!("https://{value}"));
        }
    }

    // Generic scheme rejection covers external protocol handlers too. Never
    // fall back to Google for a rejected URL or a likely credential string.
    let scheme_prefix = value.split_once(':').is_some_and(|(prefix, _)| {
        let mut bytes = prefix.bytes();
        bytes
            .next()
            .is_some_and(|first| first.is_ascii_alphabetic())
            && bytes.all(|byte| byte.is_ascii_alphanumeric() || b"+-.".contains(&byte))
    });
    if scheme_prefix
        || value.contains("://")
        || value.starts_with(['/', '[', '@'])
        || value.contains('@')
    {
        return None;
    }

    let mut google = Url::parse("https://www.google.com/search").expect("static provider URL");
    google.query_pairs_mut().append_pair("q", value);
    Some(google)
}

#[cfg(any(feature = "cef-preview", test))]
mod local {
    use super::{bidi, bounded};
    use crate::web_address;
    use hwigoat_browser_core::{navigation, profile::Entry};
    use std::collections::BTreeSet;

    pub const MAX_SUGGESTIONS: usize = 5;

    #[derive(Clone, Debug, Eq, PartialEq)]
    pub struct Suggestion {
        pub title: String,
        pub url: String,
        pub bookmark: bool,
        pub completion: String,
    }

    impl Suggestion {
        pub fn label(&self) -> String {
            let kind = if self.bookmark {
                "북마크"
            } else {
                "방문 기록"
            };
            let clip = |value: &str| {
                value
                    .chars()
                    .filter(|&c| !c.is_control() && !bidi(c))
                    .take(84)
                    .collect::<String>()
            };
            if self.title.trim().is_empty() || self.title == self.url {
                format!("{kind}  |  {}", clip(&self.url))
            } else {
                format!("{kind}  |  {}  |  {}", clip(&self.title), clip(&self.url))
            }
        }
    }

    /// No hint state belongs to a private tab. Its caller passes None instead
    /// of even reading ordinary profile entries.
    pub fn suggestions(query: &str, entries: Option<(&[Entry], &[Entry])>) -> Vec<Suggestion> {
        let Some((bookmarks, history)) = entries else {
            return Vec::new();
        };
        let query = query.trim();
        if query.is_empty() || query.len() > 512 || !bounded(query) {
            return Vec::new();
        }
        let query = query.to_lowercase();
        let host_query = query.strip_prefix("https://").or_else(|| query.strip_prefix("http://")).unwrap_or(&query);
        let simple_query = host_query.strip_prefix("www.").unwrap_or(host_query);
        let host_only = !simple_query.is_empty() && !simple_query.contains(['/', '?', '#'])
            && !simple_query.contains(char::is_whitespace);
        let short = query.chars().count() == 1;
        let mut hits = Vec::new();
        for (bookmark, entries) in [(true, bookmarks), (false, history)] {
            for (index, entry) in entries.iter().enumerate() {
                if navigation::sensitive_url(&entry.url) || navigation::auth_url(&entry.url) {
                    continue;
                }
                let Some(mut root) = web_address(&entry.url) else { continue; };
                if let Some(host) = root.host_str() {
                    let host = match root.port() {
                        Some(port) => format!("{host}:{port}"),
                        None => host.to_owned(),
                    };
                    let simple = host.strip_prefix("www.").unwrap_or(&host);
                    if host_only && (simple.starts_with(simple_query) || host.starts_with(host_query)) {
                        root.set_path("/");
                        root.set_query(None);
                        root.set_fragment(None);
                        let display = if query.starts_with("www.") {
                            host.clone()
                        } else if query.contains("://") {
                            root.as_str().trim_end_matches('/').to_owned()
                        } else {
                            simple.to_owned()
                        };
                        let completion = if display.to_lowercase().starts_with(&query) { display } else { String::new() };
                        hits.push((0, !bookmark, index, Suggestion {
                            title: simple.to_owned(), url: root.to_string(), bookmark, completion,
                        }));
                    }
                }
                // A single letter is useful for sites, but not as a title
                // or arbitrary substring match across the browsing history.
                if short { continue; }
                let url = entry.url.to_lowercase();
                let title = entry.title.to_lowercase();
                let display = entry.url.split_once("://").map_or(entry.url.as_str(), |(_, rest)| rest);
                let display = display.strip_prefix("www.").unwrap_or(display);
                let inline = if display.to_lowercase().starts_with(&query) {
                    display
                } else if url.starts_with(&query) {
                    entry.url.as_str()
                } else {
                    ""
                };
                let rank = if !inline.is_empty() { 1 } else if title.starts_with(&query) { 2 }
                    else if url.contains(&query) || title.contains(&query) { 3 } else { continue; };
                hits.push((rank, !bookmark, index, Suggestion {
                    title: entry.title.clone(), url: entry.url.clone(), bookmark, completion: inline.to_owned(),
                }));
            }
        }
        hits.sort_unstable_by_key(|(rank, history, index, _)| (*rank, *history, *index));
        let mut seen = BTreeSet::new();
        hits.into_iter()
            .filter_map(|(_, _, _, hint)| seen.insert(hint.url.clone()).then_some(hint))
            .take(MAX_SUGGESTIONS)
            .collect()
    }
}

#[cfg(any(feature = "cef-preview", test))]
pub(crate) use local::*;

#[cfg(any(feature = "cef-preview", test))]
#[derive(Default)]
pub(crate) struct SubmitGate(Option<i64>);

#[cfg(any(feature = "cef-preview", test))]
impl SubmitGate {
    /// Only a real, plain, post-IME Enter keydown may submit. A held key and a
    /// duplicate dispatch of the same keydown don't submit a second time.
    pub(crate) fn accept(&mut self, enter_keydown: bool, repeat: bool, timestamp: i64) -> bool {
        let timestamp = (timestamp != 0).then_some(timestamp);
        if !enter_keydown || repeat || timestamp.is_some() && self.0 == timestamp {
            return false;
        }
        self.0 = timestamp;
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use hwigoat_browser_core::profile::Entry;

    #[test]
    fn committed_text_uses_legacy_google_with_exact_utf8_and_escaping() {
        for query in ["Rust 괜찮아", "C++ & Rust #1", "휘고트", "convert 9:00 UTC"] {
            let url = target(query).unwrap();
            assert_eq!(url.origin().ascii_serialization(), "https://www.google.com");
            assert_eq!(url.path(), "/search");
            assert_eq!(
                url.query_pairs().collect::<Vec<_>>(),
                [("q".into(), query.into())]
            );
        }
    }

    #[test]
    fn unsafe_and_ambiguous_targets_are_neither_opened_nor_searched() {
        for input in [
            "javascript:alert(1)",
            "Web+Test:run",
            "file:///test",
            "about:blank",
            "view-source:https://example.test",
            "ms-settings:display",
            "https://hwigoat.localhost/",
            "https:////example.test",
            "https:foo",
            "https://host value",
            "foo.bar:fake/p",
            "https://user:secret@example.test",
            "user:secret@example.test",
            "https://x\\y",
            "x\n",
            "foo\u{202e}bar",
            "//example.test",
            "",
            "http://",
        ] {
            assert!(target(input).is_none(), "{input:?}");
        }
        assert!(target(&"a".repeat(MAX_INPUT + 1)).is_none());
    }

    #[test]
    fn preserves_urls_and_recognizes_hostname_ipv4_ipv6_and_port_shorthand() {
        for (typed, expected) in [
            ("http://example.test/", "http://example.test/"),
            ("example.test/p?q=1", "https://example.test/p?q=1"),
            ("localhost:8080/a", "https://localhost:8080/a"),
            ("127.0.0.1:8080/", "https://127.0.0.1:8080/"),
            ("[::1]:8080/", "https://[::1]:8080/"),
        ] {
            assert_eq!(target(typed).unwrap().as_str(), expected, "{typed}");
        }
    }

    #[test]
    fn ime_non_enter_events_held_enter_and_duplicate_dispatch_never_submit() {
        let mut gate = SubmitGate::default();
        assert!(!gate.accept(false, false, 100)); // composition/process/character event
        assert!(gate.accept(true, false, 110)); // next real Enter submits once
        assert!(!gate.accept(true, false, 110)); // duplicate event
        assert!(!gate.accept(true, true, 120)); // held physical key
        assert!(!gate.accept(false, false, 130)); // Enter key release
        assert!(gate.accept(true, false, 140)); // explicitly pressed again
    }

    fn e(title: &str, url: &str) -> Entry {
        Entry {
            title: title.into(),
            url: url.into(),
        }
    }

    #[test]
    fn hints_are_local_ranked_deduplicated_bounded_and_sanitized() {
        let bookmarks = [
            e("찜 \u{202e}개발 참고", "https://example.org/"),
            e("Example token", "https://bad.test/?access_token=x"),
        ];
        let mut history = vec![
            e("정상 개발 참고", "https://example.org/"),
            e("Another Example", "https://docs.test/"),
            e("Example html", "javascript:alert(1)"),
        ];
        history.extend((0..12).map(|i| e("Example archive", &format!("https://archive.test/{i}"))));
        let hints = suggestions("ExAm", Some((&bookmarks, &history)));
        assert_eq!(hints.len(), MAX_SUGGESTIONS);
        assert_eq!(hints[0].url, "https://example.org/");
        assert!(hints[0].bookmark);
        assert!(hints[0].label().contains("북마크"));
        assert!(!hints[0].label().contains('\u{202e}'));
        assert_eq!(hints.iter().filter(|el| el.url == hints[0].url).count(), 1);
        assert!(
            hints
                .iter()
                .all(|el| !el.url.contains("token") && !el.url.starts_with("javascript"))
        );
        assert!(suggestions("Example", None).is_empty());
        let shortcut = suggestions("e", Some((&bookmarks, &history)));
        assert_eq!(shortcut.len(), 1);
        assert_eq!(shortcut[0].url, "https://example.org/");
        assert_eq!(suggestions("개발", Some((&bookmarks, &history))).len(), 1);
    }

    #[test]
    fn single_letter_y_completes_previously_visited_youtube_at_its_root() {
        let history = [
            e("YouTube watch", "https://www.youtube.com/watch?v=test"),
            e("YouTube second visit", "https://www.youtube.com/playlist?list=sample"),
            e("YouTube title only", "https://example.org/article"),
            e("Sensitive entry", "https://yellow.test/?access_token=private"),
        ];
        let hints = suggestions("y", Some((&[], &history)));
        assert_eq!(hints.len(), 1);
        assert_eq!(hints[0].completion, "youtube.com");
        assert_eq!(hints[0].url, "https://www.youtube.com/");
        assert!(suggestions("y", None).is_empty());
        let path = suggestions("youtube.com/watch", Some((&[], &history)));
        assert_eq!(path[0].url, history[0].url);
    }
}
