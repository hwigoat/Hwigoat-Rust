use std::path::PathBuf;

use url::{Origin, Url};

use crate::web_address;

#[derive(Debug)]
pub(crate) struct Launch {
    pub home: Url,
    pub fixture_origin: Option<Origin>,
    pub metrics: Option<PathBuf>,
    pub smoke_marker: Option<PathBuf>,
}

impl Launch {
    pub fn parse(args: impl IntoIterator<Item = String>) -> Result<Self, &'static str> {
        let (mut video, mut lab, mut fixture, mut metrics, mut smoke_marker) =
            (None, None, false, None, None);
        for arg in args {
            if arg == "--lab-fixtures" && !fixture {
                fixture = true;
            } else if let Some((key, value)) = arg.split_once('=') {
                if value.is_empty() {
                    return Err("Empty launch argument");
                }
                match key {
                    "--video-url" if video.is_none() => {
                        video = Some(web_address(value).ok_or("Invalid video URL")?);
                    }
                    "--lab-url" if lab.is_none() => {
                        lab = Some(web_address(value).ok_or("Invalid fixture URL")?);
                    }
                    "--lab-metrics" if metrics.is_none() => metrics = Some(PathBuf::from(value)),
                    "--video-smoke-marker" if smoke_marker.is_none() => {
                        smoke_marker = Some(PathBuf::from(value));
                    }
                    _ => return Err("Unsupported or duplicate launch argument"),
                }
            } else {
                return Err("Unsupported or duplicate launch argument");
            }
        }
        if fixture {
            let home = lab.ok_or("An explicit loopback fixture URL is required")?;
            if video.is_some()
                || home.scheme() != "http"
                || home.host_str() != Some("127.0.0.1")
                || home.path() != "/fixture"
                || home.query().is_some()
                || home.fragment().is_some()
            {
                return Err("Fixtures require only http://127.0.0.1:PORT/fixture");
            }
            return Ok(Self {
                fixture_origin: Some(home.origin()),
                home,
                metrics,
                smoke_marker,
            });
        }
        if lab.is_some() || metrics.is_some() || smoke_marker.is_some() {
            return Err("Fixture switches require --lab-fixtures");
        }
        Ok(Self {
            home: video.ok_or("Use --video-url=<absolute HTTP(S) URL>")?,
            fixture_origin: None,
            metrics: None,
            smoke_marker: None,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(args: &[&str]) -> Vec<String> {
        args.iter().map(|arg| arg.to_string()).collect()
    }

    #[test]
    fn partner_url_keeps_query_but_rejects_file_credentials_and_flags() {
        let launch =
            Launch::parse(args(&["--video-url=https://example.test/watch?a=1&b=2"])).unwrap();
        assert_eq!(launch.home.query(), Some("a=1&b=2"));
        assert!(launch.fixture_origin.is_none());
        for invalid in [
            "--video-url=file:///home/private",
            "--video-url=javascript:1",
            "--video-url=https://u:p@example.test/",
            "--no-sandbox",
            "--video-url=",
        ] {
            assert!(Launch::parse(args(&[invalid])).is_err(), "{invalid}");
        }
        assert!(
            Launch::parse(args(&[
                "--video-url=https://one/",
                "--video-url=https://two/"
            ]))
            .is_err()
        );
    }

    #[test]
    fn native_marker_can_only_be_requested_in_loopback_fixture_mode() {
        assert!(
            Launch::parse(args(&[
                "--video-url=https://example.test/",
                "--video-smoke-marker=unexpected.txt"
            ]))
            .is_err()
        );
        assert!(
            Launch::parse(args(&[
                "--lab-fixtures",
                "--lab-url=https://example.test/fixture"
            ]))
            .is_err()
        );
        let launch = Launch::parse(args(&[
            "--lab-fixtures",
            "--lab-url=http://127.0.0.1:9130/fixture",
            "--video-smoke-marker=ok.txt",
        ]))
        .unwrap();
        assert!(launch.fixture_origin.is_some());
        assert_eq!(
            launch.smoke_marker.as_deref(),
            Some(std::path::Path::new("ok.txt"))
        );
    }
}
