# Combined official check and explicit apply (isolated)

The Windows launcher offers two opt-in native CLI operations:
- `--check-official`: reports a verified stable offer, if any, without
  downloading the executable or attempting an installation.
- `--apply-official <exact-stable-tag>`: checks for that exact current offer,
  authenticates/downloads, stages it in the current user's private temporary
  area, then reauthorizes it through the native activation transaction. Staging
  here is transient for the explicitly requested apply, not a persistent queue
  between commands.

The same compiler-embedded publisher key that authenticates installed slots
also authenticates official HTTP metadata. No flags, prefs, environment
variables, injected hostname or dynamic key change the trust route. The
library rejects a discrepancy between the install and feed keys before it uses
the network. Feed lookup is fixed to the official GitHub project and asset
allowlist. Returning Required notice doesn't authorize staging or switching.
Ordinary launcher startup never checks, stages, downloads or updates.

An explicit apply does not ask existing windows to close. Last-close lease
exclusion (including the browser-owned lease), exact current signed offer,
healthy disposable native process and normal close are required to advance the
active pointer and high-water. Explicit local recovery cannot lower that
high-water. Ctrl+C cancellation, a lost/withdrawn or changed offer, invalid
signature/hash, live browser, or any failed readiness leaves the old active
slot intact.

The branch-only Windows workflow uses in-memory reply fixtures for the combined
official route, under a disposable signed launcher slot. It separately
prepares ephemeral package signatures and repeats the actual native 1.3.1d
offline launcher/bootstrap/apply/recovery proof. It never requests public test
assets or touches an installed app; it does not publish, alter official feeds,
or bundle a production key. The CLI is not yet wired to settings/UI, stable
distribution, automatic scheduling, or the old-version bootstrap transport.
