# 1.3.1 visible opt-in updater window
This is a client UI candidate, not shipping firmware or an updater. Open
`index.html` from a local static server for the preview. Actual progress is derived
from the authorized update agent's byte counts and states, never approximated.
The browser host may expose it once when a signed 1.3.1 offer is eligible, with
no typing, modal, fullscreen, or private tab active. `나중에` and Esc should
preserve the installed version and suppress the startup prompt for that offer.
Do not emit any legacy 1.3.0b command from this window.
The button grants one attempt, not a persistent channel setting. The new host
must bind begin to a validated trusted origin and active window, nonce, existing
Ed25519 verification, and rollback. Wire that separately; this preview cannot
download or install. Verify at Windows display scale 100/125/150, keyboard-only,
and screen reader before replacing the existing legacy popup.
