// The only beta entry point is a confirmed command from our own settings UI.
fn start_choice(_request: &str) -> bool {
    use std::os::windows::process::CommandExt;
    use std::process::{Command, Stdio};
    use std::io::Read;
    let request=upgrade_request();
    let Some(root) = update_root() else {return false;};
    let Ok(mut child) = Command::new(root.join("update-agent-261214_1.2.6.exe"))
        .args(["--optin-next", &std::process::id().to_string(), &request])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).creation_flags(0x08000000).spawn() else {return false;};
    if !child.stdin.take().is_some_and(|mut input| input.write_all(format!("1.3.0b_pb {request}").as_bytes()).is_ok()){return false;}
    let Some(mut response)=child.stdout.take() else {return false;};
    let (tx,rx)=std::sync::mpsc::channel();
    std::thread::spawn(move||{
        let mut ack=[0u8;2];
        let _=tx.send(response.read_exact(&mut ack).is_ok() && ack==*b"OK");
    });
    rx.recv_timeout(std::time::Duration::from_secs(12)).unwrap_or(false)
}

// Keep existing shortcut targets. Do not start WebView2 or its stable updater
// after the new engine is committed. Fail closed on an unverifiable runtime.
fn next_committed() -> Result<bool,Box<dyn std::error::Error>> {
    use std::os::windows::process::CommandExt;
    let Some(root)=update_root() else {return Ok(false);};
    let receipt=fs::read_to_string(root.join("installed-version.txt")).unwrap_or_default();
    if receipt.trim()!="261214_1.2.6" {return Ok(false);}
    let mode=fs::read_to_string(root.join("next-channel.txt"))?;
    if mode.trim()=="stable"{return Ok(false);}
    if mode.trim()!="1.3.0b_pb"{return Err("채널 정보를 확인할 수 없습니다.".into());}
    std::process::Command::new(root.join("update-agent-261214_1.2.6.exe"))
        .arg("--open-next").creation_flags(0x08000000).spawn()?;
    Ok(true)
}
