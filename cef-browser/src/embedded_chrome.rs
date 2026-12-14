// Build-time transformations of the shared read-only HTML source.
pub fn build_html(source: &str) -> String {
    // Windows Git checkouts may use CRLF; normalize before matching the embedded UI markers.
    let mut original = source.replace("\r\n", "\n");
    assert_eq!(original.matches("<script>\n'use strict';").count(),1);
    assert_eq!(original.matches("</script></body></html>").count(),1);
    assert_eq!(original.matches(r#"<button data-a="theme">테마 전환</button>"#).count(), 1);
    // Geometry IPC is discarded by chrome_transport.js. Avoid forced
    // layout and per-tab JSON in CEF while keeping local drag feedback.
    let start = original.find("function reportTabGeometry(){").expect("tab geometry start");
    let end = original[start..].find("function paintDropPreview(){").expect("drop preview");
    original.replace_range(start..start + end, "");
    assert_eq!(original.matches("reportTabGeometry();paintDropPreview();").count(), 1);
    assert_eq!(original.matches("renderUpgrade(s);").count(), 1);
    original
        .replace("reportTabGeometry();paintDropPreview();","paintDropPreview();")
        .replace("renderUpgrade(s);", "if(s.panel)renderUpgrade(s);")
        .replace("default-src 'none'; script-src","default-src 'none'; connect-src 'self'; img-src https://hwigoat.localhost/fjord.webp; script-src")
        .replace(r#"<button data-a="theme">테마 전환</button>"#,
            r#"<button data-a="theme">테마 전환</button><button id="glassToggle" data-a="future_glass" aria-pressed="false" title="Hwigoat The Future Glass">휘고트 더 퓨처글래스</button>"#)
        .replacen("</style>",&format!("\n{}\n</style>",include_str!("chrome_public_beta.css")),1)
        .replace("<script>\n'use strict';", &format!("<script>\n'use strict';\n{}\n",include_str!("chrome_transport.js")))
        .replace("</script></body></html>", &format!("\n{}\n</script></body></html>",include_str!("chrome_adapter.js")))
        .replace(
            "시크릿 탭은 일반 프로필과 분리된 WebView2 InPrivate 모드를 사용합니다. 방문 기록·세션 복원에 저장되지 않습니다. 다운로드한 파일은 남으며 웹사이트 및 네트워크 관리자는 활동을 볼 수 있습니다.",
            "시크릿 탭은 일반 탭과 쿠키 및 사이트 저장소를 공유하지 않으며, 방문 기록과 탭 복원에 남지 않습니다. 현재 CEF 개발판은 시크릿 탭 다운로드를 지원하지 않습니다. 웹사이트나 네트워크 관리자로부터 활동을 숨기지는 않습니다.",
        )
        .replace("Hwigoat Rust","Hwigoat The Next").replace("HWIGOAT RUST","HWIGOAT THE NEXT")
        .replace("CEF 개발판","CEF 공개 베타").replace("WebView2","CEF").replace("1.3.0 개발판","1.3.0b Public Beta")
}
