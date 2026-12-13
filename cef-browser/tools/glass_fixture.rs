// Offline test adapter. No socket, CEF or path input from the renderer.
// The driver owns the temporary root and tears it down after this process.
#[path = "../src/local_files.rs"]
mod local_files;
use local_files::{Poll, Session};
use serde_json::{Value, json};
use std::io::{self, BufRead};

fn main() {
    let root = std::env::args_os().nth(1).expect("temporary fixture");
    let mut current = None;
    let mut token = 0;
    for line in io::stdin().lock().lines() {
        let m: Value = serde_json::from_str(&line.unwrap()).unwrap();
        let action = m["action"].as_str().unwrap();
        if action == "files_open" {
            token += 1;
            current = Some(Session::new(1, token));
            println!("null");
            continue;
        }
        if action == "files_close" || action == "private" {
            current = None;
            println!("null");
            continue;
        }
        let s = current.as_mut().unwrap();
        assert!(s.matches(1, m["value"].as_str().unwrap()) && !s.picking);
        let event = match action {
            "files_next" => match s.poll() {
                Poll::Pending => json!({"type":"wait"}),
                Poll::Failed => json!({"type":"error"}),
                Poll::Rows(rows, skipped, done) => {
                    let rows: Vec<_> = rows
                        .into_iter()
                        .map(|r| json!([r.id, r.name, r.folder, r.bytes, r.modified]))
                        .collect();
                    json!({"type":"rows","rows":rows,"done":done,"skipped":skipped})
                }
            },
            "files_stop" => {
                s.cancel();
                json!({"type":"stopped"})
            }
            _ => {
                let ok = match action {
                    "files_pick" => s.choose(root.clone().into()),
                    "files_up" => s.up(),
                    "files_reload" => s.start(),
                    "files_enter" => s.enter(m["id"].as_u64().unwrap()),
                    _ => false,
                };
                assert!(ok);
                json!({"type":"begin","label":s.label(),"up":s.can_go_up()})
            }
        };
        println!("{}", json!([s.token, s.rev, event]));
    }
}
