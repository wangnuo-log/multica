"""Private chat snapshots and explicit, version-pinned copies to task folders."""
from contextlib import contextmanager
import hashlib
import io
import json
import os
import re
from uuid import UUID, uuid4

from task_archive import DIRECTORY_FLAGS, archive_directory, archive_file, validate_name

PAGE = "/docs/chat-files"
SHARE = "/docs/api/chat-files"
ROUTES = (PAGE, SHARE)


def redact(text):
    text = re.sub(r'(?i)(bearer\s+|(?:token|password|api[_-]?key)\s*[:=]\s*)\S+', r'\1[已隐藏]', text)
    text = re.sub(r'(?i)\b(?:mat_|mcn_|sk-)[\w-]{8,}', '[已隐藏]', text)
    return re.sub(r'(?<!\d)(?:1[3-9]\d{9}|\d{17}[xX]|\d{12,19})(?!\d)', '[已脱敏]', text)


def label(value):
    return re.sub(r'[\\/:\x00-\x1f\x7f]', '_', redact(value or '')).strip(' .')[:40] or '未命名'


@contextmanager
def folder(root, parts=(), create=False):
    fd = os.dup(root) if isinstance(root, int) else os.open(root, DIRECTORY_FLAGS)
    try:
        for part in parts:
            validate_name(part)
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def index_key(workspace, user, session):
    return '.chat-' + '-'.join(str(UUID(str(v))) for v in (workspace, user, session))


def digest(stream, output=None):
    sha = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        sha.update(block)
        if output:
            output.write(block)
    return sha.hexdigest()


def atomic(fd, name, source, expected=None, check=None):
    validate_name(name)
    tmp = '.partial-' + uuid4().hex
    out = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=fd)
    try:
        with os.fdopen(out, 'wb') as stream:
            actual = digest(source, stream)
        if expected and actual != expected:
            raise ValueError('stale file')
        if check:
            check()
            try:
                os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
            except FileExistsError:
                with archive_file(fd, name) as (old, _):
                    if digest(old) != actual:
                        raise ValueError('name conflict')
                return False
        else:
            os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        return True
    finally:
        try:
            os.unlink(tmp, dir_fd=fd)
        except FileNotFoundError:
            pass


def read_index(root, key):
    try:
        with archive_file(root, key) as (stream, _):
            return json.load(stream)
    except FileNotFoundError:
        return None


def write_index(root, key, data):
    atomic(root, key, io.BytesIO(json.dumps(data, ensure_ascii=False).encode()))


def verify_path(root, key, index):
    user, session = index['path']
    owner = '.user-' + key[len('.chat-'):-37]
    with folder(root, [user]) as parent:
        if read_index(parent, '.multica-owner') != owner:
            raise PermissionError
        with folder(parent, [session]) as fd:
            if read_index(fd, '.multica-owner') != key:
                raise PermissionError


def authorize(api, workspace, user, session):
    row = api('/api/chat/sessions/' + str(UUID(session)))
    if ((row['workspace_id'], row['creator_id'], row['id']) != (workspace, user, session)
            or row.get('channel_source')):
        raise PermissionError
    return row


def target(api, workspace, project, issue):
    row = api('/api/issues/' + str(UUID(issue)))
    if (not project or row.get('archived_at') or
            (row['workspace_id'], row.get('project_id'), row['id']) != (workspace, project, issue)):
        raise PermissionError
    return row


def share(root, index, selected, tasks, workspace, issue, session, check):
    files = index['files']
    if (not isinstance(selected, dict) or not selected or
            any(k not in files or files[k]['sha'] != sha for k, sha in selected.items())):
        raise ValueError('invalid selection')
    check()
    copied = 0
    with folder(root, index['path']) as src:
        for key, sha in selected.items():
            parts = key.split('/')
            dest = ('来自对话', '单聊-' + session, *parts[:-1])
            stem, ext = os.path.splitext(parts[-1])
            name = stem + '-' + sha[:16] + ext
            with folder(src, parts[:-1]) as parent, archive_file(parent, parts[-1]) as (stream, _):
                with archive_directory(tasks, workspace, issue, dest, create=True) as fd:
                    copied += atomic(fd, name, stream, sha, check)
    return copied


