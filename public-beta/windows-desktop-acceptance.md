# Windows desktop acceptance for 1.3.0 Public Beta

Use a disposable Windows profile. Record the candidate Git SHA, Windows build, audio output device and selected IME. Run the same checks against public 1.2.4. Use the installed browser and its ordinary UI, not a fixture or an already-open preview profile.

## Audio and the tab indicator

1. Play a public music video at a known audible volume. Confirm sound and a playing indicator on its tab. Switch tabs for 30 seconds, then minimize for 30 seconds. Audio must continue; after restoring the window the background tab must still indicate playback.
2. Open a second audio source. Confirm both are audible individually. Run both, mute the first tab via the browser control and confirm only the second stays audible. Verify the first indicates mute, then unmute and confirm playback resumes without a reload. Pause a source and verify its playing indicator clears. Windows process-tree loopback may provide recording evidence but cannot by itself label tabs.
3. Record foreground output, background output, minimized output, live indicator and mute isolation separately. A muted fixture, advancing timer, screenshot or successful stream download alone is not audio evidence.

The signed rehearsal candidate `b68fc23` reports `playing: false` unconditionally; the tab indicator currently cannot pass. The CEF native mute control is separate. Do not enable `CefAudioHandler` only to detect playback: it captures audio and changes normal output. The preferred source is Chromium's audible state through a supported, pinned CEF API. Track [CEF #4333](https://github.com/chromiumembedded/cef/issues/4333) and [the upstream proposal](https://github.com/chromiumembedded/cef/pull/4335). Treat media-element/DevTools heuristics as partial at best; they do not establish audio parity.

## Korean IME

### Positive control and input mode

- On the same interactive Windows desktop first compose `한글 테스트` and open the Hanja candidate list in Notepad or another built-in editor. Under Microsoft Korean **two-set** Hangul input, physical QWERTY positions `gksrmf xptmxm` compose the phrase and `gks` composes `한`. Use the keyboard's Hanja conversion key or the right-Ctrl shortcut where the selected IME layout supports it. If the editor cannot compose/select, mark **environment not covered**, not **browser failure**, and use a Windows client desktop with the working IME.
- The existing `compare.py` navigation helper sends Unicode text via `KEYEVENTF_UNICODE` and `VK_PACKET`; it does **not** exercise composition. Reuse the native foreground guard if automating, but use actual key positions or `KEYEVENTF_SCANCODE` with the working Korean IME. Record only synthetic test data. Don't substitute paste, Unicode injection or fixture textfield input.

### Ordinary installed omnibox

1. In ordinary installed mode, use Ctrl+L, switch to Microsoft Korean IME and compose `한글 테스트` using real keystrokes. Verify that no syllables disappear or duplicate, and that suggestions or navigation do not interrupt composition. After composition is committed, Enter should submit once.
2. In a fresh input, compose `한`, open the Hanja conversion candidate UI and select a candidate with the keyboard. The candidate-selection Enter must not navigate; the next deliberate Enter should submit. In a separate attempt, Esc should dismiss only the candidate menu without losing the Hangul or triggering navigation.
3. Record real composition, candidate selection, Esc, and exact submit count. Pasting text or running the fixture's native text field does not test the ordinary HTML omnibox.

4. Check candidate Esc first with no panel open, then in a mode where the app also handles Esc (such as browser F11 or a visible panel). The first Esc should dismiss the IME candidate without navigation or an app-level action; after the candidate is gone, a separate Esc should perform the normal app action if one is active. Verify this in Windows rather than inferring from the HTML guard. The pinned CEF high-priority native accelerator runs ahead of web key handling, but actual interaction with the IME has not been observed. Also retain the normal video-fullscreen Esc test with no IME candidate.

References: [Microsoft Korean IME](https://learn.microsoft.com/en-us/globalization/input/korean-ime), [Windows KEYBDINPUT](https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-keybdinput), [pinned CEF accelerator order](https://github.com/chromiumembedded/cef/blob/8127/include/views/cef_window.h#L337-L352).

Keep public deployment separate from these tests. The signed Windows installer rehearsal covers update selection against a private fixture, apply, migration and rollback; it does not cover audio, IME, cross-window tab detach, or the live update feed.
