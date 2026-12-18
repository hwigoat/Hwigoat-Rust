# Windows native local-only successor lane

This dedicated read-only Actions candidate runs two independent isolated profiles on Windows:
a real legacy maintenance installation with the exact historical recovery pair already local,
and the same installer with the old agent missing. The original Christmas-to-v1.2.7 run uses
unaltered public bytes and signatures; the new maintenance installer and managed package use
independent ephemeral fixture keys. Those paths do not prove production signature acceptance.

Neither installer build embeds the prior public Christmas PEs. When the exact pair exists,
the legacy recovery shortcut is labeled local and points only to the authenticated installer.
If the pair is absent, no new recovery shortcut or replacement payload is created. Existing
historic links are not edited by this variant. Recovery changes only a known legacy browser
executable; it never lowers the legacy maintenance receipt, changes Next, or changes profiles.

At the offline release gate, pass `-HistoricalReference C:\separate-review\OriginalChristmas-Setup.exe`
to `preflight/verify-release.ps1` along with the stage and the approved public publisher
identity and timestamp URL. The comparison file must be outside the delivery stage and the
ephemeral Windows signature snapshot. Its pinned browser and installer bytes are only read
to reject accidental redistribution; the stage inventory explicitly excludes them and any
extra artifact. The new setup/browser and legacy successor/browser still need trusted
Windows publisher signatures, timestamps, exact reviewed hashes, plus the existing signed
legacy, managed and channel metadata. The embedded-layout gate remains separate and unchanged
in trust. A green fixture does not authorize any production key, upload or release.
