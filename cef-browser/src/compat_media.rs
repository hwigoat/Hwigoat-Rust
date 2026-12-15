// Playback boundary: no renderer supplied paths, flags, cookies or filenames.
pub fn allowed(u: &url::Url) -> bool {
    hwigoat_browser_core::shell::video_handoff_url(u.as_str(),false).is_some() && u.username().is_empty() && u.password().is_none()
        && u.host_str().is_some_and(|h| h.trim_end_matches('.') != "hwigoat.localhost")
        && (u.scheme()=="https" || (u.scheme()=="http" && u.host_str()==Some("127.0.0.1")))
}

pub fn open(u: &url::Url) -> std::io::Result<()> {
    if !allowed(u) { return Err(std::io::ErrorKind::PermissionDenied.into()); }
    let exe=std::env::current_exe()?.with_file_name("media").join("Media.exe");
    std::process::Command::new(&exe).arg(u.as_str()).current_dir(exe.parent().unwrap())
        .env_remove("HWIGOAT_RETURN_EVENT").env_remove("HWIGOAT_UPDATE_EVENT").spawn()?;
    Ok(())
}

#[cfg(test)]
#[test]
fn site_only() {
    for u in ["https://hwigoat.localhost/","file:///C:/test","http://example.com",
              "https://a@site.example/","javascript:alert(1)"] {
        assert!(!allowed(&url::Url::parse(u).unwrap()));
    }
    assert!(allowed(&url::Url::parse("https://example.com/watch?v=1&x=2").unwrap()));
}