def handle(handler, path, api, workspace, user, with_body):
    from urllib.parse import parse_qs, urlparse
    from urllib.error import HTTPError
    from pathlib import Path
    import personal_calendar
    import project_schedule

    base = os.getenv('PI_CHAT_ARCHIVE_ROOT')
    project = os.getenv('PI_WORKSPACE_PROJECT')
    if not base:
        return handler._fail(503, '尚未配置对话目录。')
    try:
        query = parse_qs(urlparse(handler.path).query)
        if path == PAGE and not query:
            body = ("<!doctype html><meta charset=utf-8><title>对话文件</title>"
                    "<main style='margin:12vh auto;max-width:32em;font:16px system-ui'>"
                    "<h1>对话文件</h1><p>请从具体对话中打开文件。这里只显示你有权查看的单聊附件。</p></main>")
            return handler._send(body.encode(), 'text/html; charset=utf-8', with_body)
        sid = str(UUID(query['session'][0]))
        session = authorize(api, workspace, user, sid)
        key = index_key(workspace, user, sid)
        with folder(base) as root:
            index = read_index(root, key)
            if index and index.get('pending'):
                index = {}
            if index:
                verify_path(root, key, index)
            if path == SHARE:
                length = int(handler.headers.get('Content-Length', 0))
                if not 0 < length <= 1048576 or handler.headers.get_content_type() != 'application/json':
                    raise ValueError
                payload = json.loads(handler.rfile.read(length))
                if payload.get('action') == 'save':
                    if index is None:
                        atomic(root, key, io.BytesIO(b'{}'), check=lambda: None)
                    return handler._json(202, {'pending': True})
                if payload['action'] != 'share' or not index or not handler.task_archive_root or not project:
                    raise ValueError
                issue = str(UUID(payload['issue']))
                projects = personal_calendar.load_projects(api, workspace)
                if project not in projects or projects[project].get('archived_at'):
                    raise PermissionError
                target(api, workspace, project, issue)
                with archive_directory(handler.task_archive_root, workspace, issue):
                    pass

                def check():
                    authorize(api, workspace, user, sid)
                    target(api, workspace, project, issue)

                count = share(root, index, payload['files'], handler.task_archive_root,
                              workspace, issue, sid, check)
                return handler._json(200, {'copied': count})
            if 'file' in query:
                name = next((k for k in index['files']
                             if hashlib.sha256(k.encode()).hexdigest() == query['file'][0]), None) if index else None
                if not index or name not in index['files']:
                    raise PermissionError
                parts = name.split('/')
                with folder(root, index['path'] + parts[:-1]) as parent:
                    return handler._download_task_file(parent, parts[-1], with_body)
            if 'data' in query:
                if index:
                    index.pop('path', None)
                    for name, meta in index['files'].items():
                        meta.pop('stamp', None)
                        meta['id'] = hashlib.sha256(name.encode()).hexdigest()
                return handler._json(200, dict(title=session['title'], snapshot=index))
            if 'targets' in query:
                targets = []
                if project and handler.task_archive_root:
                    projects = personal_calendar.load_projects(api, workspace)
                    if project in projects and not projects[project].get('archived_at'):
                        for row in project_schedule.load_issues(api, workspace, projects, project):
                            try:
                                with archive_directory(handler.task_archive_root, workspace, row['id']):
                                    targets.append(dict(id=row['id'], project=projects[project]['title'],
                                                        name=row['identifier'] + ' ' + row['title']))
                            except FileNotFoundError:
                                continue
                return handler._json(200, targets)
            body = Path(__file__).with_name('chat_files.html').read_bytes()
            return handler._send(body, 'text/html; charset=utf-8', with_body,
                                 [('Referrer-Policy', 'no-referrer'), ('X-Frame-Options', 'DENY')])
    except (HTTPError, PermissionError):
        return handler._json(403, {'error': '无权访问此对话或目标任务，请检查成员及项目权限。'})
    except (KeyError, TypeError, ValueError, AttributeError, FileNotFoundError):
        return handler._json(409, {'error': '文件、选择或任务已变化，请刷新后核对。已归档的文件可安全重试。'})
    except OSError:
        return handler._json(503, {'error': '目录或服务暂不可用，请稍后重试。'})
