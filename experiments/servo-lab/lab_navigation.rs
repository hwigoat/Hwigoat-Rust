//! Renderer-independent, lab-only omnibox contract. The caller must still enforce
//! the independently guarded exact-document allowlist, request method, TLS,
//! credentials, and network egress. No production routing or fallback here.
use url::Url;

pub fn typed_destination(raw: &str, allowed_document: impl Fn(&str) -> u8) -> Option<Url> {
    if raw.len() > 768 || raw.chars().any(char::is_control) {
        return None;
    }
    let raw = raw.trim();
    if raw.is_empty() {
        return None;
    }
    if ["naver.com", "www.naver.com", "example.com"].iter().any(|host| raw.eq_ignore_ascii_case(host)) {
        let hostname = if raw.eq_ignore_ascii_case("example.com") { "example.com" } else { "www.naver.com" };
        let url = Url::parse(&format!("https://{hostname}/")).ok()?;
        return (allowed_document(url.as_str()) > 0).then_some(url);
    }
    if let Ok(mut url) = Url::parse(raw) {
        if url.as_str() == "https://naver.com/" {
            url.set_host(Some("www.naver.com")).ok()?;
        }
        return (allowed_document(url.as_str()) > 0).then_some(url);
    }
    // Explicit but malformed URLs must never be submitted to a search provider.
    // This includes whitespace after a scheme which prevented URL parsing.
    let lower = raw.to_ascii_lowercase();
    if raw.contains("://") || [
        "http:", "https:", "file:", "javascript:", "data:", "vbscript:",
        "blob:", "about:", "hwigoat:",
    ].iter().any(|prefix| lower.starts_with(prefix)) {
        return None;
    }
    // Reject ambiguous address-like input rather than silently sending it to search.
    if !raw.chars().any(char::is_whitespace) && raw.contains(['.', '/', '\\', '@', ':']) {
        return None;
    }
    let mut search = Url::parse("https://search.naver.com/search.naver").ok()?;
    search.query_pairs_mut().append_pair("query", raw);
    (allowed_document(search.as_str()) == 4).then_some(search)
}
