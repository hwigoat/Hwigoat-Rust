# Early numeric successor candidate, no release

This is a separate staging path on top of the no-embed local-recovery
maintenance build. `stage_early.py` expands only the early identity preflight
whitelist: receipt plus exact historical read-only installed updater and
browser hash. It does not replace the existing signed pending/self check,
signature pin, high-water, natural close, rollback, stock recovery or
independent Next setup gates.

The exact admitted inputs are stock `1.0.3`, `1.1.2`, `1.2.4`, internal
`1.2.6` (displayed differently in that release), and `261208_1.2.6b`.
Public stock evidence: [50207684931](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/50207684931).
The existing allowlist still handles signed legacy stable routes already in the
base stage. The other historic signed releases are **not** added by
association: verify their exact installed identity and native behavior
before expanding this whitelist. Unknown, altered, foreign-channel or
update-less installs must use a separately authenticated setup; do not
override their updater or change their receipt. A stock 1.2.7 intermediate
does not serve these five early inputs.

The Windows test creates genuine old receipts by installing untouched public
packages in independent runner profiles. Its subsequent legacy updater is
source-equivalent and uses an ephemeral test signer with an internal offline
feed injection; real authored 1.2.8 setup performs the authenticated
transaction. Production stock trust is unchanged and never authorizes the
fixture package. The 1.2.8 display is test-only. No production key, release,
update asset or historical recovery executable is created or published.
