# First setup for 1.3.1b and 1.3.1c portable users

These standalone WebView2 builds do not ship a managed updater. A new,
explicit, Authenticode-verified setup installs the companion per-user; it
does not edit the old browser executable. Never use a test-signed package
on a real profile.

Save work and fully close all old windows before Setup. The b/c releases
already use the current Next profile. Do not use the 1.2.x import command;
it protects this existing profile against replacement. Setup probes with
a disposable profile, then leaves the existing session for the first
normal launch. The automatic-update choice defaults to No.

To return, close all managed and portable windows and manually run the
untouched original EXE. Do not use both concurrently: b/c and d share the
writable profile, and historical binaries do not take the managed lock.
This is not managed Recovery: a first setup does not create a rollback slot
from an unsigned original. Managed Recovery only activates a verified
retained slot.

The isolated Windows proof uses released ZIPs, ephemeral signatures and
synthetic profiles. It checks session hash at setup and retention of tabs,
bookmark and ordinary preferences on relaunch. Real cookies/sign-in and
concurrent stock/managed launch are not proven.
