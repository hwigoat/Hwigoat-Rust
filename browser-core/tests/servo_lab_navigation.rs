// Offline tests import the exact lab omnibox implementation, not a second parser.
#[path = "../../experiments/servo-lab/lab_navigation.rs"]
mod lab_navigation;

use hwigoat_browser_core::navigation::safe_address;
use lab_navigation::typed_destination;
use url::Url;

// Exact-document fixture matching real test-harness main-frame contract.
// Transport/security enforcement remains separately in the native CI.
fn allow_document(raw: &str) -> u8 {
    match raw {
        "https://example.com/" => 1,
        "https://www.naver.com/" => 2,
        _ => {
            let Ok(url) = Url::parse(raw) else { return 0 };
            if url.scheme() != "https" || url.domain() != Some("search.naver.com")
                || !url.username().is_empty() || url.password().is_some() || url.port().is_some()
                || url.path() != "/search.naver" || url.fragment().is_some() {
                return 0;
            }
            let mut query = url.query_pairs();
            match (query.next(), query.next()) {
                (Some((key, value)), None) if key == "query" && !value.is_empty() &&
                    value.len() <= 768 && !value.chars().any(char::is_control) => 4,
                _ => 0,
            }
        }
    }
}
fn route(s: &str) -> Option<String> {
    typed_destination(s, allow_document).map(|u| u.to_string())
}
#[test]
fn chrome_style_exact_lab_addresses() {
    for (input, expected) in [
        ("example.com", "https://example.com/"),
        ("  NAVER.COM   ", "https://www.naver.com/"),
        ("www.naver.com", "https://www.naver.com/"),
        ("https://naver.com", "https://www.naver.com/"),
        ("https://example.com/", "https://example.com/"),
    ] { assert_eq!(route(input).as_deref(), Some(expected), "{input}"); }
}
#[test]
fn unicode_search_encodes_exact_query_and_provider() {
    for raw in ["청주 날씨", "고양 기차 & 버스", "a+b c", "웹 브라우저 성능"] {
        let addr = route(raw).unwrap();
        let url = Url::parse(&addr).unwrap();
        assert_eq!(url.domain(), Some("search.naver.com"));
        assert_eq!(url.path(), "/search.naver");
        let pairs: Vec<_> = url.query_pairs().collect();
        assert_eq!(pairs.len(), 1);
        assert_eq!(pairs[0].0, "query");
        assert_eq!(pairs[0].1, raw);
    }
}
#[test]
fn fail_closed_on_unsupported_addresses_and_credentials() {
    for raw in [
        "", " ", "http://example.com/", "file:///C:/Windows/", "javascript:alert(1)",
        "data:text/html,hello", "https://user:password@example.com/",
        "https://example.com@naver.com/", "https://example.com:444/",
        "https://example.com/unknown", "https://evilnaver.com/", "naver.com.example.org",
        "127.0.0.1", "192.168.0.1", "https://[::1]/", "https://example.com/?unknown",
        "https://search.naver.com/search.naver?query=weather&extra=1",
        "https://search.naver.com/search.naver?query=weather#fragment",
        "https://bad host.example/", "https: bad host.example/", "file: unparsed path",
        "https://user:password@ bad.example/", "\nnaver.com", "날씨\t청주",
    ] { assert!(route(raw).is_none(), "unexpected route for {raw:?}"); }
    assert!(route(&"가".repeat(260)).is_none());
}
#[test]
fn denied_policy_cannot_be_bypassed_by_normalization_or_search() {
    for raw in ["example.com", "naver.com", "https://example.com/", "청주 날씨"] {
        assert!(typed_destination(raw, |_| 0).is_none());
    }
}
#[test]
fn normal_and_lab_routing_remain_separate() {
    assert_eq!(safe_address("naver.com").as_deref(), Some("https://naver.com/"));
    assert_eq!(route("naver.com").as_deref(), Some("https://www.naver.com/"));
    assert!(safe_address("https://www.example.org/path").is_some());
    assert!(route("https://www.example.org/path").is_none());
    let normal = Url::parse(&safe_address("청주 날씨").unwrap()).unwrap();
    let lab = Url::parse(&route("청주 날씨").unwrap()).unwrap();
    assert_eq!(normal.domain(), Some("www.google.com"));
    assert_eq!(lab.domain(), Some("search.naver.com"));
    assert_ne!(normal.origin(), lab.origin());
}
