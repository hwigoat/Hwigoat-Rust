# Windows download acceptance

Test the ordinary installed browser with a disposable profile. Start `python cef-browser/tools/download_recovery_fixture.py`, then open its printed loopback URL. Select a disposable local Save As location. Fixture bytes are inert; do not open the downloaded file.

1. Stable download: pause from the real Download pane, resume, then compare SHA-256 with the fixture output. Repeat and cancel, and verify the ordinary pane no longer offers Resume for the canceled item. Verify completed-folder reveal opens the chosen folder, not the file.
2. Interruption: select Reset, start the interrupted transfer and wait for the pane to show it interrupted. Restore connectivity from the fixture page. Use Resume when offered and check that the item completes, the server observed a resumed byte range, and the final SHA-256 matches. Engine-native automatic recovery may complete the transfer before a manual click; if so it does not establish the manual Resume control. A browser refusal of a particular retry is not a successful resume.
3. Interruption row does not block app or tab close. After its owner is closed the item must not show a stale callback. Confirm active downloads still follow the ordinary close rules.
4. Private download parity remains disabled in this build. When implemented, test that actions and metadata are scoped to the originating private tab, are not shown from normal or other private tabs, and are not retained in normal history after closing it. A future allowance must preserve default safe destination selection and not expose local file paths to the renderer. An optional browser-export Blob test should verify exact text bytes without weakening the general navigation allowlist.

The unit test checks the allowlist of transient network reasons only. The loopback protocol can be tested separately. Neither replaces the ordinary Windows download-pane test.
