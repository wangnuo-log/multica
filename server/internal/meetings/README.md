# Meeting storage rehearsal

These PostgreSQL objects are opt-in candidates outside the boot migration set.
Run the synthetic rehearsal from the repository root with
`PYTHONPATH=pi-platform/scripts python3 -m unittest discover -s pi-platform/tests -p meeting_postgres_probe.py -v`.
It requires the local pgvector/pgvector:pg17 image and starts a disposable, networkless
cluster without host mounts, host ports or a connection string.

| SQLite meetings | PostgreSQL pi_meeting | Contract |
| --- | --- | --- |
| workspace, id, user | workspace_id, id, organizer_id | Native UUIDs. Duplicate IDs within a workspace abort the batch, including different owners. |
| day, start, end | meeting_day, starts_at, ends_at | Beijing calendar day and wall clock minutes. Empty end maps to NULL. |
| title, location, url | same | Text, no link fetching. |
| details.kind, project_id | kind, project_id | Personal by default. Only project meetings carry a project. |
| details.participants, task_ids | participant_ids, issue_ids | Ordered UUID arrays. Keep inaccessible links for recovery. |
| other details | content | JSONB including agenda, minutes, materials and unknown extensions. Missing details default to an empty object. |
| revision | revision | Positive integer, defaults to 1. Edits compare and increment the version. |

Only a trusted server may supply the verified member and workspace. The read function
requires current human membership. Personal meetings belong to the organizer, team
meetings to the organizer and invitees, and project meetings to current project
viewers. Workspace roles do not bypass private project membership. Task visibility
is checked separately on every read; inaccessible links stay in storage. Only the
organizer with current meeting access can update minutes. The application must not
expose raw storage or administrative import/export calls to clients.

Rehearsal order: take a consistent SQLite backup, keep the source untouched, map one
workspace at a time, import atomically, compare normalized full rows, test access
and conflict handling, then export a fresh SQLite recovery copy and re-read it with
the old calendar. Repeat imports must match exactly. Abort on drift, invalid scope
or ambiguous keys. Before cutover the original is authoritative. After any native
writes freeze writers and use a verified fresh export for recovery, never overwrite
the original with a stale snapshot. Keep both copies. No dual writes. The current
web entry and SQLite service remain in use until a separate cutover.

The small probe applies only the platform migrations 001, 020, 034, 616, 630, 631 and 658 needed for
the fixture. It does not exercise the full migration chain or the Go HTTP layer.
Unknown organizers, invitees outside the workspace, missing projects and known
cross-workspace tasks abort staging. Missing tasks stay opaque. Review rejected
records separately without rewriting the source. Use restore_copy for one workspace and restore_workspaces for a combined file.
Pass the complete list of nonempty workspaces independently of the exported rows.
The latter rejects unexpected or missing scopes and permits identical meeting IDs
across workspaces. Freeze writes and reconcile row counts against a full source
inventory before considering cutover. The scope check alone cannot detect a
partial export within a workspace.
The recovery writer checks the SQLite file in a private staging directory, then
publishes it via a same-filesystem hard link that fails if the destination exists.

## Full-chain probe

Build both Linux binaries for the local PostgreSQL container architecture from
the same checkout. For example, from the repository root on Linux with Go, Docker
and a local pgvector/pgvector:pg17 image, run

```sh
export MEETING_PROBE_BIN="$(mktemp -d)"
(
  cd server &&
  CGO_ENABLED=0 go build -o "$MEETING_PROBE_BIN/migrate" ./cmd/migrate &&
  CGO_ENABLED=0 go test -c -o "$MEETING_PROBE_BIN/meetings.test" ./internal/meetings
) &&
PYTHONPATH=pi-platform/scripts python3 -m unittest discover -s pi-platform/tests -p meeting_full_probe.py -v
```

The probe runs the platform migration command on an empty disposable cluster,
compares all recorded versions with the checked-out up files, then installs
storage.sql separately. A recorded version can include conditionally skipped SQL.
The Go HTTP probe supplies synthetic identities at the post-auth boundary. It uses
the real workspace member lookup and human-actor guard. It does not test login.

## Isolated workbench integration

The Go server reads PI_MEETING_STORAGE at startup. Unset, empty or 0
keeps RouterOptions.EnableMeetingStorage false. Set it to 1 only on an
isolated server after loading storage.sql separately into a fresh staging
database. Other values fail startup. The startup check verifies the table
and the four runtime function signatures, not the schema contents, grants
or data. It never installs or migrates storage. Set PI_NATIVE_MEETINGS=1
on the isolated web server to use the Go routes in the calendar workbench.
If the WebSocket proxy changes Host, configure CORS_ALLOWED_ORIGINS on the
test backend with the exact browser origin including port. Keep origin
validation enabled. A successful upgrade alone does not prove authorization
change delivery. Verify an authenticated ping/pong and deny a nonmember.
Leave both switches off for normal use. The retained legacy entry uses SQLite.
There is no dual write or automatic fallback between stores.

* GET /api/meetings?day=YYYY-MM-DD lists visible meetings. The seven-day view
  requests each day separately. Only the organizer receives edit metadata.
