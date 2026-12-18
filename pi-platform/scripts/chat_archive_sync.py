"""Run a single worker per private archive mount.

Share PI_CHAT_ARCHIVE_ROOT with the dashboard only. Use the same OS user and
a private (0700) mount outside any static root or agent directory. Set
PI_CHAT_WORKSPACE_ID to the dashboard's PI_CALENDAR_WORKSPACE_ID. Supply a
read-only PostgreSQL connection string through PI_CHAT_DSN_FILE. Mount the
backend uploads directory read-only at PI_CHAT_UPLOAD_ROOT. Mount the runtime
workspaces directory read-only at PI_CHAT_WORK_ROOT and set PI_CHAT_RUNTIME_PATH
to its absolute path inside the runtime. Keep the hidden enrollment indexes
and start timestamp with the data when backing up or restoring this mount.
"""
import datetime as dt
import hashlib
import io
import itertools
import json
import os
from pathlib import Path, PurePosixPath
import re
import time
from uuid import UUID

from chat_archive import (archive_file, atomic, digest, folder, index_key, label,
                          read_index, redact, write_index)
from task_archive import list_entries

SESSIONS = """
SELECT s.id, s.creator_id, s.created_at, s.title, u.name, a.name, s.work_dir
FROM chat_session s JOIN "user" u ON u.id=s.creator_id JOIN agent a ON a.id=s.agent_id
JOIN member m ON m.workspace_id=s.workspace_id AND m.user_id=s.creator_id
WHERE s.workspace_id=%s AND (s.created_at >= %s OR s.id=ANY(%s::uuid[]))
AND NOT s.is_agent_intro
AND NOT EXISTS (SELECT 1 FROM channel_chat_session_binding b WHERE b.chat_session_id=s.id)
AND NOT EXISTS (SELECT 1 FROM lark_chat_session_binding b WHERE b.chat_session_id=s.id)
AND (s.explicitly_created_at IS NOT NULL OR EXISTS
     (SELECT 1 FROM chat_message c WHERE c.chat_session_id=s.id AND c.message_kind='message'))
"""


def save(fd, files, parts, stream, stamp=None):
    key = '/'.join(parts)
    prev = files.get(key, {})
    with folder(fd, parts[:-1], True) as parent:
        if stamp and prev.get('stamp') == stamp:
            try:
                info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
                if [info.st_size, info.st_mtime_ns] == prev['saved']:
                    return
            except FileNotFoundError:
                pass
        sha = digest(stream)
        if prev.get('sha') == sha:
            try:
                with archive_file(parent, parts[-1]) as (old, _):
                    if digest(old) == sha:
                        return
            except FileNotFoundError:
                pass
        stream.seek(0)
        atomic(parent, parts[-1], stream, sha)
        info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        files[key] = dict(sha=sha, stamp=stamp, saved=[info.st_size, info.st_mtime_ns])


def filename(name):
    stem, ext = os.path.splitext(name)
    safe = label(stem)
    suffix = ext if re.fullmatch(r'\.[a-zA-Z0-9_-]{1,16}', ext) else ''
    if safe + suffix != name:
        safe += '-' + hashlib.sha256(name.encode()).hexdigest()[:12]
    return safe + suffix


def walk(src, dest, files, parts=('工作文件',)):
    for name, nested in list_entries(src):
        if (name.startswith('.') or name in ('node_modules', '__pycache__', 'AGENTS.md', 'CLAUDE.md')
                or name.lower().endswith(('.pem', '.key', '.p12', '.pfx'))
                or name.lower() in ('id_rsa', 'id_ed25519', 'credentials.json')):
            continue
        safe = filename(name)
        if nested:
            with folder(src, [name]) as child:
                walk(child, dest, files, (*parts, safe))
        else:
            with archive_file(src, name) as (stream, size):
                info = os.fstat(stream.fileno())
                save(dest, files, (*parts, safe), stream, [info.st_ino, size, info.st_mtime_ns])


def work(db, workspace, sid, workdir, dest, files):
    base = PurePosixPath(os.environ['PI_CHAT_RUNTIME_PATH'])
    parts = PurePosixPath(workdir).relative_to(base).parts
    if (len(parts) != 3 or parts[2] != 'workdir' or
            not parts[0].endswith('-' + str(workspace)[-12:])):
        raise ValueError
    with folder(os.environ['PI_CHAT_WORK_ROOT'], parts[:2]) as env:
        with archive_file(env, '.task_owner') as (stream, _):
            raw = stream.read(1024).decode().strip()
            owner = json.loads(raw) if raw.startswith('{') else {'task_id': raw}
            task = str(UUID(owner['task_id']))
        if (owner.get('workspace_id', str(workspace)) != str(workspace)
                or not parts[1].endswith('-' + task[-12:]) or not db.execute(
                    """SELECT 1 FROM agent_task_queue WHERE id=%s
                       AND chat_session_id=%s AND work_dir=%s""",
                    (task, sid, workdir)).fetchone()):
            raise ValueError
        with folder(env, ['workdir']) as src:
            walk(src, dest, files)


OWNER = '.multica-owner'


def reserve(parent, name, owner):
    # mkdir also handles case and Unicode collisions on the host filesystem.
    for number in itertools.count(1):
        candidate = name if number == 1 else f'{name}_{number:02d}'
        try:
            os.mkdir(candidate, mode=0o700, dir_fd=parent)
        except FileExistsError:
            continue
        with folder(parent, [candidate]) as fd:
            write_index(fd, OWNER, owner)
        return candidate


