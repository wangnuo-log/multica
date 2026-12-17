"""Read member recommendations or one member's training capability tags."""

import argparse
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


BASE_URL = "http://pi-invoice-dashboard:8000/docs/api/"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-id")
    query = parser.add_mutually_exclusive_group(required=True)
    query.add_argument("--tag", action="append")
    query.add_argument("--member", help="指定成员的工作区显示名或账号 UUID，仅成员培养助手可用")
    args = parser.parse_args()
    if args.member is not None and args.project_id:
        parser.error("--member 不接受 --project-id")
    token = os.environ.get("MULTICA_TOKEN", "")
    if not token.startswith("mat_"):
        print(json.dumps({"error": "请在当前 Multica 助手任务内查询。"}, ensure_ascii=False))
        return 1
    endpoint = "member-directory"
    params = [("tag", tag) for tag in (args.tag or [])]
    if args.member is not None:
        endpoint = "member-training/tags"
        params = [("member", args.member)]
    if args.project_id:
        params.append(("project_id", args.project_id))
    request = Request(BASE_URL + endpoint + "?" + urlencode(params), headers={"Authorization": "Bearer " + token})
    client = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with client.open(request, timeout=30) as response:
            result = json.load(response)
    except HTTPError as exc:
        try:
            message = json.load(exc).get("error")
        except (ValueError, AttributeError):
            message = None
        print(json.dumps({"error": message or "成员目录返回 HTTP %d" % exc.code}, ensure_ascii=False))
        return 1
    except (URLError, OSError, ValueError):
        print(json.dumps({"error": "暂无法读取成员目录。"}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
