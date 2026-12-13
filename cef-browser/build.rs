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
        println!("cargo:rerun-if-changed=src/folder_picker.cpp");
        if std::env::var_os("CARGO_CFG_WINDOWS").is_some() {
            // The Windows SDK is required for native builds. Cross-host
            // cargo check with CEF documentation bindings only checks Rust.
            if cfg!(windows) || std::env::var_os("DOCS_RS").is_none() {
                cc::Build::new().cpp(true).flag_if_supported("/utf-8")
                    .file("src/folder_picker.cpp").compile("hwigoat_picker");
            }
            println!("cargo:rustc-link-lib=ole32");
            println!("cargo:rustc-link-lib=user32");
        }
        let input = std::fs::read_to_string("../browser/src/ui.html").expect("shared UI");
        let output = std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap());
        std::fs::write(output.join("chrome.html"), embedded_chrome::build_html(&input))
            .expect("CEF toolbar");
    }
}
