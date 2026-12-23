# Project-scoped knowledge preflight

This unit is a read-only rehearsal for a single project. It takes an isolated
copy of the existing knowledge store and explicit record ID bindings supplied
by the trusted migration operator. A legacy project name, title, or DOI alone
never establishes access. There is no client-controlled binding endpoint.

Acceptance

* Verify current human workspace membership, the exact active project in that
  workspace and, for private projects, explicit project membership even for
  owners and admins. Check again before returning counts.
* Count only explicitly bound achievements, papers and entries. A citation
  needs two visible papers. A wiki link needs two visible nodes. Deduplicate
  directed edges and omit self-links, dangling and out-of-scope edges.
* Check registered achievement attachments by metadata only. Distinguish
  regular files with matching size from missing, changed or unsafe entries.
  Do not follow symlinks or expose paths, filenames, titles or other projects.
* Test with synthetic snapshots, including stale permissions, duplicate
  titles, foreign bindings and missing files. No writes, downloads, imports,
  backfills or user-facing route changes.

Run from the repository root with synthetic data only

    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=pi-platform/scripts:pi-platform/tests python3 -m unittest -v test_knowledge_preflight

The offline caller of `knowledge_preflight.review_snapshot` supplies a frozen
directory under a trusted parent, canonical workspace, project and user UUID
strings, a dictionary of legacy IDs to (workspace UUID, project UUID) tuples,
and a viewer-authenticated, same-origin GET function. Never take this mapping,
directory or GET function from a browser. A membership change or a duplicate
bound record ID aborts the review. Absent bindings are excluded. Title links
resolve only within the scoped set and ambiguous matches are skipped.
Attachment counts are per registered file record. A matching length does not
establish integrity or validate contents. This does not grant access to files.

## Synthetic workbench rehearsal

Acceptance before implementation

* Keep both sides off by default. Leave legacy graph and achievement routes
  unchanged. Only allow an explicit GET on demand with a session cookie,
  workspace and viewer. Revalidate identity, membership and project before
  and after the read. Clear the panel on refresh, failure, close, timeout,
  page hide or account/workspace change.
* The operator supplies a separate read-only synthetic snapshot. Pin the
  SHA-256 of its manifest outside the directory. Reject changed indexes,
  wrong scope, ambiguous IDs or malformed evidence. Never accept paths,
  bindings or credentials from query parameters or use a service token.
* Bind one workspace/project per manifest. Show its opaque synthetic source
  reference, project ID, authorized counts, missing bound record count and
  attachment metadata discrepancies. Only count explicitly listed directed
  edges corroborated in the indexes with both endpoints in scope. Never
  expose hidden endpoint counts or names. No attachment content reads.
* Test on isolated synthetic services, including denied access, revocation,
  mismatched workspace, tampering and incomplete evidence. Verify opt-in,
  refresh and clearing in a browser with no business writes.

### Service contract

For an isolated rehearsal only, set `PI_KNOWLEDGE_REVIEW=1` independently
on Web and the dashboard service. The latter also requires its existing
trusted auth check URL, `PI_KNOWLEDGE_SNAPSHOT` (an absolute, immutable
synthetic directory separate from the live store), and
`PI_KNOWLEDGE_SHA256` (lowercase hex digest of manifest.json provided by the
operator via trusted configuration, never calculated from a request).
Turning the switches off disables access without any migration.

The operator assigns a unique source reference to each frozen export and
keeps the manifest and digest together in the private rehearsal record.
The fixture builder in tests/test_knowledge_review.py shows the exact format.
Each manifest has synthetic=true, source (SYN- plus 12 lowercase hex digits),
workspace and project UUIDs, unique records, directed citations and wiki_links
as arrays of ID pairs, and indexes with SHA-256 digests for achievements,
papers and entries JSON files. Keep the source directory and all parents
under trusted control. A digest checks consistency with a trusted export,
it cannot establish that the original binding decision was correct.

GET /docs/api/knowledge/review uses the viewer's cookie, X-Workspace-ID
and X-Knowledge-Viewer. No service credentials or search parameters.
Only the per-project source reference, project ID and counts are returned.
To investigate missing_records, compare the source manifest's records with
the union of its three indexes by ID. For missing files compare registered
file metadata under each bound achievement with the frozen file listing.
No hidden endpoint totals are reported. A missing or changed index invalidates
the whole review. Membership is checked on each request, with no live updates.

Run in an isolated environment with the dashboard dependencies installed

    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=pi-platform/scripts:pi-platform/tests python3 -m unittest -v test_knowledge_preflight test_knowledge_review

### Project-scoped duplicate review

Acceptance: only the already authorized synthetic paper subset participates.
Report unordered candidate pair counts by evidence, never paper identifiers,
titles, DOI strings or filenames. Three matching papers give three pairs.
An exact normalized DOI wins even when titles or years differ. Otherwise
require a nonempty normalized title, an equal four-digit publication year
and at least one absent DOI. Exclude conflicting or malformed DOI values
from title fallback. Missing years are not wildcards. Keep import behavior
unchanged. Do not open originals, look up metadata, merge or write records.
Recheck membership after counting. A missing duplicate summary from an older
service must not be interpreted as zero. Use the existing opt-in review only.

### Synthetic paper search

The existing opt-in knowledge review switch gates both the Web form and
GET /docs/api/knowledge/search. Keep both disabled outside isolated tests.
Use the same session, workspace, viewer and pinned synthetic manifest as the
review. Send one X-Paper-Query header containing percent-encoded UTF-8 JSON
with string fields title, doi and year. Query parameters are refused. This
keeps terms out of URLs. Never log session cookies or the query header.

At least one nonblank field is required. Title and DOI are limited to 160
characters each, year to four digits, encoded header to 4096 bytes. All
provided fields must match. Title is a case-folded substring ignoring
whitespace, DOI is exact after prefix removal and case folding, year is
exact. A missing value cannot satisfy a supplied criterion. Search reads
only the pinned papers index and only explicitly bound IDs. It never
contacts DOI services or reads files linked from records. Membership is
verified before and after scanning. The no-store response gives source,
matched field names, total, and at most 50 title/DOI/year triples in
stable record ID order. IDs, text notes and file paths are excluded.

From the repository root in an isolated environment with dashboard dependencies

    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=pi-platform/scripts:pi-platform/tests python3 -m unittest -v test_knowledge_search

Run board/components/paper-search.test.tsx with Vitest from packages/views.
For browser review, use the synthetic fixture in tests/test_knowledge_review.py
with duplicates=True. In the workspace calendar open the research graph
review, search for Alpha, DOI 10.1234/synthetic and 2020. Expect one match,
two after clearing DOI and no visible results after a denied refresh.
