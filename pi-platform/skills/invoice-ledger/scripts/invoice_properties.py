"""Native Multica fields for reimbursement tasks."""

import datetime as dt
from uuid import uuid4


# Multica defines properties workspace-wide, while the values belong to
# individual issues and inherit their access rules.
FIELDS = {
    "发票号": ("text", "发票号码"),
    "开票日期": ("date", "开票日期"),
    "销售方": ("text", "销售方"),
    "金额": ("number", "票面金额"),
    "类目": ("select", "类目"),
    "提交批次": ("text", "提交批次"),
    "所属课题": ("text", "所属项目"),
    "报销申请人": ("text", "报销申请人"),
    "报销金额": ("number", "报销金额"),
    "不可报销金额": ("number", "不可报销金额"),
    "提交日期": ("date", "提交日期"),
    "到账日期": ("date", "到账日期"),
    "归档 PDF": ("url", "凭证文件"),
}
FILE_PROPERTY = "归档 PDF"


def read_definitions(fetch):
    return {item["name"]: item for item in fetch("/api/properties")["properties"]}


def provision(fetch, categories):
    definitions = read_definitions(fetch)
    for name, (kind, _) in FIELDS.items():
        if name in definitions and definitions[name]["type"] != kind:
            raise ValueError("任务属性「%s」应为 %s 类型" % (name, kind))
    for name, (kind, _) in FIELDS.items():
        existing = definitions.get(name)
        if kind == "select":
            options = list((existing or {}).get("config", {}).get("options") or [])
            names = {option["name"] for option in options}
            options.extend({"id": str(uuid4()), "name": category, "color": "#64748b"}
                           for category in categories if category not in names)
            config = {"options": options}
        else:
            config = None
        if not existing:
            payload = {"name": name, "type": kind, "description": "财务报销单据字段"}
            if config:
                payload["config"] = config
            fetch("/api/properties", "POST", payload)
        elif config and config != existing["config"]:
            fetch("/api/properties/" + existing["id"], "PATCH", {"config": config})
    return read_definitions(fetch)


class InvoiceProperties:
    def __init__(self, fetch):
        definitions = read_definitions(fetch)
        self.definitions = {}
        for name, (kind, _) in FIELDS.items():
            field = definitions.get(name)
            if not field or field["type"] != kind:
                raise ValueError("报销项目缺少 %s 类型的任务属性「%s」" % (kind, name))
            self.definitions[name] = field
        # The Go API omits options for an empty select.
        options = self.definitions["类目"]["config"].get("options", [])
        self.category_ids = {option["name"]: option["id"] for option in options}
        self.category_names = {option["id"]: option["name"] for option in options}

    def values(self, row, voucher_url):
        available = {}
        for name, (kind, column) in FIELDS.items():
            value = row.get(column)
            if name == FILE_PROPERTY:
                value = voucher_url if value else ""
            if value is None or value in ("", "未识别", "待确认"):
                continue
            if kind == "date":
                value = dt.date.fromisoformat(str(value)).isoformat()
            elif kind == "select":
                value = self.category_ids.get(value)
                if value is None:
                    raise ValueError("报销类目「%s」需要先加入 Multica 的类目选项" % row[column])
            available[self.definitions[name]["id"]] = value
        return available

    def overlay(self, row, values, native_fields):
        for name, (_, column) in FIELDS.items():
            # The original path lives in the managed archive reference. A
            # task URL property is a presentation link, not a file path.
            if name == FILE_PROPERTY:
                continue
            field = self.definitions[name]["id"]
            if field in values:
                value = values[field]
                row[column] = self.category_names.get(value, row[column]) if name == "类目" else value
            elif native_fields:
                row[column] = None
        return row

    def change(self, fetch, issue_id, current, desired, status=None):
        update = {"set": {key: value for key, value in desired.items() if current.get(key) != value},
                  "unset": [field["id"] for field in self.definitions.values()
                            if field["id"] in current and field["id"] not in desired]}
        if not (status or update["set"] or update["unset"]):
            return
        payload = {"issue_ids": [issue_id], "properties": update}
        if status:
            payload["updates"] = {"status": status, "suppress_run": True}
        result = fetch("/api/issues/batch-update", "POST", payload)
        if result["updated"] != 1:
            raise ValueError("报销任务属性写入失败，请重新读取后重试")
