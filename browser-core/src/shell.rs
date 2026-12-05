//! Browser-shell presentation contracts that do not depend on the web renderer.

pub fn video_handoff_url(value: &str, private: bool) -> Option<String> {
    use super::navigation::{allowed, auth_url, sensitive_url};
    // Transfer one explicit HTTP(S) URL, never the embedded browser profile.
    if private || !allowed(value) || auth_url(value) || sensitive_url(value) {
        return None;
    }
    url::Url::parse(value).ok().map(|u| u.to_string())
}

pub fn settings_section(value: &str) -> Option<&'static str> {
    match value {
        "appearance" => Some("appearance"),
        "performance" => Some("performance"),
        "tabs" => Some("tabs"),
        "library" => Some("library"),
        "downloads" => Some("downloads"),
        "shortcuts" => Some("shortcuts"),
        "keyboard" => Some("keyboard"),
        "about" => Some("about"),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn video_launch_rejects_private_tokens_and_non_web_targets() {
        let ok = "https://www.youtube.com/watch?v=test";
        assert_eq!(video_handoff_url(ok, false).as_deref(), Some(ok));
        for bad in [
            "file:///tmp/video.webm",
            "https://user:pass@example.org/",
            "https://example.org/?access_token=x",
            "https://accounts.google.com/",
        ] {
            assert!(video_handoff_url(bad, false).is_none(), "{bad}");
        }
        assert!(video_handoff_url(ok, true).is_none());
    }

    #[test]
    fn restored_settings_categories_have_fixed_routes() {
        for section in [
            "appearance",
            "performance",
            "tabs",
            "library",
            "downloads",
            "shortcuts",
            "keyboard",
            "about",
        ] {
            assert_eq!(settings_section(section), Some(section));
        }
        assert_eq!(settings_section("javascript:bad"), None);
        assert_eq!(settings_section(""), None);
    }
}
