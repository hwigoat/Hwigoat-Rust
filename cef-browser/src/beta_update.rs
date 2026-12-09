//! Native About panel's preview-only updater bridge.
//!
//! Status is presentation data, not authorization. The sibling updater alone
//! verifies release signatures, checks the staged manifest again on restart,
//! and activates a side-by-side CEF preview. Never use the stable updater or
//! any executable path supplied by the status file.

use serde_json::Value;
use std::{
    fs::File,
    io::Read,
    path::{Path, PathBuf},
    process::{Child, Command},
    sync::atomic::{AtomicU64, Ordering},
    time::{SystemTime, UNIX_EPOCH},
};

const DATA_DIR: &str = "HwigoatRust130CefUpdatePreview";
const BROWSER: &str = "HwigoatRustCef.exe";
const HELPER: &str = "HwigoatRustCefUpdatePreview.exe";
const STATUS_LIMIT: u64 = 16_384;
// Progress is presentation only, but never display bogus counts above the
// signed-payload / ZIP32 ceiling this channel can reasonably stage.
const PROGRESS_LIMIT: u64 = u32::MAX as u64;
const STAGE: &str = "--cef-stage-preview";
const RESTART: &str = "--cef-restart-preview";
static REQUESTS: AtomicU64 = AtomicU64::new(0);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum UpdatePhase {
    Idle,
    Unavailable,
    Checking,
    Downloading,
    Verifying,
    Ready,
    Current,
    Error,
    Restarting,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct UpdateSnapshot {
    pub(crate) phase: UpdatePhase,
    pub(crate) status: String,
    pub(crate) percent: Option<u8>,
    pub(crate) received: Option<u64>,
    pub(crate) total: Option<u64>,
    pub(crate) version: Option<String>,
}

impl UpdateSnapshot {
    fn new(phase: UpdatePhase) -> Self {
        let status = match phase {
            UpdatePhase::Idle => "서명된 개발판 업데이트를 확인할 수 있습니다.",
            UpdatePhase::Unavailable => {
                "이 개발판에서는 서명된 자동 업데이트를 사용할 수 없습니다."
            }
            UpdatePhase::Checking => "서명된 개발판 업데이트 확인 중",
            UpdatePhase::Downloading => "업데이트 다운로드 중",
            UpdatePhase::Verifying => "다운로드한 업데이트 검증 중",
            UpdatePhase::Ready => "다시 시작하면 업데이트가 적용됩니다.",
            UpdatePhase::Current => "받을 수 있는 새 개발판이 없습니다.",
            UpdatePhase::Error => "업데이트하지 못했습니다. 현재 버전을 계속 사용할 수 있습니다.",
            UpdatePhase::Restarting => "업데이트를 적용하려고 다시 시작합니다.",
        };
        Self {
            phase,
            status: status.into(),
            percent: None,
            received: None,
            total: None,
            version: None,
        }
    }

    pub(crate) fn can_restart(&self) -> bool {
        self.phase == UpdatePhase::Ready && self.version.is_some()
    }
}

pub(crate) struct UpdateController {
    helper: Option<PathBuf>,
    state_path: Option<PathBuf>,
    operation: Option<Child>,
    request: Option<String>,
    snapshot: UpdateSnapshot,
}

impl UpdateController {
    pub(crate) fn new() -> Self {
        let local = std::env::var_os("LOCALAPPDATA").filter(|value| !value.is_empty());
        let state_path = local
            .map(PathBuf::from)
            .filter(|path| path.is_absolute())
            .map(|base| base.join(DATA_DIR).join("upgrade-state.json"));
        let helper = if cfg!(windows) {
            std::env::current_exe()
                .ok()
                .and_then(|exe| sibling_helper(&exe))
        } else {
            None
        };
        let phase = if state_path.is_some() && helper.is_some() {
            UpdatePhase::Idle
        } else {
            UpdatePhase::Unavailable
        };
        Self {
            helper,
            state_path,
            operation: None,
            request: None,
            snapshot: UpdateSnapshot::new(phase),
        }
    }

    pub(crate) fn snapshot(&self) -> &UpdateSnapshot {
        &self.snapshot
    }

    // Presentation-only availability check, using the same configured helper as start().
    pub(crate) fn unavailable_reason(&self) -> Option<&'static str> {
        if self.state_path.is_none() || self.helper.is_none() {
            Some("이 개발판에서는 자동 패치를 사용할 수 없습니다.")
        } else if !self.helper.as_ref().is_some_and(|helper| helper.is_file()) {
            Some("개발판 업데이터 실행 파일이 없습니다.")
        } else {
            None
        }
    }

    pub(crate) fn is_checking(&self) -> bool {
        self.operation.is_some()
    }

    /// Start (or retry) the helper asynchronously. No process is started
    /// under the stable root, on unsupported systems or for a missing helper.
    pub(crate) fn start(&mut self) -> bool {
        if self.operation.is_some() || self.snapshot.phase == UpdatePhase::Restarting {
            return false;
        }
        let (Some(helper), Some(_)) = (&self.helper, &self.state_path) else {
            self.snapshot = UpdateSnapshot::new(UpdatePhase::Unavailable);
            return false;
        };
        if !helper.is_file() {
            self.snapshot = UpdateSnapshot::new(UpdatePhase::Unavailable);
            return false;
        }
        let request = new_request();
        match helper_command(helper).arg(STAGE).arg(&request).spawn() {
            Ok(child) => {
                self.operation = Some(child);
                self.request = Some(request);
                self.snapshot = UpdateSnapshot::new(UpdatePhase::Checking);
                true
            }
            Err(_) => {
                self.snapshot = UpdateSnapshot::new(UpdatePhase::Error);
                false
            }
        }
    }

    /// Poll only while the stage process is alive; expose Ready only once the
    /// process exits successfully, after its staging and lock cleanup.
    pub(crate) fn poll(&mut self) -> bool {
        let Some(stage) = self.operation.as_mut() else {
            return false;
        };
        let finished = match stage.try_wait() {
            Ok(None) => None,
            Ok(Some(status)) => Some(status.success()),
            Err(_) => Some(false),
        };
        if self.snapshot.phase == UpdatePhase::Restarting {
            if finished.is_some() {
                // A successful restart leaves this process entirely. If the
                // helper exits while the old window is still open, e.g. the
                // page canceled its close, unlock the UI for another check.
                self.operation.take();
                self.snapshot = UpdateSnapshot::new(UpdatePhase::Error);
                return true;
            }
            return false;
        }
        let next = self
            .state_path
            .as_ref()
            .zip(self.request.as_deref())
            .and_then(|(path, request)| read_status(path, request));
        let before = self.snapshot.clone();
        if let Some(success) = finished {
            self.operation.take();
            self.snapshot = match next {
                Some(state)
                    if success
                        && matches!(
                            state.phase,
                            UpdatePhase::Ready
                                | UpdatePhase::Current
                                | UpdatePhase::Error
                                | UpdatePhase::Unavailable
                        ) =>
                {
                    state
                }
                _ => UpdateSnapshot::new(UpdatePhase::Error),
            };
        } else if let Some(next) = next
            && !next.can_restart()
        {
            self.snapshot = next;
        }
        self.snapshot != before
    }

    /// Only called from an explicit action in trusted native UI. If the
    /// helper starts, the browser should close normally so the helper can wait
    /// for this browser PID, validate the prepared package and restart.
    pub(crate) fn request_restart(&mut self) -> bool {
        if self.operation.is_some() || !self.snapshot.can_restart() {
            return false;
        }
        let (Some(helper), Some(version), Some(request)) = (
            self.helper.as_ref(),
            self.snapshot.version.as_ref(),
            self.request.as_ref(),
        ) else {
            return false;
        };
        let result = helper_command(helper)
            .arg(RESTART)
            .arg(std::process::id().to_string())
            .arg(version)
            .arg(request)
            .spawn();
        match result {
            Ok(child) => {
                self.operation = Some(child);
                self.snapshot = UpdateSnapshot::new(UpdatePhase::Restarting);
                true
            }
            Err(_) => {
                self.snapshot = UpdateSnapshot::new(UpdatePhase::Error);
                false
            }
        }
    }
}

