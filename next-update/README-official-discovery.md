# Isolated official release discovery candidate

The dedicated WebView2 update protocol can be discovered through a fixed public
GitHub Releases API route for the Hwigoat repository. Asset names, paths,
stable version order and statuses are allowlisted, and the exact tag is checked
again before trusting the bounded signed metadata. The API host cannot redirect;
the sole permitted asset redirect is HTTPS to GitHub's dedicated release-asset
host, with no referrer, credentials or cookies. The updater does not read
proxy settings from the environment or accept substitute URLs or trust roots.

The constructor refuses to run without a compile-time Ed25519 publisher key
and has no runtime key override. The transport-injection seam is unexported
and used by in-memory test fixtures. The signed Required notice is display-only
at discovery: no file is downloaded automatically by Discover, and Download
returns authenticated bytes only. It checks for changed or withdrawn exact
metadata immediately before and after acquisition. Neither method can alter
preferences, dismiss a prompt, stage/overwrite an executable, launch a process,
write to a profile, or publish to the feed.

This branch is not connected to the launcher, browser UI, installed apps or live
deployments. Production still needs audited build-key wiring, user-visible
update behavior, durable scheduling, authenticated signing and upload, and
separate checked migration for eligible legacy versions. Tests contact no live
release endpoint; expected HTTP replies and fixture signing keys stay in memory.
