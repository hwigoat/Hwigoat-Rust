//! One-directional handoff to the bundled, independently sandboxed CEF player.
use hwigoat_rust::shell::video_handoff_url;
use std::{
    path::{Path, PathBuf},
    process::Command,
};

const BUNDLE: &str = "video-engine";
const ENGINE: &str = "HwigoatVideoEngine.exe";

fn sidecar(exe: &Path) -> Option<PathBuf> {
    Some(exe.parent()?.join(BUNDLE).join(ENGINE))
}

pub fn launch_argument() -> Option<String> {
    std::env::args_os().skip(1).find_map(|arg| {
        arg.to_str()
            .and_then(|s| s.strip_prefix("--open-video="))
            .map(str::to_owned)
    })
}

pub fn launch(target: &str, private: bool) -> Result<(), String> {
    if private {
        return Err("시크릿 탭은 별도 영상 엔진으로 넘기지 않아요.".into());
    }
    let url = video_handoff_url(target, private)
        .ok_or("공개 HTTP(S) 영상 페이지 주소만 열 수 있어요.")?;
    let exe = std::env::current_exe().map_err(|_| "현재 프로그램 위치를 확인할 수 없어요.")?;
    let companion = sidecar(&exe).ok_or("영상 엔진 위치를 찾을 수 없어요.")?;
    let parent = companion
        .parent()
        .ok_or("영상 엔진 위치가 올바르지 않아요.")?;
    if !companion.is_file() || !parent.join("libcef.dll").is_file() {
        return Err("이 패키지엔 비디오 엔진이 없어요. video-engine 폴더가 포함된 개발판으로 실행해 주세요.".into());
    }
    // No shell parsing, no protocol handlers, no arbitrary executable argument.
    // The URL is the sole argument. Browser profile/cookies are never passed.
    Command::new(&companion)
        .arg(format!("--video-url={url}"))
        .current_dir(parent)
        .spawn()
        .map_err(|e| format!("영상 엔진을 시작하지 못했어요: {e}"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn package_path_is_fixed_relative_to_browser() {
        assert_eq!(
            sidecar(Path::new("preview/browser.exe")).unwrap(),
            Path::new("preview/video-engine/HwigoatVideoEngine.exe")
        );
    }
}