fn sibling_helper(exe: &Path) -> Option<PathBuf> {
    if !exe.is_absolute() || !exe.file_name()?.to_str()?.eq_ignore_ascii_case(BROWSER) {
        return None;
    }
    Some(exe.parent()?.join(HELPER))
}

fn helper_command(helper: &Path) -> Command {
    let mut cmd = Command::new(helper);
    if let Some(parent) = helper.parent() {
        cmd.current_dir(parent);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd
}

fn new_request() -> String {
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos() as u64;
    let seq = REQUESTS.fetch_add(1, Ordering::Relaxed);
    format!("{}-{stamp}-{seq}", std::process::id())
}

fn read_status(path: &Path, request: &str) -> Option<UpdateSnapshot> {
    let file = File::open(path).ok()?;
    let mut data = Vec::new();
    file.take(STATUS_LIMIT + 1).read_to_end(&mut data).ok()?;
    if data.len() as u64 > STATUS_LIMIT {
        return None;
    }
    decode_status(&data, request)
}

fn decode_status(data: &[u8], request: &str) -> Option<UpdateSnapshot> {
    let state: Value = serde_json::from_slice(data).ok()?;
    if state.get("request")?.as_str()? != request {
        return None;
    }
    let phase = match state.get("phase")?.as_str()? {
        "checking" => UpdatePhase::Checking,
        "downloading" => UpdatePhase::Downloading,
        "verifying" => UpdatePhase::Verifying,
        "ready" => UpdatePhase::Ready,
        "current" => UpdatePhase::Current,
        "error" => UpdatePhase::Error,
        "unavailable" | "disabled" => UpdatePhase::Unavailable,
        _ => return None,
    };
    let mut snapshot = UpdateSnapshot::new(phase);
    if let Some(version) = state
        .get("version")
        .and_then(Value::as_str)
        .filter(|v| valid_version(v))
    {
        snapshot.version = Some(version.to_owned());
    }
    if phase == UpdatePhase::Ready && snapshot.version.is_none() {
        return None;
    }
    if phase == UpdatePhase::Downloading {
        let received = state.get("received").and_then(Value::as_u64);
        let total = state.get("total").and_then(Value::as_u64);
        if let Some((received, total)) = received
            .zip(total)
            .filter(|(n, d)| *d > 0 && *d <= PROGRESS_LIMIT && n <= d)
        {
            snapshot.received = Some(received);
            snapshot.total = Some(total);
            let percent = (received * 100 / total) as u8;
            snapshot.percent = Some(percent);
            snapshot.status = format!(
                "업데이트 다운로드 중 · {} / {} · {percent}%",
                bytes_label(received),
                bytes_label(total)
            );
        }
    }
    Some(snapshot)
}

fn valid_version(value: &str) -> bool {
    let mut parts = value.split('.');
    (0..3).all(|_| {
        parts.next().is_some_and(|s| {
            !s.is_empty()
                && s.bytes().all(|ch| ch.is_ascii_digit())
                && s.parse::<u32>().is_ok_and(|n| n.to_string() == s)
        })
    }) && parts.next().is_none()
}

fn bytes_label(bytes: u64) -> String {
    let mib = 1 << 20;
    let kib = 1 << 10;
    if bytes >= mib {
        format!("{:.1} MiB", bytes as f64 / mib as f64)
    } else if bytes >= kib {
        format!("{:.1} KiB", bytes as f64 / kib as f64)
    } else {
        format!("{bytes} B")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn status_rejects_unrelated_request_and_invalid_ready_version() {
        let valid = br#"{"request":"92-100-0","phase":"ready","version":"1.3.1"}"#;
        assert!(decode_status(valid, "92-100-0").unwrap().can_restart());
        assert!(decode_status(valid, "92-100-1").is_none());
        for version in [
            "1.3.1-beta2",
            "1.03.1",
            "1.3.1.0",
            "1.3.exe",
            "1.3.+1",
            "1.3.4294967296",
            "../",
        ] {
            let body =
                serde_json::json!({"request":"92-100-0", "phase":"ready", "version":version});
            assert!(decode_status(&serde_json::to_vec(&body).unwrap(), "92-100-0").is_none());
        }
    }

    #[test]
    fn progress_is_bounded_and_legacy_helpers_are_indeterminate() {
        let value = |received, total| {
            let data = serde_json::json!({"request":"4","phase":"downloading","received":received,"total":total});
            decode_status(&serde_json::to_vec(&data).unwrap(), "4").unwrap()
        };
        let progress = value(64 << 20, 256 << 20);
        assert_eq!(progress.percent, Some(25));
        assert!(progress.status.ends_with("25%"));
        assert_eq!(value(0, 1).percent, Some(0));
        assert_eq!(value(8, 8).percent, Some(100));
        assert_eq!(value(9, 8).percent, None);
        assert_eq!(value(0, 0).percent, None);
        assert_eq!(value(1, u64::MAX).percent, None);
        let legacy = decode_status(br#"{"request":"4","phase":"downloading"}"#, "4").unwrap();
        assert_eq!(legacy.percent, None);
        assert!(!legacy.can_restart());
    }

    #[test]
    fn signature_verification_and_offline_states_cannot_restart() {
        for phase in ["checking", "verifying", "current", "error", "unavailable"] {
            let body = serde_json::json!({"request":"4","phase":phase,"version":"1.3.1","received":5,"total":5});
            let state = decode_status(&serde_json::to_vec(&body).unwrap(), "4").unwrap();
            assert!(!state.can_restart());
            assert_eq!(state.percent, None);
        }
    }

    // An inert child of the test runner, not a browser/production command.
    #[test]
    #[ignore = "child process fixture invoked only by its parent test"]
    fn updater_child_fixture() {
        let mut one = [0_u8; 1];
        let _ = std::io::stdin().read(&mut one);
    }

    #[test]
    fn ready_requires_helper_exit_and_canceled_restart_unblocks_ui() {
        fn fixture_child() -> Child {
            Command::new(std::env::current_exe().unwrap())
                .args(["updater_child_fixture", "--ignored"])
                .stdin(std::process::Stdio::piped())
                .stdout(std::process::Stdio::null())
                .spawn()
                .unwrap()
        }

        fn poll_finished(controller: &mut UpdateController) {
            let start = std::time::Instant::now();
            while controller.is_checking() && start.elapsed() < std::time::Duration::from_secs(5) {
                controller.poll();
                std::thread::sleep(std::time::Duration::from_millis(10));
            }
            assert!(!controller.is_checking());
        }

        let request = new_request();
        let temp = std::env::temp_dir().join(format!("beta2-update-fixture-{request}.json"));
        let ready = serde_json::json!({"request":request, "phase":"ready", "version":"1.3.1"});
        std::fs::write(&temp, serde_json::to_vec(&ready).unwrap()).unwrap();
        let mut controller = UpdateController {
            helper: None,
            state_path: Some(temp.clone()),
            operation: Some(fixture_child()),
            request: Some(request.clone()),
            snapshot: UpdateSnapshot::new(UpdatePhase::Checking),
        };
        assert!(!controller.poll());
        assert!(!controller.snapshot().can_restart());
        drop(controller.operation.as_mut().unwrap().stdin.take());
        poll_finished(&mut controller);
        assert!(controller.snapshot().can_restart());

        // The old browser still exists after the restart helper exits, as
        // happens when a page declines CEF's graceful close.
        controller.operation = Some(fixture_child());
        controller.snapshot = UpdateSnapshot::new(UpdatePhase::Restarting);
        assert!(!controller.poll());
        drop(controller.operation.as_mut().unwrap().stdin.take());
        poll_finished(&mut controller);
        assert_eq!(controller.snapshot().phase, UpdatePhase::Error);

        std::fs::write(&temp, vec![b' '; STATUS_LIMIT as usize + 1]).unwrap();
        assert!(read_status(&temp, &request).is_none());
        std::fs::remove_file(temp).unwrap();
    }

    #[test]
    fn request_ids_do_not_repeat_and_missing_helper_stays_offline() {
        let request1 = new_request();
        assert_ne!(request1, new_request());
        assert!(
            request1.len() <= 64 && request1.bytes().all(|ch| ch.is_ascii_digit() || ch == b'-')
        );
        assert!(sibling_helper(Path::new(BROWSER)).is_none());
        let fixture = std::env::temp_dir();
        assert!(sibling_helper(&fixture.join("OtherBrowser.exe")).is_none());
        assert_eq!(
            sibling_helper(&fixture.join(BROWSER)),
            Some(fixture.join(HELPER))
        );
        let mut controller = UpdateController {
            helper: None,
            state_path: Some(fixture.join("unused")),
            operation: None,
            request: None,
            snapshot: UpdateSnapshot::new(UpdatePhase::Idle),
        };
        assert!(!controller.start());
        assert_eq!(controller.snapshot().phase, UpdatePhase::Unavailable);
        assert!(!controller.is_checking());
        assert!(!controller.poll());
        assert!(!controller.request_restart());
    }
}
