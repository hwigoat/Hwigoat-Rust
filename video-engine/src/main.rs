#[cfg(target_os = "linux")]
fn main() -> std::process::ExitCode {
    let args = cef::args::Args::new();
    let result = hwigoat_video_engine::preview::run(args.as_main_args(), std::ptr::null_mut());
    std::process::ExitCode::from(result.clamp(0, 255) as u8)
}

#[cfg(not(target_os = "linux"))]
fn main() {
    eprintln!("Windows: build and start the sandboxed CEF bootstrap according to README.md.");
    std::process::exit(1);
}
