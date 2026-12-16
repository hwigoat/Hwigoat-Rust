# Windows WebView2 updater transaction candidate

This branch is not a release channel, is not called by a shipped browser, and
does not use production signing keys or modify release feeds. The Go code
selects and verifies only formal, exact-tag WebView2 offers with a pinned key
and a strict signed ZIP format. Staging accepts a single regular executable and
rechecks bytes written under the current user's cache root.

The trusted installer supplies a private, initialized directory and uses a
shared launch lease for every opened browser, held through the last window.
An exclusive update requires all leases to close. The transaction stages an
independent version slot, retains its signed archive, checks the staged bytes
and exact offer again immediately before the pointer is atomically committed.
It never overwrites the older executable or accesses a normal-profile path.
An incomplete slot cannot become active. Commit failure leaves the prior
pointer; a missing pointer with retained slots requires repair, not bootstrap.

Explicit recovery is a distinct action requiring the exact retained version
and a readiness probe. Cached signatures and executable bytes are verified.
The automatic floor remains at the highest committed version after recovery.
Install and activation APIs do not spawn browser processes; the Windows test
entry point supplies a bounded subprocess probe in a disposable smoke profile.
Production integration must implement the launch leases, authenticated
lookup, per-user root ACL, and normal-start handling before it is enabled.
Historical CEF, portable versions without an updater and 1.2.x need their own
signed bootstrap routes; this does not retrofit those releases.

Regular tests: set GO111MODULE=off and run `go test -v ./next-update`.
Opt-in Windows browser fixture: supply the exact SHA-256-verified Windows
1.3.1b and 1.3.1c ZIPs in a private disposable directory; set
HWIGOAT_NEXT_ACTIVATION_FIXTURES to that directory and run
`go test -count=1 -v -run '^TestHistoricalWindowsBrowserReadiness$' ./next-update`.
The branch-only Windows workflow uses synthetic signatures, historic packages,
and a WebView2 UI/DOM readiness marker. It does not publish or upload artifacts.
