# Isolated achievement registration

This rehearsal adds one project-bound write and readback. It does not modify
the immutable knowledge review snapshot, the legacy route or its store.
Use invented users and titles only. The dashboard and platform API must run in
an isolated environment with normal session authentication. Do not mount
existing knowledge data. Both the native UI and the registration API default off.

Set these environment variables inside the disposable dashboard environment
with W and P set to the canonical synthetic workspace and project UUIDs.

    export PI_KNOWLEDGE_REGISTER_ROOT=$(mktemp -d /tmp/t22-knowledge-XXXXXXXX)
    export PI_KNOWLEDGE_REGISTER_WORKSPACE_ID=$W PI_KNOWLEDGE_REGISTER_PROJECT_ID=$P
    printf '{"synthetic":true,"workspace":"%s","project":"%s"}\n' "$W" "$P" > "$PI_KNOWLEDGE_REGISTER_ROOT/binding.json"
    export PI_KNOWLEDGE_REGISTER=1

Use the same service UID for setup and runtime and a private temporary
filesystem. GET /docs/api/knowledge/register returns the bound project UUID,
the registration capability and only the four output fields. Both methods
use the normal session cookie, X-Workspace-ID and X-Knowledge-Viewer.
POST also requires X-Requested-With set to pi-knowledge and application/json
with title, kind and full ISO date. The temporary policy allows only workspace
admins and owners with project access to register. Private projects always
require explicit membership. A same-kind, normalized-title collision returns
409. Authorization is rechecked before atomic publication. This cannot
guarantee a distributed transaction with the upstream membership service.

After integration with the shared route and translations, run

    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=pi-platform/scripts:pi-platform/tests python3 -m unittest -v test_knowledge_registration
    cd packages/views && node_modules/.bin/vitest run board/components/knowledge-registration.test.tsx

The HTTP test uses a local synthetic authorization server. The component tests
use mocked HTTP. Neither verifies a live Go session or production data.
