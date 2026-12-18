# Standalone CEF public-beta transition

1.3.0's no-asset formal release points at 1.3.0_pb. The exact 1.3.0_pb
and 1.3.0b_pb public ZIP executables do not ship the new updater. Their
**standalone** extraction uses the same independent CEF profile.

After closing the old CEF browser normally, run the verified Next Setup
once. Before opening the new browser, choose **Import CEF beta data**
from the Start menu. **No** is the default. **Yes** validates the active
managed browser, then reuses the bounded CEF metadata converter to create
an otherwise absent Next profile without launching the browser. It never
overwrites an existing Next profile or changes the old CEF files. Selected
saved plain web tabs, bookmarks, shortcuts and settings may migrate.
Login, cookies, passwords, history, private tabs and folder permissions
do not migrate. Settings do not turn on future updates automatically.

The managed 1.3.0b installed by the old 1.2.6/1.2.7 opt-in helper is
different: its profile lives in a private, separate servicing location,
not the source this button reads. Keep that CEF profile in place. Its
known stock return route can restore the old stable browser and profile;
a direct transfer from that managed CEF profile is outside this proof.
Only fixture signatures are used here; no live updates or release.
