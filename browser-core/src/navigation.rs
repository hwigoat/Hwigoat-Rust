pub fn allowed(s: &str) -> bool {
    if s.len() > 8192 || s.chars().any(char::is_control) {
        return false;
    }
    url::Url::parse(s)
        .map(|u| {
            matches!(u.scheme(), "http" | "https")
                && u.host_str()
                    .map(|h| {
                        !matches!(
                            h.trim_end_matches('.'),
                            "hwigoat.localhost" | "hwigoat-test.localhost"
                        )
                    })
                    .unwrap_or(false)
                && u.username().is_empty()
                && u.password().is_none()
        })
        .unwrap_or(false)
}
// Treat OAuth codes/tokens as transient. Do not persist or suggest them.
pub fn sensitive_url(s: &str) -> bool {
    let Ok(u) = url::Url::parse(s) else {
        return true;
    };
    let mut code = false;
    let mut state = false;
    let mut token = false;
    for (k, _) in u.query_pairs().chain(url::form_urlencoded::parse(
        u.fragment().unwrap_or("").as_bytes(),
    )) {
        match k.to_ascii_lowercase().as_str() {
            "code" => code = true,
            "state" | "session_state" => state = true,
            "access_token" | "id_token" | "refresh_token" | "oauth_token" | "samlresponse" => {
                token = true
            }
            _ => {}
        }
    }
    token || code && (state || auth_url(s))
}
pub fn safe_address(raw: &str) -> Option<String> {
    let s = raw.trim();
    if s.is_empty() || s.len() > 8192 || s.chars().any(char::is_control) {
        return None;
    }
    if let Some(u) = normalized_http(s) {
        return Some(u);
    }
    let lower = s.to_ascii_lowercase();
    if [
        "http:",
        "https:",
        "file:",
        "javascript:",
        "data:",
        "vbscript:",
        "blob:",
        "about:",
        "hwigoat:",
    ]
    .iter()
    .any(|p| lower.starts_with(*p))
        || (!s.contains(char::is_whitespace) && s.contains("://"))
    {
        return None;
    }
    // Do not send malformed credential-bearing host input to a search provider.
    if !s.contains(char::is_whitespace) && s.contains('@') && s.contains('.') && s.contains(':') {
        return None;
    }
    let u = address(s);
    if allowed(&u) {
        Some(u)
    } else {
        None
    }
}
pub fn normalized_http(s: &str) -> Option<String> {
    let u = url::Url::parse(s).ok()?;
    if allowed(s) {
        Some(u.to_string())
    } else {
        None
    }
}
pub fn address(s: &str) -> String {
    let s = s.trim();
    if let Some(u) = normalized_http(s) {
        return u;
    }
    if !s.contains(char::is_whitespace)
        && (s.contains('.') || s.starts_with("localhost"))
        && !s.contains("://")
    {
        if let Some(u) = normalized_http(&format!("https://{s}")) {
            return u;
        }
    }
    let mut u = url::Url::parse("https://www.google.com/search").unwrap();
    u.query_pairs_mut().append_pair("q", s);
    u.to_string()
}
pub fn auth_url(s: &str) -> bool {
    url::Url::parse(s)
        .ok()
        .filter(|u| u.scheme() == "https" && u.username().is_empty() && u.password().is_none())
        .and_then(|u| u.host_str().map(str::to_owned))
        .map(|h| {
            matches!(
                h.as_str(),
                "claude.ai"
                    | "www.claude.ai"
                    | "accounts.google.com"
                    | "login.microsoftonline.com"
                    | "login.live.com"
                    | "appleid.apple.com"
                    | "auth0.com"
            ) || h.ends_with(".claude.ai")
                || h.ends_with(".auth0.com")
        })
        .unwrap_or(false)
}
