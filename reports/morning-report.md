# NightWatch morning report

Pillow (8.0.0 to 13.0.0) and urllib3 (1.24.1 to 2.8.0) were successfully updated to patch vulnerabilities.
Django upgrades from 2.2.0 to 5.2.19 were reverted due to breaking changes across major versions.
This matters because your application avoids downtime, but Django remains vulnerable.
Look at the Django upgrade path first to plan a safer, incremental migration.

Cycles: 5  |  Fixed and verified: 3  |  Reverted: 2

| # | Package | From | To | Chosen by | Result | At |
|---|---|---|---|---|---|---|
| 1 | django | 2.2.0 | 5.2.19 | omega triage agent | reverted | 2026-12-23 17:29:04 |
| 2 | django | 2.2.0 | 5.2.19 | omega triage agent | reverted | 2026-12-23 17:44:24 |
| 3 | pillow | 8.0.0 | 13.0.0 | omega triage agent | fixed | 2026-12-23 17:59:44 |
| 4 | pillow | 8.0.0 | 13.0.0 | omega triage agent | fixed | 2026-12-23 23:15:24 |
| 5 | urllib3 | 1.24.1 | 2.8.0 | omega triage agent | fixed | 2026-12-23 23:30:51 |
