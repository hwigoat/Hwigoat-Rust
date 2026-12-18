# Local-only legacy recovery variant (isolated, not a release)

`stage_local_recovery.py` overlays the verified maintenance staging source
without embedding historical Christmas 1.2.6 browser or installer PEs. No
new old-CEF downloads/startup are offered by this variant. Original old
publishers, existing recovery packages and their installed files outside the
explicitly verified local restoration remain unchanged. The new managed
Setup remains separate and independently authenticated.

Before a genuine legacy maintenance installation would replace its old
executable and normal backup, it checks the already-local exact Christmas
updater and then the active or immediate previous browser. Only byte-exact,
pinned files at the expected local, ordinary paths qualify, with bounded
reads. It preserves the browser locally in a never-overwritten snapshot
under the legacy maintenance root. It does not package, download, or
recreate the historical updater. If no eligible pair is present, maintenance
can still install; there is no historical rollback offer from an unavailable
source. There is no claim that every 1.x user has retained the old files.

An explicit restore checks the signed current maintenance receipt, stable
mode, exact installed maintenance browser, normal-close/idle condition,
and both local historical pins again under the old updater's own locks.
It only replaces the legacy executable. The updater file and high-water
receipt, current profile, and all managed Next bytes remain separate.
Wrong bytes, indirect paths, missing files and occupied mismatched snapshot
names cannot proceed and are not repaired from the internet. The older
browser may remain subject to Windows protections; this does not disable
Windows or assert that archived unsigned bytes will be runnable on all
machines. Existing old clients outside this variant are untouched.

The Windows fixture runs presence/absence, wrong active or retained bytes,
and path checks, compiles an inert (never run) maintenance installer and
confirms the exact public historical PE bytes do not occur in it. It also
uses the authentic historic hashed files in a disposable per-user pair to
test exact offline restoration **without running the historical binaries**.
This is only a local recovery and packaging check, not proof of a new
production signing run, live offer, or integrated release readiness.
Final Windows-publisher signing and a new exact-runtime all-cohort
maintenance/managed Setup rehearsal must happen separately.
