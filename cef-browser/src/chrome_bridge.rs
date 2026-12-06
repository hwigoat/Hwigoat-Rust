//! Renderer capability is issued only to a browser-process designated chrome view.
use cef::*;
use std::{cell::RefCell, collections::BTreeSet, rc::Rc as Shared, sync::OnceLock};
const ROLE: &str = "hwigoat.chrome.v1";
pub(super) const MESSAGE: &str = "hwigoat.chrome.action";
pub(super) fn document() -> &'static str {
    static DOC: OnceLock<String> = OnceLock::new();
    DOC.get_or_init(|| {
        let html = include_str!("../../browser/src/ui.html")
            .replace("<script>\n'use strict';", "<script>\nwindow.ipc={postMessage:s=>window.hwigoatChromeSend(s)};\n'use strict';")
            .replace("</script></body></html>", &format!("\n{}\n</script></body></html>", include_str!("chrome_adapter.js")))
            .replace("WebView2", "CEF")
            .replace("1.3.0 개발판", "1.3.0 Beta 3 개발판");
        let alphabet=b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        let mut encoded=String::with_capacity(html.len()*4/3+32);
        encoded.push_str("data:text/html;base64,");
        for chunk in html.as_bytes().chunks(3) {
            let a=chunk[0] as usize; let b=*chunk.get(1).unwrap_or(&0) as usize; let c=*chunk.get(2).unwrap_or(&0) as usize;
            encoded.push(alphabet[a>>2] as char);
            encoded.push(alphabet[((a&3)<<4)|(b>>4)] as char);
            encoded.push(if chunk.len()>1 {alphabet[((b&15)<<2)|(c>>6)] as char} else {'='});
            encoded.push(if chunk.len()>2 {alphabet[c&63] as char} else {'='});
        }
        encoded
    })
}
pub(super) fn trusted(frame:&Frame)->bool {
    frame.is_main()!=0 && CefString::from(&frame.url()).to_string()==document()
}
pub(super) fn designation()->Option<DictionaryValue>{
    let d=dictionary_value_create()?;
    if d.set_bool(Some(&CefString::from(ROLE)),1)==0 {return None;}
    Some(d)
}
wrap_v8_handler! {
    struct SendChrome { frame: Frame }
    impl V8Handler {
        fn execute(&self, _name:Option<&CefString>, _object:Option<&mut V8Value>, arguments:Option<&[Option<V8Value>]>, _retval:Option<&mut Option<V8Value>>, _exception:Option<&mut CefString>)->i32{
            if !trusted(&self.frame) {return 0;}
            let Some(arg)=arguments.filter(|a|a.len()==1).and_then(|a|a[0].as_ref()).filter(|v|v.is_string()!=0) else {return 0;};
            let value=CefString::from(&arg.string_value()).to_string();
            if value.len()>32768 {return 0;}
            let Some(mut msg)=process_message_create(Some(&CefString::from(MESSAGE))) else{return 0;};
            let Some(list)=msg.argument_list() else{return 0;};
            list.set_size(1);
            if list.set_string(0,Some(&CefString::from(value.as_str())))==0{return 0;}
            self.frame.send_process_message(ProcessId::BROWSER,Some(&mut msg));
            1
        }
    }
}
wrap_render_process_handler! {
    struct ChromeRenderer { marked: Shared<RefCell<BTreeSet<i32>>> }
    impl RenderProcessHandler {
        fn on_browser_created(&self,browser:Option<&mut Browser>,extra:Option<&mut DictionaryValue>){
            if let (Some(browser),Some(extra))=(browser,extra)
                && extra.bool(Some(&CefString::from(ROLE)))!=0 {
                self.marked.borrow_mut().insert(browser.identifier());
            }
        }
        fn on_browser_destroyed(&self,browser:Option<&mut Browser>){
            if let Some(browser)=browser {self.marked.borrow_mut().remove(&browser.identifier());}
        }
        fn on_context_created(&self,browser:Option<&mut Browser>,frame:Option<&mut Frame>,context:Option<&mut V8Context>){
            let (Some(browser),Some(frame),Some(context))=(browser,frame,context) else{return;};
            if !self.marked.borrow().contains(&browser.identifier()) || !trusted(frame) {return;}
            let Some(global)=context.global() else{return;};
            let mut handler=SendChrome::new(frame.clone());
            let name=CefString::from("hwigoatChromeSend");
            if let Some(mut function)=v8_value_create_function(Some(&name),Some(&mut handler)){
                global.set_value_bykey(Some(&name),Some(&mut function),V8Propertyattribute::default());
            }
        }
    }
}
wrap_app! {
    pub(super) struct RenderApp {}
    impl App {
        fn render_process_handler(&self)->Option<RenderProcessHandler>{
            Some(ChromeRenderer::new(Shared::default()))
        }
    }
}
