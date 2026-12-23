"""Read and write reimbursement records in a private Multica project."""

import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID, uuid4
from zipfile import BadZipFile, ZipFile

from invoice_properties import FILE_PROPERTY, InvoiceProperties


PDF_ROUTE = "/docs/api/finance/vouchers/"
SYNC_EXCEL_NAME = "报销台账_同步.xlsx"
STATUS_CATEGORIES = {
    "待开票": "todo", "已开票": "in_progress", "提交报销": "in_progress",
    "已报销": "done", "无法开票": "cancelled",
}
NEXT_STATUS = {"待开票": ("已开票", "无法开票"), "已开票": ("提交报销",), "提交报销": ("已报销",)}
BUILTIN_STATUSES = {"todo": "待开票", "done": "已报销", "cancelled": "无法开票"}
RECORD = re.compile(r"(?m)^```pi-finance-v1\n([^\n]+)\n```$")
ARCHIVE_MONTH = re.compile(r"\d{4}\.(?:0[1-9]|1[0-2])|未识别日期")
SAFE_FILENAME = re.compile(r"[^\\/\x00-\x1f]+\.pdf", re.IGNORECASE)


class WorkflowMappingError(ValueError):
    """The private project has no unambiguous reimbursement mapping."""


class WorkflowChanged(ValueError):
    """The mapping changed while records were being read."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_json(base, headers):
    opener = build_opener(ProxyHandler({}), NoRedirect())

    def fetch(path, method="GET", payload=None):
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
        request = Request(base.rstrip("/") + path, data=data, method=method, headers={
            **headers, "Accept": "application/json", "Content-Type": "application/json",
        })
        try:
            with opener.open(request, timeout=20) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code == 401:
                raise PermissionError("登录已失效，请重新登录 Multica 后重试。") from exc
            if exc.code == 403:
                try:
                    detail = json.loads(exc.read(4096))
                except ValueError:
                    detail = {}
                if isinstance(detail, dict) and detail.get("error") == "CSRF validation failed":
                    raise PermissionError("登录会话校验失败，请刷新页面或重新登录后重试。") from exc
            if exc.code in (403, 404):
                raise PermissionError("当前账号无权访问报销项目或该单据") from exc
            if exc.code == 409:
                raise ValueError("报销任务已有更新，请重新读取后重试") from exc
            raise OSError("Multica 报销接口失败（HTTP %d）" % exc.code) from exc
        except URLError as exc:
            raise OSError("Multica 报销接口暂不可用") from exc
    return fetch


def from_environment():
    config_path = Path.home() / ".multica" / "config.json"
    config = json.loads(config_path.read_text()) if config_path.is_file() else {}
    env = os.environ
    token_file = env.get("PI_FINANCE_TOKEN_FILE")
    token = (Path(token_file).read_text().strip() if token_file
             else env.get("MULTICA_TOKEN") or config.get("token"))
    if not token:
        raise ValueError("请使用已获授权的 Multica 账号")
    workspace = env.get("PI_FINANCE_WORKSPACE_ID") or env.get("MULTICA_WORKSPACE_ID") or config.get("workspace_id")
    url = env.get("PI_FINANCE_API_URL") or env.get("MULTICA_SERVER_URL") or config.get("server_url")
    if not workspace or not url:
        raise ValueError("请配置报销工作区和 Multica API 地址")
    return FinanceTasks(
        workspace, env["PI_FINANCE_PROJECT_ID"], env.get("PI_FINANCE_ROOT", "/data/finance/报销"),
        env.get("PI_FINANCE_ORIGIN") or config.get("app_url") or url,
        http_json(url, {"Authorization": "Bearer " + token, "X-Workspace-ID": workspace}),
    )


def _display(value):
    return re.sub(r"([\\`*_{}\[\]()<>#~|])", r"\\\1", str(value or "—")).replace("\n", " ")


def _workbook_signature(source):
    try:
        with ZipFile(source) as workbook:
            # ZIP timestamps and workbook modification time may vary between
            # two exports of the same task data.
            return {entry.filename: (entry.CRC, entry.file_size) for entry in workbook.infolist()
                    if entry.filename != "docProps/core.xml"}
    except (FileNotFoundError, BadZipFile):
        return None


class FinanceTasks:
    def __init__(self, workspace_id, project_id, root, origin, fetch):
        self.workspace_id = str(UUID(workspace_id))
        self.project_id = str(UUID(project_id))
        self.root = Path(root).resolve()
        parsed = urlsplit(origin)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username
                or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("请配置 Multica 同源地址 PI_FINANCE_ORIGIN")
        self.origin = origin.rstrip("/")
        self.fetch = fetch
        self.viewer = None

    def identity(self):
        profile = self.fetch("/api/me")
        user = str(UUID(profile["id"]))
        for member in self.fetch("/api/workspaces/" + self.workspace_id + "/members"):
            if member.get("user_id") == user and member.get("workspace_id") == self.workspace_id:
                if member.get("role") in ("owner", "admin", "member"):
                    return user, member["role"], profile.get("name") or "本人"
        raise PermissionError("当前账号不属于报销工作区，请联系管理员。")

    def for_viewer(self, expected=None):
        self.viewer = self.identity()
        if expected is not None and expected != (self.viewer[0], self.project_id):
            raise PermissionError("登录账号或台账已切换，请刷新台账后重试。")
        self.project()
        return self

    def project(self):
        project = self.fetch("/api/projects/" + self.project_id)
        if (project.get("id") != self.project_id or project.get("workspace_id") != self.workspace_id
                or project.get("visibility") != "private" or project.get("archived_at")):
            raise PermissionError("报销单据仅可保存在已配置的私有项目")
        return project

    def can_edit_amount(self):
        self.project()
        return (self.viewer or self.identity())[1] in ("owner", "admin")

    def edit(self, issue_id, payload):
        from invoice_ledger import mask

        admin = self.can_edit_amount()
        changes = set(payload) - {"revision"}
        if not changes or changes - {"status", "content", "amount"} or ("amount" in changes and not admin):
            raise PermissionError("无权修改这些报销字段")
        with self._write_lock():
            properties = InvoiceProperties(self.fetch)
            records, statuses = self.records(properties)
            entry = next((item for item in records.values() if item[1]["id"] == issue_id), None)
            if not entry:
                raise PermissionError("当前账号无权访问该单据")
            row, issue = entry
            revision = payload.get("revision")
            if type(revision) is not int or revision != issue["revision"]:
                raise ValueError("单据已更新，请刷新后重试")
            if "amount" in changes:
                if changes != {"amount"}:
                    raise ValueError("请单独保存金额")
                raw = str(payload["amount"])
                if not re.fullmatch(r"[0-9]{1,8}(?:[.][0-9]{1,2})?", raw) or not 0 < float(raw) <= 99999999:
                    raise ValueError("票面金额须大于零且不超过 99999999，最多两位小数")
                amount = float(raw)
                original = json.loads(RECORD.search(issue["description"]).group(1))["row"]
                blocked = original["报销情况"] == "不可报销"
                amounts = {"金额": amount, "报销金额": 0 if blocked else amount,
                           "不可报销金额": amount if blocked else 0}
                fields = {properties.definitions[k]["id"]: v for k, v in amounts.items()}
                result = self.fetch("/api/issues/batch-update", "POST", {
                    "issue_ids": [issue_id], "properties": {"set": fields}})
                if result["updated"] != 1:
                    raise ValueError("金额未保存，请刷新后重试")
            else:
                update = {"expected_revision": revision, "suppress_run": True}
                if "status" in changes:
                    status = payload["status"]
                    if not isinstance(status, str) or status not in statuses:
                        raise ValueError("请选择有效的开票状态")
                    if not admin and status not in NEXT_STATUS.get(row["开票状态"], ()):
                        raise PermissionError("普通成员只能将发票推进到下一状态。")
                    update["status"] = statuses[status]
                if "content" in changes:
                    content = payload["content"]
                    if not isinstance(content, str) or not 0 < len(content.strip()) <= 200:
                        raise ValueError("报销内容必填且不超过 200 字")
                    content = mask(content.strip())
                    match = RECORD.search(issue["description"])
                    data = json.loads(match.group(1))
                    data["row"]["报销内容"] = content
                    update["description"] = (issue["description"][:match.start(1)] +
                                             json.dumps(data, ensure_ascii=False, allow_nan=False) +
                                             issue["description"][match.end(1):])
                    update["title"] = ("报销单 #%s ｜ %s" % (row["序号"], content))[:155]
                self.fetch("/api/issues/" + issue_id, "PUT", update)
        return {"ok": True}

    def statuses(self, project, strict=False):
        workflow_id = project.get("workflow_id")
        if not workflow_id:
            raise WorkflowMappingError("请先为报销项目绑定「财务报销」工作流")
        workflow = self.fetch("/api/issue-workflows/" + str(UUID(workflow_id)))
        catalog = self.fetch("/api/issue-statuses")
        if isinstance(catalog, dict):
            catalog = catalog["statuses"]
        entries = {item["key"]: item for item in catalog}
        steps = {step["status_key"] for step in workflow["steps"]}
        if strict:
            names = [entries[key]["name"] for key in steps if key in entries]
            if (len(entries) != len(catalog) or len(steps) != len(workflow["steps"])
                    or not steps.issubset(entries) or any(not isinstance(k, str) or not k.strip() for k in steps)
                    or any(names.count(label) != 1 for label in STATUS_CATEGORIES)
                    or any(key in steps and entries.get(key, {}).get("name") != label
                           for key, label in BUILTIN_STATUSES.items())):
                raise WorkflowMappingError("报销工作流状态映射不唯一")
        statuses = {entries[key]["name"]: key for key in steps if key in entries}
        if set(STATUS_CATEGORIES) - statuses.keys():
            raise WorkflowMappingError("报销项目缺少开票状态，请绑定「财务报销」工作流")
        return {name: statuses[name] for name in STATUS_CATEGORIES}

    def issues(self):
        offset = 0
        while True:
            query = urlencode({"project_id": self.project_id, "limit": 100, "offset": offset,
                               "sort": "created_at", "direction": "asc"})
            result = self.fetch("/api/issues?" + query)
            batch = result["issues"]
            for issue in batch:
                if issue.get("project_id") != self.project_id:
                    raise PermissionError("收到非报销项目的任务")
                yield issue
            offset += len(batch)
            if offset >= result["total"]:
                return
            if not batch:
                raise OSError("Multica 报销任务分页异常")

    def records(self, properties=None, strict=False):
        statuses = self.statuses(self.project(), strict=strict)
        return self._records_for_statuses(statuses, properties)

    def _records_for_statuses(self, statuses, properties=None):
        properties = properties or InvoiceProperties(self.fetch)
        reverse = {**BUILTIN_STATUSES, **{key: name for name, key in statuses.items()}}
        records, vouchers = {}, set()
        for issue in self.issues():
            matches = RECORD.findall(issue.get("description") or "")
            if not matches:
                if str(issue.get("title", "")).startswith("报销单 #") or "pi-finance-v1" in str(issue.get("description")):
                    raise ValueError("报销任务 %s 的记录字段缺失" % issue["identifier"])
                continue
            data = json.loads(matches[0])
            row = data["row"]
            serial = row["序号"]
            voucher_id = str(UUID(data["voucher_id"]))
            if len(matches) != 1 or type(serial) is not int or serial < 1 or serial in records or voucher_id in vouchers:
                raise ValueError("报销任务序号不唯一或格式无效")
            vouchers.add(voucher_id)
            values = issue.get("properties") or {}
            native_fields = data.get("native_fields", False)
            properties.overlay(row, values, native_fields)
            if native_fields and properties.definitions[FILE_PROPERTY]["id"] not in values:
                row["凭证文件"] = None
            row["所属项目"] = row["所属项目"] or "公共"
            row["报销申请人"] = row["报销申请人"] or "待确认"
            old_status = row["开票状态"]
            row["开票状态"] = reverse.get(issue["status"], old_status)
            if row["开票状态"] == "无法开票":
                row["报销情况"] = "不可报销"
                row["报销金额"] = 0.0 if row["票面金额"] is not None else None
                row["不可报销金额"] = row["票面金额"]
                row["不可报销原因"] = row.get("不可报销原因") or "商家/平台无法开票（待补充）"
            elif row["票面金额"] is not None and row["报销金额"] is None and row["不可报销金额"] is None:
                blocked = row["报销情况"] == "不可报销"
                row["报销金额"] = 0.0 if blocked else row["票面金额"]
                row["不可报销金额"] = row["票面金额"] if blocked else 0.0
            records[serial] = (row, {**issue, "voucher_id": voucher_id})
        return records, statuses

    def _require_preflight(self, workspace, viewer):
        if not viewer or workspace != self.workspace_id:
            raise PermissionError
        self.for_viewer((viewer, self.project_id))
        if self.viewer[1] not in ("owner", "admin"):
            raise PermissionError
        members = self.fetch("/api/projects/" + self.project_id + "/members")["members"]
        if not any(m.get("user_id") == viewer and m.get("project_id") == self.project_id
                   for m in members):
            raise PermissionError

    def preflight(self, workspace, viewer, *, overview=False):
        """Read only. Report possible repeats, never identifiers or ledger values."""
        self._require_preflight(workspace, viewer)
        initial = self.project()
        statuses = self.statuses(initial, strict=overview)
        records, _ = self._records_for_statuses(statuses)
        stages = {"待开票": "pending", "已开票": "issued", "提交报销": "submitted",
                  "已报销": "reimbursed", "无法开票": "unavailable"}
        mapping = {**BUILTIN_STATUSES, **{key: name for name, key in statuses.items()}}
        workflow = dict.fromkeys((*stages.values(), "unmapped"), 0)
        from invoice_ledger import _alt_key, _manual_key
        seen_numbers, seen_files, seen_manual = set(), set(), set()
        counts = {"records": len(records), "by_number": 0, "by_file": 0, "by_manual": 0}
        for serial in sorted(records):
            row, issue = records[serial]
            if issue.get("workspace_id") != workspace:
                raise PermissionError
            if overview:
                # Never silently inherit a stale status from the embedded legacy row.
                workflow[stages.get(mapping.get(issue["status"]), "unmapped")] += 1
            number = str(row.get("发票号码") or "")
            if number == "未识别":
                number = ""
            filename = Path(row.get("凭证文件") or "").name
            total = row.get("票面金额")
            file_key = _alt_key(filename, row.get("开票日期"), total)
            manual_key = _manual_key(row.get("所属项目"), row.get("报销内容"), total)
            if number:
                counts["by_number"] += int(number in seen_numbers)
                seen_numbers.add(number)
            elif filename:
                counts["by_file"] += int(file_key in seen_files)
            else:
                counts["by_manual"] += int(manual_key in seen_manual)
            seen_files.add(file_key)
            seen_manual.add(manual_key)
        if overview:
            self._require_preflight(workspace, viewer)
            current = self.project()
            if initial["workflow_id"] != current.get("workflow_id"):
                raise WorkflowChanged
            try:
                latest = self.statuses(current, strict=True)
            except WorkflowMappingError as exc:
                # The initial mapping was valid. Diagnose the new configuration
                # only on a fresh scan, never against the previous task set.
                raise WorkflowChanged from exc
            if statuses != latest:
                raise WorkflowChanged
            counts["workflow"] = workflow
        return counts

    def voucher(self, value):
        relative = Path(value)
        if (relative.is_absolute() or len(relative.parts) != 3 or ".." in relative.parts
                or not ARCHIVE_MONTH.fullmatch(relative.parts[1])
                or not SAFE_FILENAME.fullmatch(relative.name)):
            raise FileNotFoundError("该单据的归档 PDF 不可用")
        path = self.root / relative
        if path.resolve() != path or not path.is_file():
            raise FileNotFoundError("该单据的归档 PDF 不可用")
        with path.open("rb") as fh:
            if fh.read(5) != b"%PDF-":
                raise FileNotFoundError("该单据的归档 PDF 不可用")
        return path

    def voucher_url(self, issue):
        return self.origin + PDF_ROUTE + issue["voucher_id"]

    def workbook_rows(self, records):
        workspace = self.fetch("/api/workspaces/" + self.workspace_id)
        slug = quote(workspace["slug"], safe="")
        return [
            {**row, "任务链接": "/%s/issues/%s" % (slug, issue["id"]),
             "任务编号": issue["identifier"],
             "原件链接": self.voucher_url(issue) if row["凭证文件"] else ""}
            for _, (row, issue) in sorted(records.items())
        ]

    def description(self, row, voucher_id):
        fields = ("报销申请人", "所属项目", "类目", "开票日期", "发票号码", "销售方",
                  "票面金额", "报销金额", "不可报销金额", "提交批次", "记录时间", "备注")
        text = "\n".join("- **%s**　%s" % (name, _display(row.get(name))) for name in fields)
        link = ("[打开归档 PDF](%s)" % self.voucher_url({"voucher_id": voucher_id})
                if row["凭证文件"] else "待补发票原件")
        return "%s\n\n%s\n\n```pi-finance-v1\n%s\n```" % (
            text, link, json.dumps({"voucher_id": voucher_id, "native_fields": True, "row": row},
                                   ensure_ascii=False, allow_nan=False),
        )

    def save_row(self, row, previous, statuses, ledger, properties):
        row = dict(row)
        value = row["凭证文件"]
        if value:
            try:
                value = Path(value).relative_to(self.root).as_posix()
            except ValueError:
                raise ValueError("凭证不在报销归档目录") from None
            self.voucher(value)
        row["凭证文件"] = value or ""
        for key in ledger.COLUMNS:
            if key not in ("发票号码", "凭证文件"):
                row[key] = ledger.mask(row[key])
        voucher_id = previous["voucher_id"] if previous else str(uuid4())
        url = self.voucher_url({"voucher_id": voucher_id})
        fields = properties.values(row, url)
        status = statuses[row["开票状态"]]
        payload = {"description": self.description(row, voucher_id)}
        if previous:
            payload.update(expected_revision=previous["revision"], suppress_run=True)
            issue_path = "/api/issues/" + previous["id"]
            self.fetch(issue_path, "PUT", payload)
            properties.change(self.fetch, previous["id"], previous.get("properties") or {}, fields,
                              status if status != previous["status"] else None)
            issue = self.fetch(issue_path)
        else:
            title = ("报销单 #%s ｜ %s" % (row["序号"], row["报销内容"]))[:155]
            payload.update(title=title, project_id=self.project_id, status=status, properties=fields,
                           pr_auto_complete_disabled=True)
            issue = self.fetch("/api/issues", "POST", payload)
        return {**issue, "voucher_id": voucher_id}

    def run(self, args, ledger):
        writes = args.cmd in ("add", "update", "verify", "recategorize") and not getattr(args, "dry_run", False)
        root = getattr(args, "root", None)
        if root and Path(root).resolve() != self.root:
            raise ValueError("归档目录与已配置的报销目录不一致")
        if args.cmd in ("add", "verify"):
            args.root = str(self.root)
        if not writes:
            return self._run_locked(args, ledger, writes)
        with self._write_lock():
            return self._run_locked(args, ledger, writes)

    @contextlib.contextmanager
    def _write_lock(self):
        self.project()
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / ".multica-finance.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _run_locked(self, args, ledger, writes):
        properties = InvoiceProperties(self.fetch)
        records, statuses = self.records(properties)
        old_rows = {}
        with tempfile.TemporaryDirectory(prefix="pi-finance-") as temp:
            temporary = str(Path(temp) / "projection.xlsx")
            workbook = ledger.open_ledger(temporary)
            sheet = workbook[ledger.DETAIL]
            for serial, (row, _) in sorted(records.items()):
                row = dict(row)
                if row["凭证文件"]:
                    row["凭证文件"] = str(self.root / row["凭证文件"])
                old_rows[serial] = {key: None if value == "" else value for key, value in row.items()}
                sheet.append([row.get(name) for name in ledger.COLUMNS])
                for cell in sheet[sheet.max_row]:
                    if isinstance(cell.value, str):
                        cell.data_type = "s"
            workbook.save(temporary)
            args.ledger = temporary
            if args.cmd == "export" and not args.out:
                suffix = "_".join(part for part in (ledger.safe_dirname(args.project) if args.project else "",
                                                     args.month or "") if part)
                args.out = str(self.root / "导出" / ("报销明细_%s.xlsx" % suffix))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                args.func(args)
            report = json.loads(output.getvalue())
            if args.cmd == "export":
                self._link_export(args.out, records, ledger)
            if "台账" in report:
                report["台账"] = "Multica 报销任务"
            if writes:
                workbook = ledger.open_ledger(temporary)
                updated = []
                for _, row in ledger.data_rows(workbook[ledger.DETAIL]):
                    serial = row["序号"]
                    if row == old_rows.get(serial):
                        continue
                    previous = records.get(serial, (None, None))[1]
                    issue = self.save_row(row, previous, statuses, ledger, properties)
                    updated.append({"序号": serial, "任务": issue["identifier"], "任务ID": issue["id"],
                                    "原件链接": self.voucher_url(issue) if row["凭证文件"] else ""})
                report["报销任务"] = updated
                try:
                    report["Excel同步"] = self._sync_excel_locked(ledger)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    report["Excel同步"] = {"状态": "待重试", "原因": str(exc)}
            for duplicate in report.get("已存在跳过", []):
                serial = duplicate["已登记于"]["序号"]
                known = records.get(serial)
                if known:
                    row, issue = known
                    duplicate["已登记于"]["任务"] = issue["identifier"]
                    if row["凭证文件"]:
                        duplicate["已登记于"]["原件链接"] = self.voucher_url(issue)
            return report

    def sync_excel(self, ledger):
        with self._write_lock():
            return self._sync_excel_locked(ledger)

    def _sync_excel_locked(self, ledger):
        records, _ = self.records()
        rows = self.workbook_rows(records)
        workbook = ledger.export_task_workbook(rows, self.origin)
        directory = self.root / "导出"
        target = directory / SYNC_EXCEL_NAME
        if directory.resolve() != directory or target.is_symlink():
            raise ValueError("Excel 同步目录不可使用符号链接")
        if not directory.exists():
            directory.mkdir(mode=0o700)
            if os.geteuid() == 0:
                owner = self.root.stat()
                os.chown(directory, owner.st_uid, owner.st_gid)

        stream = io.BytesIO()
        workbook.save(stream)
        same = _workbook_signature(stream) == _workbook_signature(target)
        if not same:
            fd, temporary = tempfile.mkstemp(dir=directory, suffix=".xlsx")
            try:
                with os.fdopen(fd, "wb") as file:
                    if os.geteuid() == 0:
                        owner = directory.stat()
                        os.fchown(file.fileno(), owner.st_uid, owner.st_gid)
                    file.write(stream.getvalue())
                    file.flush()
                    os.fsync(file.fileno())
                os.replace(temporary, target)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        return {"状态": "已一致" if same else "已更新", "文件": str(target), "单据数": len(rows),
                "票面合计": round(sum(row["票面金额"] or 0 for row in rows), 2)}

    def backfill_fields(self):
        properties = InvoiceProperties(self.fetch)
        records, _ = self.records(properties)
        for row, issue in records.values():
            if row["凭证文件"]:
                self.voucher(row["凭证文件"])
            current = issue.get("properties") or {}
            desired = properties.values(row, self.voucher_url(issue))
            properties.change(self.fetch, issue["id"], current, {**desired, **current})
        return {"报销单据": len(records)}

    def _link_export(self, path, records, ledger):
        workbook = ledger.open_ledger(path)
        sheet = workbook[ledger.DETAIL]
        for index, row in ledger.data_rows(sheet):
            if row["凭证文件"]:
                cell = sheet.cell(index, ledger.COL["凭证文件"])
                cell.value = "打开归档 PDF"
                cell.hyperlink = self.voucher_url(records[row["序号"]][1])
                cell.style = "Hyperlink"
        workbook.save(path)