def check_owner(fd, owner):
    if read_index(fd, OWNER) != owner:
        raise ValueError('archive folder ownership mismatch')


def locate(root, workspace, row, key, index):
    sid, uid, created, title, user, agent, _ = row
    if key != index_key(workspace, uid, sid):
        raise ValueError('archive identity mismatch')
    owner = f'.user-{workspace}-{uid}'
    username = read_index(root, owner)
    if username is None:
        if 'path' in index:
            raise ValueError('migrate existing chat folders before syncing')
        username = reserve(root, label(user), owner)
        write_index(root, owner, username)
    with folder(root, [username]) as parent:
        check_owner(parent, owner)
        if 'path' not in index:
            date = created.astimezone(dt.timezone(dt.timedelta(hours=8))).date()
            name = f'{date}_{label(agent)}_{label(title)}'
            # Leave room for suffixes on filesystems with 255-byte components.
            name = name.encode()[:236].decode(errors='ignore')
            session = reserve(parent, name, key)
            index['path'] = [username, session]
            # Persist the reservation even if reading an attachment fails.
            write_index(root, key, {'path': index['path'], 'pending': True})
        if len(index['path']) != 2 or index['path'][0] != username:
            raise ValueError('archive user mismatch')
        with folder(parent, [index['path'][1]]) as fd:
            check_owner(fd, key)
    return index['path']


def snapshot(db, workspace, row, root, key):
    sid, uid, created, title, user, agent, workdir = row
    index = read_index(root, key) or {}
    locate(root, workspace, row, key, index)
    index.pop('pending', None)
    files = index.setdefault('files', {})
    warnings = index['warnings'] = []
    with folder(root, index['path']) as dest:
        for name in ('上传附件', '生成文件', '工作文件'):
            with folder(dest, [name], True):
                pass
        lines = ['# ' + redact(title or '对话'), '']
        rows = db.execute("""SELECT created_at,role,content FROM chat_message
                            WHERE chat_session_id=%s AND message_kind='message'
                            AND role IN ('user','assistant') ORDER BY created_at,id""", (sid,))
        for when, role, text in rows:
            lines.extend([f'## {role} · {when.isoformat()}', '', redact(text or ''), ''])
        save(dest, files, ('对话记录.md',), io.BytesIO('\n'.join(lines).encode()))
        rows = db.execute("""SELECT a.id,a.filename,a.url,a.size_bytes,a.uploader_type
                            FROM attachment a JOIN chat_message m ON m.id=a.chat_message_id
                            WHERE a.workspace_id=%s AND a.chat_session_id=%s AND m.chat_session_id=%s
                            AND m.message_kind='message'""", (workspace, sid, sid))
        for aid, original, url, size, actor in rows:
            try:
                path = PurePosixPath(url)
                if (str(path.parent) != '/uploads/workspaces/' + str(workspace)
                        or not re.fullmatch(str(aid) + r'(?:\.[\w-]+)?', path.name)):
                    raise ValueError
                group = '生成文件' if actor == 'agent' else '上传附件'
                with folder(os.environ['PI_CHAT_UPLOAD_ROOT'], ['workspaces', str(workspace)]) as parent:
                    with archive_file(parent, path.name) as (stream, actual):
                        if actual != size:
                            raise ValueError
                        save(dest, files, (group, str(aid)[-12:] + '_' + filename(original)), stream,
                             [str(aid), actual, os.fstat(stream.fileno()).st_mtime_ns])
            except (OSError, ValueError):
                warnings.append('附件未能读取：' + filename(original))
        if workdir:
            try:
                work(db, workspace, sid, workdir, dest, files)
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                warnings.append('工作目录缺失、归属无法确认或文件未完整读取。已保留此前保存的文件。')
        else:
            warnings.append('尚无可定位的工作目录。')
    index['updated'] = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    write_index(root, key, index)


def sync(db, root, workspace):
    start = '.since-' + str(workspace)
    since = read_index(root, start)
    if not since:
        since = db.execute('SELECT now()').fetchone()[0].isoformat()
        write_index(root, start, since)
    prefix = '.chat-' + str(workspace) + '-'
    requests = {name for name in os.listdir(root) if name.startswith(prefix)
                and re.fullmatch(r'[a-f0-9-]{36}-[a-f0-9-]{36}', name[len(prefix):])}
    ids = [UUID(name[-36:]) for name in requests]
    for row in db.execute(SESSIONS + " ORDER BY s.created_at, s.id", (workspace, since, ids)).fetchall():
        sid, user, created = row[:3]
        key = index_key(workspace, user, sid)
        if created < dt.datetime.fromisoformat(since) and key not in requests:
            continue
        try:
            snapshot(db, workspace, row, root, key)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print('Chat snapshot failed:', type(exc).__name__, flush=True)


if __name__ == '__main__':
    import psycopg

    os.umask(0o077)
    workspace = UUID(os.environ['PI_CHAT_WORKSPACE_ID'])
    with folder(os.environ['PI_CHAT_ARCHIVE_ROOT']) as root:
        while True:
            try:
                with psycopg.connect(Path(os.environ['PI_CHAT_DSN_FILE']).read_text().strip(),
                                     options='-c default_transaction_read_only=on', autocommit=True) as db:
                    sync(db, root, workspace)
            except psycopg.Error as exc:
                print('Chat sync unavailable:', type(exc).__name__, flush=True)
            time.sleep(30)
