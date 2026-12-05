//! Renderer-independent tab rules. Unknown renderer activity is not permission to unload.
pub fn display_content(active: bool, settings_overlay: bool) -> bool {
    active && !settings_overlay
}

pub fn memory_hint(
    enabled: bool,
    active: bool,
    downloading: bool,
    auth: bool,
    quiet: impl FnOnce() -> bool,
) -> bool {
    enabled && !active && !downloading && !auth && quiet()
}

pub struct ReleaseContext {
    pub active: bool,
    pub private: bool,
    pub has_view: bool,
    pub visible: bool,
    pub downloading: bool,
    pub auth: bool,
    pub audio_quiet: bool,
    pub media_known_safe: bool,
}

pub fn can_release(s: ReleaseContext) -> bool {
    !s.active
        && !s.private
        && s.has_view
        && !s.visible
        && !s.downloading
        && !s.auth
        && s.audio_quiet
        && s.media_known_safe
}

// Automatic destructive release is disabled until the host can classify active
// video/PIP and unsaved edits. The saved preference is retained across versions.
pub const fn automatic_release_ready() -> bool {
    false
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn no_native_audio_probe_for_foreground_or_protected_tabs() {
        for (active, download, auth) in [
            (true, false, false),
            (false, true, false),
            (false, false, true),
        ] {
            assert!(!memory_hint(true, active, download, auth, || panic!(
                "unexpected COM probe"
            )));
        }
    }
    #[test]
    fn never_auto_discard_when_media_state_is_unknown() {
        let safe = ReleaseContext {
            active: false,
            private: false,
            has_view: true,
            visible: false,
            downloading: false,
            auth: false,
            audio_quiet: true,
            media_known_safe: true,
        };
        assert!(can_release(ReleaseContext {
            media_known_safe: true,
            ..safe
        }));
        assert!(!can_release(ReleaseContext {
            media_known_safe: false,
            ..safe
        }));
        assert!(!can_release(ReleaseContext {
            downloading: true,
            ..safe
        }));
        assert!(!can_release(ReleaseContext {
            active: true,
            ..safe
        }));
    }
    #[test]
    fn settings_overlay_hides_site_controllers() {
        assert!(display_content(true, false));
        assert!(!display_content(true, true));
        assert!(!display_content(false, false));
    }
}
