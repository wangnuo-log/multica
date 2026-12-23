# Reimbursement migration preflight

Acceptance for the first read-only unit

* Use the existing private project and native task properties as the only source.
  Do not open attachments, write tasks, create a ledger or read personal files.
* Only current workspace owners or admins who are also explicit members of
  the configured active private project may request an aggregate. Reject stale
  viewer IDs, mismatched scopes and machine credentials before reading rows.
* Follow the existing ledger key order. Match recognized invoice numbers first.
  For unnumbered documents use basename, invoice date and rounded total.
  For manual entries use project, content and rounded total. Compare against
  earlier serials and report possible repeats for human review. Do not merge.
* Return counts only. Reject malformed or mixed-scope results without exposing
  task details. Identical input must produce identical results without writes.
* Verify with synthetic records, including scope and membership changes.

GET /docs/api/finance/preflight is available only with the existing
PI_FINANCE_PRIMARY mode enabled. Use the current browser session and send
X-Workspace-ID and X-Finance-Viewer matching the signed-in account. The
response contains records, by_number, by_file and by_manual. The last three
values count later rows with a matching key, not distinct groups. A file key
does not prove identical file content. The endpoint neither downloads nor
hashes originals. An authorization failure returns 403, unavailable or
inconsistent upstream data returns 503. No additional configuration is required.

## Read-only workbench

Set PI_FINANCE_OVERVIEW=1 on an isolated web server to show the review
control on the calendar workbench. It defaults off. The existing dashboard
service must be in finance primary mode. The control does not fetch counts
until opened. It discards them on refresh, scope change, page exit, tab
hiding or after one minute. Access is checked on each request, including
after the scan. Role changes do not push updates to an already open panel.

GET /docs/api/finance/overview uses the same session and headers as preflight.
It returns those four counts plus a workflow object. Current task status keys
are resolved against the private project's workflow and status catalog.

| Workflow label | Count | Built-in fallback key |
| --- | --- | --- |
| 待开票 | pending | todo |
| 已开票 | issued | |
| 提交报销 | submitted | |
| 已报销 | reimbursed | done |
| 无法开票 | unavailable | cancelled |
| No match | unmapped | |

The two in-progress stages are distinct. Unknown keys do not inherit the
embedded ledger status. Missing or ambiguous stage definitions fail the
request. Each record contributes to one stage. Duplicate counts apply to
later records only and use the same priority as preflight. This view does
not expose task links, amounts, invoice numbers, filenames or raw statuses.
Synthetic text extraction checks field presence and arithmetic only. It
cannot establish authenticity or detect duplicate file contents.

The overview rechecks the workflow binding and the effective stage mapping
after reading tasks. A different binding or mapping returns 409, including
a mapping that became invalid during the scan. On initial read, an absent
binding, duplicate workflow step, unknown step reference or missing or
ambiguous required label returns 422. Unknown task statuses still contribute
to unmapped. The workbench hides previous results during refresh, displays a
configuration warning and does not automatically retry. A later manual refresh
recomputes all counts. The two reads detect drift but do not lock the workflow.
The earlier preflight endpoint retains its error and response contract.

## Separate opt-in manual registration

Enable PI_FINANCE_REGISTRATION=1 independently in Web and the dashboard
only in an isolated test environment with PI_FINANCE_PRIMARY=1. Use an
empty dedicated finance root, synthetic accounts and a private project
with finance properties (including the 其他 category) and workflow. The
existing read-only overview and old dashboard keep their contracts.

GET /docs/api/finance/manual checks the same private membership and
workspace role as preflight and returns project_id. Confirm with POST to
that endpoint using the same scope, X-Finance-Project from GET,
X-Requested-With pi-finance and the session CSRF token. Supply JSON strings
content, amount (positive, up to two decimals) and optional project.
The project string is a ledger label, never a routing override.

The shared ledger lock serializes registration on the same filesystem.
Compare project, masked description and amount before creating a pending
expense task, then check the saved task and permissions before showing
a serial. A duplicate reports the earlier serial without writing.
No spreadsheet projection, attachment access or automatic retry occurs.
An unconfirmed response may follow a committed write. Check existing
records before retrying. Separate lock directories do not coordinate.
