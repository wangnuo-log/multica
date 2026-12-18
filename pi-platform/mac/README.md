# Multica PI on Intel Macs

This local desktop distribution uses AppKit and WKWebView on macOS 13 or later.
The existing-site option connects only to the system-trusted HTTPS endpoint
at localhost port 13130. It does not manage that deployment. The independent
option uses Docker Desktop with Compose v2 and the desktop-linux context.
Complete Docker Desktop's first-run setup before using it.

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
bash build.sh "$out" 1.0.2
```

The resulting DMG contains an ad hoc signed app and an Applications link.
It has no Developer ID signature or notarization. Do not disable Gatekeeper.
This build is intended for local verification only.

## Operation

Drag the app into Applications and launch the installed copy. Choose a site
in the app menu. A new independent site takes an email address and password,
generates its own database secret and TLS identity and creates an instance
administrator, workspace and empty ledger. Sign in with those same details.
Only the gateway publishes a loopback port (24130). No model account,
agent runtime or background chat/task archive worker is included.

The independent site uses a random Compose project recorded under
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

Launch the installed app with `--self-test` for a separate QA profile on
24132. It generates a disposable administrator password, uses nonpersistent
WebKit storage and records the rendered login page under Multica PI QA.
It never selects the user's regular site. This is an opt-in test with real
Docker volumes. Keep its data separate.

For HTTP persistence tests, use a new private directory named check.
Create a private credentials file containing a synthetic email and random
password as JSON. From the installed Contents/Resources directory, run
`bash start.sh "$check" 24131 < "$check/credentials"`. Run smoke.py with
the absolute check path and seed, stop only that fixture's containers,
rerun start.sh and repeat smoke.py with verify. Never use production data.
