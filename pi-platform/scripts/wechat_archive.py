"""Capture a public WeChat article and render its offline HTML to PDF."""

import base64
import datetime as dt
import html
from html.parser import HTMLParser
import re
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
import uuid

from knowledge_store import MAX_FILE_SIZE, TZ, StoreError, WECHAT_LINK

ARTICLE_LIMIT = 8 * 1024 * 1024
IMAGE_LIMIT = 8 * 1024 * 1024
IMAGE_TOTAL_LIMIT = 16 * 1024 * 1024
IMAGE_HOSTS = {"mmbiz.qpic.cn", "mmbiz.qlogo.cn", "res.wx.qq.com"}
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15")
BLOCKED = {"script", "style", "template", "iframe", "object", "noscript", "svg"}
BLOCKS = set("p h1 h2 h3 h4 h5 h6 div section blockquote pre ul ol li table tr figure figcaption".split())
ALLOWED = BLOCKS | set("span strong b em i u s sup sub code thead tbody th td br hr".split())
VOID = {"br", "hr"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Article(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.root = ""
        self.depth = 0
        self.blocked = 0
        self.markup = []
        self.text = []
        self.images = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if not self.depth:
            if tag == "meta" and attrs.get("property") == "og:title":
                self.title = (attrs.get("content") or "").strip()
            if not self.root and attrs.get("id") == "js_content":
                self.root, self.depth = tag, 1
            return
        if tag == self.root:
            self.depth += 1
        if tag in BLOCKED:
            self.blocked += 1
        if self.blocked:
            return
        if tag == "img":
            src = attrs.get("data-src") or attrs.get("src") or ""
            if src.startswith("//"):
                src = "https:" + src
            index = self.images.setdefault(src, len(self.images))
            alt = html.escape(attrs.get("alt") or "", quote=True)
            self.markup.append('<img src="asset:%d" alt="%s">' % (index, alt))
        elif tag in ALLOWED:
            self.markup.append("<%s>" % tag)
            if tag in BLOCKS or tag in VOID:
                self.text.append("\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag != "img" and tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag in BLOCKED:
            self.blocked = max(0, self.blocked - 1)
            return
        if tag == self.root:
            self.depth -= 1
            if not self.depth:
                return
        if not self.blocked and tag in ALLOWED - VOID:
            self.markup.append("</%s>" % tag)
            if tag in BLOCKS:
                self.text.append("\n")

    def handle_data(self, data):
        if self.depth and not self.blocked:
            self.markup.append(html.escape(data))
            self.text.append(data)


def _fetch(client, url, referer, limit, deadline):
    timeout = min(10, deadline - time.monotonic())
    if timeout <= 0:
        raise TimeoutError
    headers = {"User-Agent": USER_AGENT}
    if referer:
        headers["Referer"] = referer
    with client.open(Request(url, headers=headers), timeout=timeout) as response:
        chunks, size = [], 0
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError
            chunk = response.read1(65536)
            if not chunk:
                return b"".join(chunks)
            size += len(chunk)
            if size > limit:
                raise ValueError("source too large")
            chunks.append(chunk)


def _image_data(client, src, limit, deadline):
    url = urlsplit(src)
    if not (url.scheme == "https" and url.netloc in IMAGE_HOSTS and url.path
            and not re.search(r"[\s\\]", src)):
        raise ValueError("unsupported image address")
    raw = _fetch(client, src, "https://mp.weixin.qq.com/", limit, deadline)
    if raw.startswith(b"\xff\xd8\xff"):
        mime = "jpeg"
    elif raw.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "png"
    elif raw[:6] in (b"GIF87a", b"GIF89a"):
        mime = "gif"
    elif raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        mime = "webp"
    else:
        raise ValueError("unsupported image format")
    return "data:image/%s;base64,%s" % (mime, base64.b64encode(raw).decode("ascii")), len(raw)


def _article_html(title, url, body):
    safe_url = html.escape(url, quote=True)
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>{html.escape(title)}</title><style>
@page {{ size: A4; margin: 17mm; }}
body {{ font: 11.5pt/1.65 "Noto Sans CJK SC", sans-serif; color: #182623; overflow-wrap: anywhere; }}
h1 {{ font-size: 23pt; line-height: 1.3; }}
header {{ border-bottom: 1px solid #adbcb5; margin-bottom: 12pt; }}
header p {{ font-size: 10pt; margin: .35em 0; }}
img {{ display: block; margin: 8pt auto; max-width: 100%; max-height: 180mm;
       object-fit: contain; break-inside: avoid; }}
pre {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
table {{ border-collapse: collapse; max-width: 100%; }}
td, th {{ border: 1px solid #abbab5; padding: 3pt 5pt; }}
a {{ color: #115b53; }}
</style><header><h1>{html.escape(title)}</h1>
<p>原始网址 <a href="{safe_url}">{safe_url}</a></p>
<p>归档日期 {dt.datetime.now(TZ).date().isoformat()}</p></header>
<main>{body}</main></html>""".encode("utf-8")


def _render(client, endpoint, html_document):
    boundary = uuid.uuid4().hex
    data = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"preferCssPageSize\"\r\n\r\ntrue\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"index.html\"\r\n"
        "Content-Type: text/html; charset=UTF-8\r\n\r\n"
    ).encode("ascii") + html_document + f"\r\n--{boundary}--\r\n".encode("ascii")
    request = Request(endpoint.rstrip("/") + "/forms/chromium/convert/html", data=data, headers={
        "Content-Type": "multipart/form-data; boundary=" + boundary,
    })
    try:
        with client.open(request, timeout=55) as response:
            pdf = response.read(MAX_FILE_SIZE + 1)
    except (URLError, OSError) as exc:
        raise StoreError("公众号 PDF 渲染暂不可用，请稍后重试") from exc
    if len(pdf) > MAX_FILE_SIZE or not pdf.startswith(b"%PDF-") or b"%%EOF" not in pdf[-1024:]:
        raise StoreError("公众号 PDF 不完整或超过 30 MiB，请上传能正常预览的 PDF")
    return pdf


def capture(url, endpoint):
    if len(url) > 1024 or not WECHAT_LINK.fullmatch(url):
        raise StoreError("请填写微信公众号原文地址")
    if not endpoint:
        raise StoreError("当前环境还未配置网页归档服务，请补交浏览器保存的 PDF")
    client = build_opener(ProxyHandler({}), NoRedirect())
    article = Article()
    deadline = time.monotonic() + 65
    try:
        raw = _fetch(client, url, "", ARTICLE_LIMIT, deadline)
        article.feed(raw.decode("utf-8", errors="replace"))
        article.close()
    except (URLError, OSError, ValueError) as exc:
        raise StoreError("无法读取公众号原文，请确认网页可公开打开或补交带图 PDF") from exc
    content = re.sub(r"\n\s*\n+", "\n\n", "".join(article.text)).strip()
    if not article.title or not article.root or article.depth or not (content or article.images):
        raise StoreError("公众号页面缺少可归档正文，请补交带图 PDF")
    if len(article.images) > 40:
        raise StoreError("公众号文章图片超过自动归档上限，请补交带图 PDF")
    images, budget = {}, IMAGE_TOTAL_LIMIT
    try:
        for src, index in article.images.items():
            images[index], size = _image_data(client, src, min(IMAGE_LIMIT, budget), deadline)
            budget -= size
    except (URLError, OSError, ValueError) as exc:
        raise StoreError("公众号文章有图片无法完整读取，请补交带图 PDF") from exc
    body = re.sub(r'(<img src=")asset:(\d+)(")', lambda m: m[1] + images[int(m[2])] + m[3],
                  "".join(article.markup))
    pdf = _render(client, endpoint, _article_html(article.title, url, body))
    return {"title": article.title[:240], "text": content[:16000],
            "text_truncated": len(content) > 16000, "images": len(images), "raw": pdf}
