# Synthetic archive metadata check

The optional calendar panel and its HTTP adapter are off by default.
No crawler, index writer, attachment download or archive filesystem lookup
is involved. The previous archive pages remain
unchanged. Run from the repository root with the dashboard Python environment:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=pi-platform/scripts:pi-platform/tests python3 -m unittest -v test_archive_preflight
```

Call archive_preflight.preflight only from an isolated fixture. Bind fetch to the
current user's authenticated, workspace-scoped GET client. Pass the expected
workspace and viewer separately. Supply the configured project and immutable
issue ID or a single session ID. Never infer scope from the snapshot, filenames,
titles or request parameters. Provide a trusted in-memory synthetic byte supplier
and independently pinned SHA-256. A digest checks integrity only. The synthetic
flag is not proof of provenance.

The UTF-8 JSON object contains exactly synthetic (true), scope, expected and
indexed. Task scope consists of workspace_id, project_id and issue_id. Private
chat scope consists of workspace_id, session_id and creator_id. Each inventory
is an array of objects with the identical scope, attachment_id and name. IDs
are canonical nonzero UUIDs. Only leaf names are accepted, with no hidden
names, controls, separators, colons, percent escapes or surrounding whitespace.
This conservative format rejects ambiguous inputs instead of classifying them
as missing. The fixture must describe one complete scope. Empty lists are
explicit; absent lists are invalid.

The result counts expected and indexed IDs, missing and unexpected IDs, and
different names for the same ID. It says nothing about original file presence
or integrity. Do not persist or cache the result. The ordinary issue/project
endpoints govern visibility. A legacy archived_at on an issue or an archived
project blocks the check. An archived workflow status alone is not an archived
issue. Private chat requires both creator identity and successful current access
to that exact non-channel session. No additional sharing rights are inferred.
The checks bracket the comparison and cannot establish continuous access
between requests or after return.

## Isolated workbench rehearsal

Enable PI_ARCHIVE_REVIEW=1 separately on Web and the dashboard only for
an isolated synthetic environment. The Web flag shows the panel. Disable the
dashboard flag to disable the endpoint. Neither requires PI_MEMBER_REVIEW.
Use the existing dashboard authentication check and PI_GRAPH_CHAT_WORKSPACE_ID
for the synthetic workspace. Set the Web DOCS_URL and REMOTE_API_URL to the
isolated dashboard and Go service. Keep the workspace socket connected.

The dashboard accepts one server-configured target of each kind. Use the
following dashboard environment variables with small invented fixtures only.

| Scope | Explicit bindings | Inline UTF-8 JSON | SHA-256 of exact JSON bytes |
| --- | --- | --- | --- |
| Task | PI_ARCHIVE_PROJECT_ID and PI_ARCHIVE_ISSUE_ID | PI_ARCHIVE_TASK_JSON | PI_ARCHIVE_TASK_SHA256 |
| My private chat | PI_ARCHIVE_CREATOR_ID and PI_ARCHIVE_SESSION_ID | PI_ARCHIVE_CHAT_JSON | PI_ARCHIVE_CHAT_SHA256 |

Supply lower-case hex digests from the trusted fixture preparation step.
Never supply a pathname, real metadata, credential, or attachment. No
fallback directory is used. See test_archive_review.settings for examples.

GET /docs/api/archive-review accepts exactly scope=task or scope=chat.
It uses the login cookie, X-Workspace-ID and X-Member-Viewer. Missing or
malformed fixture data cannot produce a successful comparison. Successful
responses contain only expected, indexed, missing, unexpected and
name_mismatch counts. The browser loads one selection on explicit request,
never persists results and clears them after one minute or earlier on
scope, login or relevant access events. Login invalidation uses focus and
a 500 ms poll while active, subject to browser scheduling. An event can
clear a result even when it concerns a different task.

Run the HTTP tests with the same Python paths as above using
`python3 -m unittest -v test_archive_review test_member_review`.
From packages/views run
`vitest run board/components/archive-review.test.tsx board/components/member-review.test.tsx board/components/workbench-page.test.tsx locales/parity.test.ts`.
