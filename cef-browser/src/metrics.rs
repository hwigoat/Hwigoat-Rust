//! Fixture-only measurements. Elapsed time ends at the renderer's double-rAF
//! acknowledgement; it is not an OS compositor/presentation timestamp.
use crate::TabId;
use std::{
    fs::{File, OpenOptions},
    io::{self, BufWriter, Write},
    path::Path,
    time::Instant,
};

pub(crate) const MARKER: &str = "HWIGOAT_FIXTURE_FRAME:";
const HEADER: &str = "seq,tab,mode,status,elapsed_us,pip_in_measured_tab";

#[derive(Clone, Copy)]
struct Sample {
    seq: u32,
    tab: TabId,
    cold: bool,
    begin: Instant,
}

pub(crate) struct Ledger<W: Write = BufWriter<File>> {
    pending: Option<Sample>,
    seq: u32,
    out: W,
}

impl Ledger {
    pub(crate) fn open(path: &Path) -> io::Result<Self> {
        let file = OpenOptions::new().write(true).create_new(true).open(path)?;
        Self::new(BufWriter::new(file))
    }
}

impl<W: Write> Ledger<W> {
    fn new(mut out: W) -> io::Result<Self> {
        writeln!(out, "{HEADER}")?;
        Ok(Self {
            pending: None,
            seq: 0,
            out,
        })
    }

    pub(crate) fn start(&mut self, tab: TabId, cold: bool) -> io::Result<()> {
        self.stop("superseded")?;
        self.seq = self
            .seq
            .checked_add(1)
            .ok_or_else(|| io::Error::other("fixture sample counter exhausted"))?;
        self.pending = Some(Sample {
            seq: self.seq,
            tab,
            cold,
            begin: Instant::now(),
        });
        Ok(())
    }

    pub(crate) fn token(&self, tab: TabId) -> Option<u32> {
        self.pending.filter(|s| s.tab == tab).map(|s| s.seq)
    }

    pub(crate) fn acknowledge(&mut self, tab: TabId, title: &str) -> io::Result<()> {
        let Some((seq, pip)) = title.strip_prefix(MARKER).and_then(|s| s.split_once(':')) else {
            return Ok(());
        };
        let (Ok(seq), pip @ ("0" | "1")) = (seq.parse::<u32>(), pip) else {
            return Ok(());
        };
        if self.token(tab) == Some(seq) {
            self.record("ok", pip)?;
        }
        Ok(())
    }

    pub(crate) fn stop_if_tab(&mut self, tab: TabId, reason: &'static str) -> io::Result<()> {
        if self.token(tab).is_some() {
            self.stop(reason)?;
        }
        Ok(())
    }

    pub(crate) fn stop(&mut self, reason: &'static str) -> io::Result<()> {
        self.record(reason, "")
    }

    pub(crate) fn flush(&mut self) -> io::Result<()> {
        self.out.flush()
    }

    fn record(&mut self, status: &'static str, pip: &str) -> io::Result<()> {
        if let Some(s) = self.pending.take() {
            let elapsed = s.begin.elapsed().as_micros();
            let mode = if s.cold { "cold" } else { "warm" };
            writeln!(
                self.out,
                "{},{},{mode},{status},{elapsed},{pip}",
                s.seq, s.tab
            )
        } else {
            Ok(())
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stale_and_wrong_tab_results_cannot_end_new_probe() {
        let mut ledger = Ledger::new(Vec::new()).unwrap();
        ledger.start(1, true).unwrap();
        ledger.start(2, false).unwrap();
        for (tab, mark) in [
            (1, "HWIGOAT_FIXTURE_FRAME:2:0"),
            (2, "HWIGOAT_FIXTURE_FRAME:1:0"),
            (2, "HWIGOAT_FIXTURE_FRAME:2:malformed"),
        ] {
            ledger.acknowledge(tab, mark).unwrap();
            assert_eq!(ledger.token(2), Some(2));
        }
        ledger.acknowledge(2, "HWIGOAT_FIXTURE_FRAME:2:1").unwrap();
        ledger.acknowledge(2, "HWIGOAT_FIXTURE_FRAME:2:1").unwrap();
        let text = String::from_utf8(ledger.out).unwrap();
        let lines: Vec<_> = text.lines().collect();
        assert_eq!(lines.len(), 3);
        assert!(lines[1].starts_with("1,1,cold,superseded,"));
        assert!(lines[2].starts_with("2,2,warm,ok,"));
        assert!(lines[2].ends_with(",1"));
    }

    #[test]
    fn closing_unrelated_tab_does_not_cancel_pending_sample() {
        let mut ledger = Ledger::new(Vec::new()).unwrap();
        ledger.start(3, false).unwrap();
        ledger.stop_if_tab(4, "closed").unwrap();
        assert_eq!(ledger.token(3), Some(1));
        ledger.stop_if_tab(3, "closed").unwrap();
        assert_eq!(ledger.token(3), None);
        assert!(
            String::from_utf8(ledger.out)
                .unwrap()
                .contains("1,3,warm,closed,")
        );
    }
}