* POST /api/meetings/schedule accepts the workbench schedule form. An empty
  revision creates a meeting. A positive revision string updates only the
  title, date, time and location. The audience and project stay fixed.
* PATCH /api/meetings/{id}/minutes requires revision and minutes. Omit tasks
  to keep links or pass a string of task UUIDs or issue URLs to replace them.
  An empty string clears accessible links. Both existing and proposed links
  must be visible to the organizer in this workspace at update time.
  Unavailable and stale targets share the same conflict response.

To run just the HTTP contract against the small fixture after building the
test binary as above, use the following from the repository root.

```sh
PYTHONPATH=pi-platform/scripts:pi-platform/tests python3 -m unittest -v meeting_write_probe.WriteContract.test_go_http
```


## Server boot verification

Use a disposable network-isolated PostgreSQL 17 instance with pgvector and
all platform migrations. Point DATABASE_URL exclusively at this fixture.
With a synthetic signed-in human workspace member, GET /api/meetings with
X-Workspace-ID and a valid day should return 404 by default. Enabling storage
before installing storage.sql must fail startup without creating pi_meeting.
After staging the SQL run the following from server/ using that test database.

    MEETING_PROBE=synthetic go test ./cmd/server -run '^TestMeetingStorage' -count=1 -v

Check for two explicit PASS lines. TestMain can exit successfully without
running tests when the database is unavailable. Start the actual cmd/server
binary with the backend flag enabled and a fresh synthetic login. Verify
the day endpoint returns 200, an anonymous request 401, a nonmember 404
and a mismatched X-Calendar-Member 403. A cookie-based schedule POST must
require CSRF. Read the created synthetic meeting back via the Web proxy.
Use only the disposable fixture for this test, never a deployed service.

### Concurrent password-session writes

Run `pi-platform/tests/meeting_session_probe.py` with Python 3.12 inside a
disposable, networkless container sharing the test server's network namespace.
Use a fresh migrated PG database with storage.sql applied, the actual server
on loopback port 9313, password login and PI_MEETING_STORAGE=1. Never expose
ports or mount an existing database. Use UUID(int=n) for these test IDs:

* Workspace 1, private project 2, member 3 (v@example.invalid), owner 4
  (o@example.invalid). Both belong to project 2. Both test accounts share
  a randomly generated disposable password passed through stdin each run.
* Issue 5 belongs to project 2. Private project 13 has no members. No meetings.

Run the probe with argument `concurrent`. It creates team meeting 90,
checks participant denial and races two updates against revision 2. Require
one success, one conflict and identical readback. Move issue 5 to project 13
in the disposable database. Run again with argument `hidden`. Require a
rejected attempt to clear links followed by a successful notes-only edit.
Check that the sole row in pi_meeting has revision 4 and issue_ids still
contains exactly UUID(int=5). Discard the isolated runtime after the check.

### Two-instance schedule and minutes race

Use the fresh networkless password-session fixture above, before either
single-server phase. Start two independent server processes on 9313 and
9314 with one temporary signing secret and one synthetic database. Run
`meeting_multi_probe.py` alongside `meeting_session_probe.py` in the isolated
network namespace, supplying the temporary password on stdin. Mount a new
empty shared directory at /gate. The controller uses this protocol for
each round N (1 then 2):

1. On lockN, start a transaction in a separate database connection. Run
   `SELECT revision FROM pi_meeting FOR UPDATE` and require a single row at
   revision 2N. Create lockN.ok.
2. On firstN, observe one waiting meeting write in pg_stat_activity
   (active, wait_event_type Lock, schedule UPDATE or pi_meeting_minutes).
   Create firstN.ok. On bothN require two such waiters before committing
   the lock transaction and creating bothN.ok.
3. Require a 200/409 pair, matching reads from both processes, then a
   successful retry of the losing edit using the freshly read revision.
   Check the invited account sees the same meeting without edit metadata.

The endpoints switch processes in round two. Lock ordering is observed,
not assumed. The final row must be revision 6 on 2026-10-14 at 12:15,
title Changed 2, location B2, minutes Notes 2, participant UUID(int=4)
and task UUID(int=5). Stop both servers and the temporary cluster.

### Manual routing across a graceful restart

Start with a fresh two-instance password-session fixture as above, without
the race controller. Run `meeting_recovery_probe.py` in the same isolated
network with the password on stdin and a new empty shared /gate directory.
Only the controller operates on the two disposable test processes.

1. Wait for /gate/stop. Verify the PID, executable and port of the temporary
   9313 process, send SIGTERM, await normal exit and confirm 9314 is still
   running. Create /gate/stop.ok. The probe requires connection refusal
   on 9313 before using the original writer session directly on 9314.
2. Wait for /gate/restart. Start a new 9313 process with the same database
   and signing secret. Verify the PID changed and create /gate/restart.ok
   when ready. The probe checks the moved meeting, rejects a stale revision
   and reapplies the notes after reading the latest revision.
3. Require exit zero and one database row at revision 4 on 2026-10-13,
   12:30, location B, notes Recovered, participant UUID(int=4) and issue
   UUID(int=5). Stop the temporary processes and cluster.

The test routes requests explicitly. It does not exercise automatic failover.
