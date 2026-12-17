#!/usr/bin/env python3
"""Send a preview or confirmation to the Docker knowledge graph service."""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit


URL = "http://pi-invoice-dashboard:8000/docs/api/graph-chat"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def submit(payload, token):
    request = urllib.request.Request(URL, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                     method="POST", headers={
                                         "Authorization": "Bearer " + token,
                                         "Content-Type": "application/json",
                                         "X-Requested-With": "pi-knowledge",
                                     })
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with client.open(request, timeout=150) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            error = json.load(exc).get("error")
        except (ValueError, AttributeError):
            error = None
        raise ValueError(error or "图谱服务拒绝请求（HTTP %d）" % exc.code) from None


def with_browser_url(report, app_url):
    path = report.get("knowledge_url", "")
    if not app_url or not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
        return report
    try:
        origin = urlsplit(app_url)
        if (origin.scheme in ("https", "http") and origin.hostname
                and origin.username is None and origin.password is None
                and origin.path in ("", "/") and not (origin.query or origin.fragment)
                and not any(ch.isspace() for ch in app_url)):
            return dict(report, knowledge_url=origin._replace(path=path).geturl())
    except ValueError:
        pass
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_subparsers(dest="mode", required=True)
    command.add_parser("preview").add_argument("file", type=Path)
    command.add_parser("apply").add_argument("code")
    command.add_parser("wechat").add_argument("url", nargs="?")
    args = parser.parse_args()
    try:
        token = os.environ.get("MULTICA_TOKEN", "")
        if not token.startswith("mat_"):
            raise ValueError("请从 Multica 网页上的知识图谱助手对话调用")
        if args.mode == "preview":
            if args.file.stat().st_size > 240 * 1024:
                raise ValueError("草稿过大，请分批导入")
            plan = json.loads(args.file.read_text(encoding="utf-8-sig"))
            payload = {"mode": "preview", "plan": plan}
        elif args.mode == "apply":
            payload = {"mode": "apply", "code": args.code}
        else:
            payload = {"mode": "wechat"}
            if args.url:
                payload["url"] = args.url
        report = with_browser_url(submit(payload, token), os.environ.get("MULTICA_APP_URL", ""))
        print(json.dumps(report, ensure_ascii=False))
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
