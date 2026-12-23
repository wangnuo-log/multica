# Isolated source checks

On macOS, from the fork root, use a trusted local pnpm dependency tree
matching the commit, an offline Next font fixture with local font files, a
compatible Node executable, and a local Go image and module volume. Do not
point the build at a deployment. Use the dependency paths without trailing
slashes. The pnpm wrappers may reference their original dependency cache.

```sh
export WEB_DEPS=/absolute/path/to/pnpm-root
export FONT_FIXTURE=/absolute/path/to/fonts.cjs
export GO_MODULE_VOLUME=existing-go-module-cache
export GO_IMAGE=golang:1.26
bash pi-platform/tests/offline_source_build.sh "$(git rev-parse HEAD)"
```

The first output line identifies a new temporary directory. Check exit
status before using it. The archive contains tracked sources only. The
Go builder has no network, a read-only module cache and a fresh build
cache. Next uses sandbox-exec with external IP connections denied and
localhost allowed. The lockfile check does not authenticate cached
dependencies. Preserve inputs, logs and SHA256SUMS together. Next assigns
a new build ID, so compare route lists and static assets separately from
the server wrapper. Compiling test binaries does not execute tests.

Run only against a disposable network namespace with no egress, credentials
or host port bindings. Use the new bin/migrate and bin/server with a fresh
synthetic database. For the full-chain probe use bin as MEETING_PROBE_BIN
and follow server/internal/meetings/README.md. For the UI copy the entire
src/apps/web/.next/standalone tree to the isolated Node runtime and run
`HOSTNAME=127.0.0.1 PORT=9320 NEXT_TELEMETRY_DISABLED=1 REMOTE_API_URL=http://127.0.0.1:9313 node apps/web/server.js`
from that tree. Only use the loopback address of the isolated Go service.

## Member scope check

With the dashboard Python dependencies already installed, run
`PYTHONPATH=pi-platform/scripts:pi-platform/tests python3 -m unittest -v test_member_preflight`.
This helper accepts only trusted standalone synthetic snapshots
and a trusted GET function bound to the signed-in session and workspace.
The caller supplies the expected viewer ID, never a lookup by name.
The personal projection returns stored profile presence, plan revision
and feedback count for the caller only. The project projection requires
explicit membership and returns only human member and tagged-member
counts. It never opens the training database. The helper itself enables no directory export,
migration, or change to existing owner access is enabled. Changes between
the two scope reads invalidate results. This cannot detect a change that
has already been reversed or one after the last check.

## Optional member review on the isolated calendar workbench

The helper can also be exercised through a gated HTTP adapter. Both gates
default to off. Keep the existing member directory and training routes as
they are. For a disposable synthetic environment only:

- Set PI_MEMBER_REVIEW=1 independently on Web and the dashboard. Web controls
  the calendar panel. The dashboard controls the GET endpoint. Disabling
  Web alone does not disable the endpoint.
- Set PI_MEMBER_REVIEW_SNAPSHOT on the dashboard to an absolute, canonical
  directory containing only a trusted, read-only synthetic fixture. Under
  it, create synthetic-WORKSPACE_UUID using the canonical workspace UUID.
  This child contains .member-directory/members.sqlite3 and
  .member-training/plans.sqlite3 in the existing formats. Never point the
  adapter to a live directory. A directory name is not proof of provenance.
  For a local example see fixture() in test_member_review.py.
- Bind PI_GRAPH_CHAT_WORKSPACE_ID and the dashboard authentication check
  to that fixture's workspace and isolated Go service. Set DOCS_URL and
  REMOTE_API_URL on the isolated Web server. Keep all services offline.
- Open the workspace calendar, select personal or project scope and explicitly
  request counts. A connected workspace socket is required. The personal
  view shows stored profile presence, plan version and number of feedback
  entries. The project view requires explicit membership of an active
  project and shows the number of members and number with tags. Session
  changes, membership events and disconnection discard results. Refresh
  manually after reconnecting. No plan or feedback text is sent.

GET /docs/api/member-review accepts the session cookie, X-Workspace-ID
and X-Member-Viewer. The only optional query is project_id with one
canonical UUID. Responses are no-store. The adapter does not accept a
target member, bearer authentication, mutation, or a fallback data source.
Use PYTHONPATH=pi-platform/scripts:pi-platform/tests with
`python3 -m unittest -v test_member_review` and run
`vitest run board/components/member-review.test.tsx` from packages/views.
