# Windows desktop acceptance for 1.3.0 Public Beta

Use a disposable Windows profile. Record the candidate Git SHA, Windows build, audio output device and selected IME. Run the same checks against public 1.2.4. Use the installed browser and its ordinary UI, not a fixture or an already-open preview profile.

## Audio and the tab indicator

1. Play a public music video at a known audible volume. Confirm sound and a playing indicator on its tab. Switch tabs for 30 seconds, then minimize for 30 seconds. Audio must continue; after restoring the window the background tab must still indicate playback.
2. Open a second audio source. Confirm both are audible individually. Run both, mute the first tab via the browser control and confirm only the second stays audible. Verify the first indicates mute, then unmute and confirm playback resumes without a reload. Pause a source and verify its playing indicator clears. Windows process-tree loopback may provide recording evidence but cannot by itself label tabs.
3. Record foreground output, background output, minimized output, live indicator and mute isolation separately. A muted fixture, advancing timer, screenshot or successful stream download alone is not audio evidence.

The signed rehearsal candidate `b68fc23` reports `playing: false` unconditionally; the tab indicator currently cannot pass. The CEF native mute control is separate. Do not enable `CefAudioHandler` only to detect playback: it captures audio and changes normal output. The preferred source is Chromium's audible state through a supported, pinned CEF API. Track [CEF #4333](https://github.com/chromiumembedded/cef/issues/4333) and [the upstream proposal](https://github.com/chromiumembedded/cef/pull/4335). Treat media-element/DevTools heuristics as partial at best; they do not establish audio parity.

## Korean IME

1. In ordinary installed mode, use Ctrl+L, switch to Microsoft Korean IME and compose `한글 테스트` using real keystrokes. Verify that no syllables disappear or duplicate, and that suggestions or navigation do not interrupt composition. After composition is committed, Enter should submit once.
2. In a fresh input, compose `한`, open the Hanja conversion candidate UI and select a candidate with the keyboard. The candidate-selection Enter must not navigate; the next deliberate Enter should submit. In a separate attempt, Esc should dismiss only the candidate menu without losing the Hangul or triggering navigation.
3. Record real composition, candidate selection, Esc, and exact submit count. Pasting text or running the fixture's native text field does not test the ordinary HTML omnibox.

Keep public deployment separate from these tests. The signed Windows installer rehearsal covers update selection against a private fixture, apply, migration and rollback; it does not cover audio, IME, cross-window tab detach, or the live update feed.
