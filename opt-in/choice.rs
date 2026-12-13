// The only beta entry point is a confirmed command from our own settings UI.
fn start_choice(request: &str) -> bool {
    use std::os::windows::process::CommandExt;
    use std::process::{Command, Stdio};
    let Some(root) = update_root() else {return false;};
    let Ok(mut child) = Command::new(root.join("update-agent-261214_1.2.6.exe"))
        .args(["--optin-next", &std::process::id().to_string(), request])
        .stdin(Stdio::piped()).creation_flags(0x08000000).spawn() else {return false;};
    child.stdin.take().is_some_and(|mut input| input.write_all(format!("1.3.0_pb {request}").as_bytes()).is_ok())
}

// Keep existing shortcut targets. Do not start WebView2 or its stable updater
// after the new engine is committed. Fail closed on an unverifiable runtime.
fn next_committed() -> Result<bool,Box<dyn std::error::Error>> {
    use std::os::windows::process::CommandExt;
    let Some(root)=update_root() else {return Ok(false);};
    let receipt=fs::read_to_string(root.join("installed-version.txt")).unwrap_or_default();
    if receipt.trim()!="1.3.0" {return Ok(false);}
    let result=std::process::Command::new(root.join("update-agent-261214_1.2.6.exe"))
        .arg("--open-next").creation_flags(0x08000000).status()?;
    if !result.success(){return Err("베타 파일 검증 또는 시작에 실패했습니다.".into());}
    Ok(true)
}
