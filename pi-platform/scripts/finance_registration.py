"""Manual expense entry in the configured native private project only."""

import json
import os
import re
from types import SimpleNamespace


def _input(data):
    if (not isinstance(data, dict) or set(data) - {"content", "project", "amount"}
            or not all(isinstance(v, str) for v in data.values())):
        raise ValueError
    amount = data.get("amount", "")
    if not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", amount) or not 0 < float(amount) <= 99999999:
        raise ValueError
    content, project = data.get("content", "").strip(), data.get("project", "").strip()
    if not 0 < len(content) <= 200 or len(project) > 60:
        raise ValueError
    for text in (project, content):
        if not text.isprintable() or text.startswith(("=", "+", "-", "@")) or "```" in text:
            raise ValueError
    return project, content, float(amount)


def register(service, workspace, viewer, values):
    import invoice_ledger as ledger
    from invoice_properties import InvoiceProperties

    project, content, total = values
    project = ledger.mask(project or ledger.DEFAULT_PROJECT)
    content = ledger.mask(content)
    key = ledger._manual_key(project, content, total)

    def matches(row):
        return ledger._manual_key(row["所属项目"], row["报销内容"], row["票面金额"]) == key

    def check():
        service._require_preflight(workspace, viewer)
        target = service.project()
        return target["workflow_id"], service.statuses(target, strict=True)

    def scan(statuses, properties):
        rows, _ = service._records_for_statuses(statuses, properties)
        if any(issue.get("workspace_id") != workspace for _, issue in rows.values()):
            raise PermissionError
        return rows

    service._require_preflight(workspace, viewer)
    with service._write_lock():
        binding, statuses = check()
        properties = InvoiceProperties(service.fetch)
        rows = scan(statuses, properties)
        found = next((i for i in sorted(rows) if matches(rows[i][0])), None)
        if check() != (binding, statuses):
            raise ValueError
        if found is not None:
            return {"duplicate": True, "serial": found}

        serial = max(rows, default=0) + 1
        options = SimpleNamespace(applicant=service.viewer[2][:40], category="", batch="", not_reimbursable="")
        invoice = {"价税合计": total, "缺失字段": ["发票号码", "开票日期", "销售方"]}
        row = ledger.expense_row(options, invoice, serial, project, content, "")
        created = service.save_row(row, None, statuses, ledger, properties)
        saved, issue = scan(statuses, properties)[serial]
        if (check() != (binding, statuses) or not matches(saved) or issue["id"] != created["id"]
                or issue["status"] != statuses["待开票"]):
            raise ValueError
        return {"duplicate": False, "serial": serial}


def handle(handler, method):
    respond, headers = handler._json, handler.headers
    if os.environ.get("PI_FINANCE_REGISTRATION") != "1" or not handler.finance_primary:
        return respond(404, {"error": "disabled"})
    if method not in ("GET", "POST"):
        return respond(405, {"error": "method"})
    if not headers.get("Cookie") or headers.get("Authorization"):
        return respond(403, {"error": "denied"})
    workspace, viewer = headers.get("X-Workspace-ID"), headers.get("X-Finance-Viewer")
    if method == "POST":
        if (headers.get("X-Requested-With") != "pi-finance" or not headers.get("X-CSRF-Token")
                or headers.get("X-Finance-Project") != handler.finance_project_id):
            return respond(403, {"error": "denied"})
        try:
            length = int(headers.get("Content-Length", "0"))
            if not 0 < length <= 4096 or headers.get("Content-Type") != "application/json":
                raise ValueError
            values = _input(json.loads(handler.rfile.read(length).decode()))
        except ValueError:
            return respond(400, {"error": "invalid"})
    try:
        service = handler._finance_client()
        if method == "GET":
            service._require_preflight(workspace, viewer)
            result = {"project_id": service.project_id}
        else:
            result = register(service, workspace, viewer, values)
    except PermissionError:
        return respond(403, {"error": "denied"})
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError):
        return respond(503, {"error": "unconfirmed"})
    return respond(200, result)
