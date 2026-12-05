# Large-session and Korean input checks before CEF migration

Beta 2 limits each window to 20 tabs (including private tabs). This is not a
migration budget. The current preview builds a new session from visible tabs,
so passing a legacy session through the preview's normal restore-and-save
path is not a lossless import. The original WebView2 install remains separate.

- Create a synthetic legacy session with 25 identifiable normal tabs, separate
  windows, and an active entry beyond the CEF limit. Verify each eligible entry
  appears exactly once either in a restored CEF tab or an explicit recoverable
  overflow list. Do not count credentials, private or filtered entries as
  successfully restored; verify the documented exclusions separately.
- Close and reopen, including after a failed migration attempt. Verify the same
  totals, order and active-entry intent, and verify hashes of the source files
  did not change. If overflow recovery is unavailable, the new migration must
  refuse the session and leave the original browser launchable. Do not copy
  real user data into CI or raise the live renderer budget just to make this pass.
- On a disposable interactive Windows account with Microsoft Korean IME, first
  prove real Hangul-to-Hanja composition in Notepad. In the browser use scan
  codes, not Unicode injection. With `한` in the omnibox, open the Hanja
  candidate list while a local suggestion matches. Exercise arrows, Escape
  and candidate-confirming Enter in independent attempts; none may navigate.
  Only the next deliberate Enter may submit, once. Verify no regular-profile
  suggestions in a private tab. Record native IME as untested when the
  independent composition check does not pass.
- The existing Windows address test proves explicit navigation for injected
  characters, not actual Korean IME composition. The original 20-tab speed
  results do not qualify either migration or larger sessions.
