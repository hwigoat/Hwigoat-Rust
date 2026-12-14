// One coordinator per locked profile, shared by every regular window.
// No browser page owns the decision, the marker or an IPC endpoint.
const INVITE_VERSION: &str = "1.3.0b_pb";

struct InviteProbe {
    window: u64,
    tab: u64,
    url: String,
    result: mpsc::Receiver<bool>,
    deadline: Instant,
}

struct NextInvite {
    marker: PathBuf,
    pending: bool,
    owner: Option<(u64, u64)>,
    probe: Option<InviteProbe>,
    next: Instant,
}

impl NextInvite {
    fn new(profile: &Path) -> Self {
        let marker = profile.join(format!("next-invite-{INVITE_VERSION}.seen"));
        let pending = matches!(marker.try_exists(), Ok(false))
            && update_root().is_some_and(|root| {
                fs::read_to_string(root.join("installed-version.txt"))
                    .is_ok_and(|v| v.trim() == "1.2.7")
                    && fs::read_to_string(root.join("next-channel.txt"))
                        .is_ok_and(|v| v.trim() == "stable")
                    && matches!(root.join("next-130b/installed").try_exists(), Ok(false))
            });
        Self {
            marker,
            pending,
            owner: None,
            probe: None,
            next: Instant::now() + Duration::from_millis(1200),
        }
    }

    // A focused search field is common on the default home page. Defer on
    // real keyboard activity without inspecting a single character of input.
    fn typing(&mut self) {
        if self.pending {
            self.probe = None;
            self.next = Instant::now() + Duration::from_secs(3);
        }
    }

    fn available(a: &App) -> bool {
        let size = a
            .window
            .inner_size()
            .to_logical::<f64>(a.window.scale_factor());
        !a.panel
            && !a.fullscreen.active()
            && !a.download_preview
            && !a.upgrade_banner
            && a.suggest_height == 0
            && size.width >= 364.0
            && size.height >= (a.bar() + 264) as f64
            && christmas_snow::foreground(a.window.hwnd())
            && a.tabs
                .get(a.active)
                .is_some_and(|t| !t.private && !t.audio.playing && t.view.is_some())
    }

    fn tick(
        &mut self,
        windows: &mut std::collections::BTreeMap<u64, LiveWindow>,
        now: Instant,
        idle: bool,
    ) -> Option<Instant> {
        if let Some((wid, tab)) = self.owner {
            let a = &mut windows.get_mut(&wid)?.app;
            if !a.invite {
                return None;
            }
            if !idle || a.active_id() != Some(tab) || !Self::available(a) {
                a.hide_invite();
                return None;
            }
        } else if !self.pending {
            return None;
        }
        if now < self.next {
            return Some(self.next);
        }
        self.next = now + Duration::from_secs(1);
        if !idle {
            self.probe = None;
            return Some(self.next);
        }
        let Some((&wid, w)) = windows
            .iter_mut()
            .find(|(_, w)| w.ready && w.started && Self::available(&w.app))
        else {
            self.probe = None;
            // Normal focus/resize/ready events wake the app.
            return None;
        };
        let a = &mut w.app;
        let tab = &a.tabs[a.active];
        let view = tab.view.as_ref()?;
        let id = tab.id;
        let url = tab.entry.url.clone();
        if !quiet_view(view)
            || live_source(view).as_deref() == Some("about:blank")
                && !url.starts_with("about:blank")
        {
            self.probe = None;
            if a.invite {
                a.hide_invite();
                return None;
            }
            return Some(self.next);
        }
        if let Some(check) = self.probe.take() {
            if check.window != wid || check.tab != id || check.url != url {
                return Some(self.next);
            }
            match check.result.try_recv() {
                Err(mpsc::TryRecvError::Empty) if now < check.deadline => {
                    self.probe = Some(check);
                    self.next = now + Duration::from_millis(150);
                }
                Ok(true) if self.pending => {
                    // Reserve the native clipped region first. No focus, resize of the
                    // content controller, app activation or modal loop on display.
                    a.invite = true;
                    a.layout_transient();
                    if !a.last_layout.get().is_some_and(|layout| layout.5) {
                        a.hide_invite();
                        return Some(self.next);
                    }
                    self.pending = false;
                    if fs::OpenOptions::new()
                        .write(true)
                        .create_new(true)
                        .open(&self.marker)
                        .is_err()
                    {
                        a.hide_invite();
                        return None;
                    }
                    self.owner = Some((wid, id));
                    a.sync();
                }
                Ok(true) => {}
                _ if a.invite => {
                    a.hide_invite();
                    return None;
                }
                _ => {
                    self.next = now + Duration::from_secs(2);
                }
            }
            return Some(self.next);
        }
        // A single boolean, only used to defer the notice. No page data or
        // callable host object crosses into the trusted UI. Muted video counts.
        let (tx, result) = mpsc::channel();
        let safe = r#"Boolean(document.readyState !== 'loading' && !document.fullscreenElement &&
            !document.pictureInPictureElement && !document.activeElement?.isContentEditable &&
            !Array.from(document.querySelectorAll('video,audio')).some(m => !m.paused && !m.ended))"#;
        if view
            .evaluate_script_with_callback(safe, move |s| {
                let _ = tx.send(s == "true");
            })
            .is_ok()
        {
            self.probe = Some(InviteProbe {
                window: wid,
                tab: id,
                url,
                result,
                deadline: now + Duration::from_secs(2),
            });
            self.next = now + Duration::from_millis(150);
        } else if a.invite {
            a.hide_invite();
            return None;
        }
        Some(self.next)
    }
}

impl App {
    fn hide_invite(&mut self) {
        self.invite = false;
        self.layout_transient();
        self.sync();
    }
}
