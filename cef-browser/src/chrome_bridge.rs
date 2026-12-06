//! Renderer capability is issued only to a browser-process designated chrome view.
use cef::*;
use std::{cell::RefCell, collections::BTreeSet, rc::Rc as Shared, sync::OnceLock};
const ROLE: &str = "hwigoat.chrome.v1";
pub(super) const MESSAGE: &str = "hwigoat.chrome.action";
// Serve immutable bundled HTML in the dedicated RequestContext, never in the
// ordinary site context. A short URL also avoids comparing serialized data URLs
// during renderer initialization. No file, DNS, or loopback HTTP server needed.
pub(super) const DOCUMENT:&str="https://hwigoat.localhost/chrome";
fn html()->&'static str {
    static HTML:OnceLock<String>=OnceLock::new();
    HTML.get_or_init(|| {
        include_str!("../../browser/src/ui.html")
            .replace("<script>\n'use strict';", "<script>\nwindow.ipc=Object.freeze({postMessage:s=>window.hwigoatChromeSend(s)});\n'use strict';")
            .replace("</script></body></html>", &format!("\n{}\n</script></body></html>",include_str!("chrome_adapter.js")))
            .replace("WebView2","CEF").replace("1.3.0 개발판","1.3.0 Beta 3 개발판")
    })
}
pub(super) fn trusted(frame:&Frame)->bool {
    frame.is_main()!=0 && CefString::from(&frame.url()).to_string()==DOCUMENT
}
pub(super) fn register(context:&RequestContext)->bool {
    let mut factory=ChromeDocument::new();
    context.register_scheme_handler_factory(Some(&CefString::from("https")),Some(&CefString::from("hwigoat.localhost")),Some(&mut factory))!=0
}
wrap_scheme_handler_factory! {
    struct ChromeDocument {}
    impl SchemeHandlerFactory {
        fn create(&self,_browser:Option<&mut Browser>,frame:Option<&mut Frame>,_scheme:Option<&CefString>,request:Option<&mut Request>)->Option<ResourceHandler>{
            use cef::wrapper::stream_resource_handler::StreamResourceHandler;
            let allowed=frame.is_some_and(|f|f.is_main()!=0)&&request.is_some_and(|r|CefString::from(&r.url()).to_string()==DOCUMENT&&CefString::from(&r.method()).to_string()=="GET");
            if !allowed {
                // Never fall back to the network for other paths on this origin.
                return Some(StreamResourceHandler::new(404,"Not Found".into(),"text/plain".into(),None,None));
            }
            let mut bytes=html().as_bytes().to_vec();
            // CEF copies the buffer in CefStreamReader::CreateForData.
            let stream=stream_reader_create_for_data(bytes.as_mut_ptr(),bytes.len())?;
            Some(StreamResourceHandler::new_with_stream("text/html".into(),stream))
        }
    }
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
            if !self.marked.borrow().contains(&browser.identifier()) || frame.is_main()==0 {return;}
            // V8 can be initialized before the committed URL is observable.
            // Never grant the capability in an unrelated document. The handler
            // and browser-process receiver independently require the exact URL.
            let url=CefString::from(&frame.url()).to_string();
            if !url.is_empty() && url!="about:blank" && url!=DOCUMENT {return;}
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
    pub(super) struct RenderApp { renderer: RenderProcessHandler }
    impl App {
        fn render_process_handler(&self)->Option<RenderProcessHandler>{
            Some(self.renderer.clone())
        }
    }
}
pub(super) fn renderer_app()->App {
    RenderApp::new(ChromeRenderer::new(Shared::default()))

}
