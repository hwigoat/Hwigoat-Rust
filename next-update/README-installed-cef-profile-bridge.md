# Installed 1.3.0b CEF opt-in migration (not a release)

This separate Start-menu action is for the legacy **installed** 1.3.0b
opt-in (1.2.6 dated compatibility or 1.2.7), not the standalone CEF ZIP.
Close the old CEF and Next first. Run authenticated Next Setup but do not
launch the new browser yet. Choose **Import installed CEF beta data**.
Default **No** reads no old session contents and creates no destination.
An already present Next profile is never overwritten or merged.

The route has no arbitrary path or traversal. It checks the fixed legacy
receipt and mode, verifies the existing bridge installer using the historical
pinned public verification identity and original signed manifest, then
verifies the exact retained public 1.3.0b archive and matching extracted
bootstrap before using the fixed legacy-issued nested data directory.
Only durable tabs, bookmarks, shortcuts and some settings are copied
to an absent Next profile. History, cookies, credentials, private data,
folder permissions and old servicing/channel choices are not copied.

Windows CI reconstructs the exact legacy opt-in layout, uses real archived
CEF binaries and real v1.2.7 public signed installer/manifest/signature,
and runs CEF in that nested data placement with synthetic preferences.
It does not claim a real historical legacy install or actual user sign-in.
The early dated compatibility receipt is accepted by the same signed rule,
but this specific native matrix exercises the 1.2.7 receipt.
