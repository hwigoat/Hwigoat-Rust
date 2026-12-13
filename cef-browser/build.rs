// Compose the trusted toolbar once at build time. No replacement chain or
// second, permanently allocated copy in the browser process.
#[path = "src/embedded_chrome.rs"]
mod embedded_chrome;

fn main() {
    for path in [
        "build.rs",
        "src/embedded_chrome.rs",
        "../browser/src/ui.html",
        "src/chrome_public_beta.css",
        "src/chrome_transport.js",
        "src/chrome_adapter.js",
    ] {
        println!("cargo:rerun-if-changed={path}");
    }
    if std::env::var_os("CARGO_FEATURE_CEF_PREVIEW").is_some() {
        let input = std::fs::read_to_string("../browser/src/ui.html").expect("shared UI");
        let output = std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap());
        std::fs::write(output.join("chrome.html"), embedded_chrome::build_html(&input))
            .expect("CEF toolbar");
    }
}
