# Multica PI on Intel Macs

Version 2 uses a bundled SwiftUI interface and an in-process SQLite store
on macOS 13 or later. Launch always enters the personal workspace. It does
not need Docker, a running web server, a network or a Multica account.
Team access and the optional WebKit compatibility window are separate.

## Build

On an Intel Mac with Swift and Command Line Tools, provide approved local
Linux amd64 release images for the five services named in images.sh, plus
the matching PI workbench image built from pi-platform/Dockerfile. Use only
redistributable, inspected images without business data or secrets. The
private offline payload and signing credentials are outside the repository.

```bash
cd pi-platform/mac
out=$(mktemp -d "$HOME/PI-build.XXXXXX")
WORKBENCH_IMAGE=pi-workbench:local bash images.sh "$out"
bash build.sh "$out" 2.0.0
```

The resulting DMG contains an ad hoc signed app and an Applications link.
It has no Developer ID signature or notarization. Do not disable Gatekeeper.
This build is intended for local verification only.

## Operation

Drag the app into Applications and launch the installed copy. The private
database is library.sqlite in `~/Library/Application Support/Multica PI`.
Files imported from the editor are copied under Attachments. Back up
the whole directory with the app closed. This local storage is readable by
the same macOS user and has no additional application-level encryption.

Team mode uses the system-trusted HTTPS endpoint at localhost port 13130.
Sign in, select a workspace and request a refresh to read the default
project and issue pages. Only an explicit save keeps a single offline copy
of those records (including descriptions) across restarts. The copy remains
readable after logout until removed or replaced by the Mac user. Team
credentials are not stored by the native client. The compatibility window
has a separate WebKit session. Sign out of it separately when needed.

To share one personal task, choose it in the team composer. Review the
title, supply a separate message and select a target project. Confirmation
creates an independent team issue, without private comments, descriptions
or files. There is no automatic upload, offline write queue or conflict
merge. Do not retry an ambiguous submission before checking the server.

## Version 1 compatibility

The separate full workbench window connects to the existing team service
or starts the old isolated Compose deployment. Only this last option
requires Docker Desktop with Compose v2 and the desktop-linux context.
Legacy site data is kept in place and is not merged into the new SQLite
store. A new legacy site creates its own admin, workspace and empty ledger.
The legacy gateway uses loopback port 24130. No model account, agent
runtime or background chat/task archive worker is included.

The legacy independent site uses a random Compose project recorded under
`~/Library/Application Support/Multica PI`. Keep the entire directory
private, including site.env, TLS files, project ID and workspace ID.
Database and upload volumes belong to Docker Desktop. Quitting the app
leaves the containers available. Check startup.log if launch fails.
Never reset Docker Desktop or remove volumes to troubleshoot an upgrade.

Mount a trusted newer DMG and use the app menu to compare versions offline.
Before upgrading, stop writes and back up the site directory, PostgreSQL
and uploads together. Quit and replace only the app bundle. Reopening
reuses the site identity, named volumes and bind mounts. A different server
schema requires separate migration and restore testing.

## Verification

Launch the installed binary with `--self-test` for an isolated local profile
under Multica PI Offline QA. On an empty profile this seeds synthetic
projects, tasks, comments, a graph, an expense, a calendar event and a
result. A second invocation verifies persistence. Both runs capture the
native views while switching to the team login and back. The test does
not log into any server. Check the result and failure files and the PNGs.

For HTTP persistence tests, use a new private directory named check.
Create a private credentials file containing a synthetic email and random
password as JSON. From the installed Contents/Resources directory, run
`bash start.sh "$check" 24131 < "$check/credentials"`. Run smoke.py with
the absolute check path and seed, stop only that fixture's containers,
rerun start.sh and repeat smoke.py with verify. Never use production data.

To test the team API use a dedicated synthetic fixture from the preceding
step. Compile the test executable separately. The fixture build accepts
only the test server on 24131 with its matching TLS certificate. The test
sends one synthetic issue and comment and writes to the fixture directory.

```bash
swiftc -D TEAM_FIXTURE Library.swift Team.swift Model.swift tests/TeamCheck.swift -o "$out/team-test"
"$out/team-test" "$check"
# Stop the synthetic server before exercising the cached copy.
"$out/team-test" "$check" offline
```
