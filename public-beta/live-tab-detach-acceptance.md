# Live tab detach design checkpoint

This verification branch probes the native operation, not the product feature. It starts the exact pinned Windows sandboxed CEF runtime on a disposable loopback page, creates two Alloy Views windows, retains one BrowserView across a move between them, checks the CEF browser identifier and destination window, then closes the source. The fixture requires the same document nonce and unsaved form value, with exactly one main-document HTTP request. It does not deliver the tab drag gesture, guarantee keyboard or media continuity, or change the public candidate.

## Integrating a successful probe

1. Replace the singleton chrome pointer with a CEF UI-thread registry keyed by authenticated chrome browser ID and owning WindowId. Preserve the existing bundled chrome main-frame, origin and identity checks; never accept a renderer-supplied owner in isolation.
2. Give stored content a stable tab ID and shared registry for its current owner. Route title, location, download, fullscreen and PiP callbacks through current ownership. Keep request context and private/download policy with the view across a move.
3. Stage destination and verify it can accept the tab. Remove the retained view from the source panel without closing its browser. Commit ownership only once native adoption succeeds. Restore the original panel and ownership on failure, without opening a duplicate tab or spawning a separate browser process. Treat fullscreen, active downloads, PiP and private tabs as explicit policies, not incidental behavior.
4. Wire the existing HTML drop-outside signal only after native ownership is reliable. Validate a real mouse drag out, drop into another window and drag back; test aborted detach, focus, mixed DPI, unsaved form, audible video and session restart. Add a coordinated profile writer and start/exit updater behavior tied to the final window rather than any window.
5. Keep the original 1.2.4 data untouched. Once supported, extend the existing signed two-window Windows fixture to verify both restored windows and their selected tabs.
