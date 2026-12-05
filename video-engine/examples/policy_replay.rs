use hwigoat_video_engine::{Pressure, Tabs, web_address};
use std::collections::BTreeSet;

fn main() {
    println!("tabs,pressure,initial_resident,planned_release,resulting_resident,restore_needed");
    for count in [1_usize, 5, 20] {
        for pressure in [Pressure::Normal, Pressure::Elevated, Pressure::Critical] {
            let mut tabs = Tabs::default();
            let mut ids = Vec::new();
            for i in 0..count {
                let id = tabs.create(web_address("http://127.0.0.1:18751/fixture").unwrap());
                ids.push(id);
                tabs.activate(id, (i as u64) * 10);
                tabs.mark_resident(id, true);
                tabs.set_observation(id, true, BTreeSet::new());
            }
            let plan = tabs.candidates(pressure, 180_000);
            for &id in &plan {
                tabs.mark_resident(id, false);
            }
            let resident = tabs.iter().filter(|(_, tab)| tab.resident).count();
            let restore = tabs.activate(ids[0], 180_010).unwrap();
            println!(
                "{count},{pressure:?},{count},{},{resident},{restore}",
                plan.len()
            );
        }
    }
}
