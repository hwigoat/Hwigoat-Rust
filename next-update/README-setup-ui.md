# Per-user setup UI prototype (no production packaging)

Prepare the same authenticated three-file Next bundle consumed by the current
launcher. Build the launcher with the immutable publisher public key supplied to
the linker. Do not use the fixture signer/key for a distributable build.

Run the installer front end as
`hwigoat-next-launcher.exe --setup-ui <canonical-stable-tag> <signed-bundle-dir>`.
It finishes local signature/archive/native-ready verification under the existing
per-user transaction before showing the first-run update choice. **No** is the
default. **Yes** is the only route to requesting signed mandatory updates after a
normal last close. The setup path neither starts a visible browser nor contacts
the update feed. A failed or forgotten choice leaves a new installation off.
The launcher opens the current verified slot via `--launch`.

`--update-settings-ui` revisits the same policy. `--recovery-ui` offers only the
previous authenticated retained slot. Confirmation defaults to **No** and a
separate exclusive last-close check still applies. Profile data and replay
protection are unchanged. None of these paths automatically relaunch the browser.

The prototype has a native Korean Windows dialog front end. It does not make
shortcuts, defaults, registry or machine-wide changes. A distributable setup
package that places the launcher in a durable install location, registers
per-user shortcuts and provides signing/release assets is still required.
Existing portable 1.3.1b/c builds cannot acquire the helper remotely; they need
this one-time authenticated setup or a separately validated legacy bridge. The
CI test uses only temporary roots and test signatures and never publishes.
