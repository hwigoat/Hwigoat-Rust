# Coherent 1.3.1d transition verification
This isolated checkout combines three previously separate verified changes at their exact source revisions:
- `30d77dc5aa855ffa93023c5ba7fcaccbdb8a1cf3`, genuine numeric legacy successor and no redistribution of historical unsigned stock binaries;
- `94090fcb67a8e7a9a463960483a07ef39865cf96`, verified managed Setup and separate consent-only legacy/CEF import actions;
- `619732ba031888fd62f2f6a9eda33afca75c378c`, signed managed channel control and local verified rollback independent of the network.

All sides share base `54d33cb1068fcd5f395c681fec20b1ecc0e5cd92`. The changes affect disjoint files
and the branch's workflow runs all three lanes from the same source revision. No real release
or secret permission is provisioned by the workflow.

The extended census at `fa6789cfc613ed8a8cf93fb39ebdd5e95f4eded2` is the fourth exact source parent/ancestry path. Its
`legacy-maintenance/stage_census.py` and `legacy-maintenance/early_cohorts_windows.go.txt` files are carried as exact
Git blobs (not regenerated). The new workflow runs the same 21 strict known local identities using all 22
public installer aliases in disposable Windows profiles, and also exercises the actual `stage_census.py`
build through the managed UI handoff. Both independently signed test layers use the same reviewed source
revision, but ephemeral fixture keys and different builds do not establish identical installer bytes.

## Coverage boundaries
Legacy first-time handoff preserves existing browser/profile, advances only the legacy maintenance
receipt, and opens independent managed Setup through the old browser after normal close.
The old local recovery pair is never bundled, and no missing legacy binaries are created.
Managed automatic updates stay off by default and require explicit choice. Where opted in, a valid,
fresh signed policy is still needed; pause, missing/invalid control and stale policy do not authorize
an ordinary update. Local recovery uses the retained preverified managed slot and keeps the
monotone floor. Legacy, standalone CEF and installed CEF imports are separate user decisions.

For already-installed managing users the current update controls appear through the installed helper's
Update settings action. This branch does not create a new browser-internal update button. Unmeasured, modified, CEF-opted-in or update-disabled early installs are not automatically eligible. Exact stock 1.2.6 to stock 1.2.7 is checked
with original signed published bytes; the new installer and managed handoff use ephemeral, separate
fixture keys. This does not prove accepted publication of the new bytes with the old production key
or Windows publisher signing. Production release assets and feed are untouched.
