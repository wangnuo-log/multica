"""Descriptor-relative, atomic updates of system-managed workspace snapshots."""
import hashlib
import json
import os
import re
from uuid import uuid4

from task_archive import archive_file, list_entries, DIRECTORY_FLAGS, STAGING_PREFIX

FOLDERS = ('01_raw', '02_references', '03_scripts', '04_processed', '05_results',
           '06_figures', '07_reports', '08_runs', '09_archive')
GENERATED = '<!-- multica-task-workspace:v1 -->'


def redact(text):
    text = re.sub(r'(?i)(bearer\s+|(?:token|password|api[_-]?key)\s*[:=]\s*)\S+', r'\1[已隐藏]', text)
    text = re.sub(r'(?i)\b(?:mat_|mcn_|sk-)[\w-]{8,}', '[已隐藏]', text)
    return re.sub(r'(?<!\d)(?:1[3-9]\d{9}|\d{17}[xX]|\d{12,19})(?!\d)', '[已脱敏]', text)


def publish(fd, name, value):
    raw = value.encode()
    try:
        with archive_file(fd, name) as (stream, size):
            old = stream.read(max(len(raw), 128)+1)
            if old == raw:
                return
            if not old.startswith((GENERATED.encode(), b'{"generator":"multica-task-workspace:v1",')):
                raise FileExistsError("保留已有的非系统文件")
    except FileNotFoundError:
        pass
    temp = STAGING_PREFIX + uuid4().hex
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640, dir_fd=fd), "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, name, src_dir_fd=fd, dst_dir_fd=fd)


def inventory(fd, prefix=""):
    for name, folder in list_entries(fd):
        if name.startswith('.') or (not prefix and name in ('manifest.json','TASK.md','MEMORY.md','PROGRESS.md')):
            continue
        if folder:
            child = os.open(name, DIRECTORY_FLAGS, dir_fd=fd)
            try:
                yield from inventory(child, prefix+name+'/')
            finally:
                os.close(child)
        else:
            with archive_file(fd, name) as (stream, size):
                digest = hashlib.sha256()
                for chunk in iter(lambda: stream.read(1024*1024), b''):
                    digest.update(chunk)
                yield dict(path=redact(prefix+name), size=size, sha256=digest.hexdigest())


def update(fd, issue, comments, check):
    for name in FOLDERS:
        try:
            os.mkdir(name, 0o750, dir_fd=fd)
        except FileExistsError:
            os.close(os.open(name, DIRECTORY_FLAGS, dir_fd=fd))
    title = issue['identifier']+' '+issue['title']
    status = issue.get('status_name') or issue.get('status_category') or issue.get('status')
    ordered = sorted((c for c in comments if c.get('issue_id') == issue['id'] and not c.get('deleted_at')),
                     key=lambda c:c.get('created_at',''))
    notes = ['### '+str(c.get('created_at',''))+' · '+str(c.get('author_type',''))+' · '+str(c.get('id',''))+
             '\n\n'+(c.get('content') or '') for c in ordered]
    files = list(inventory(fd))
    docs = {
        "TASK.md": f"# {title}\n\n负责人 ID：{issue.get('assignee_id') or '待分配'}\n\n截止日：{issue.get('due_date') or '待定'}\n\n"+(issue.get('description') or '暂无说明'),
        "PROGRESS.md": f"# 工作交接 · {title}\n\n状态：{status} · 文件数：{len(files)}\n\n## 最近反馈\n\n"+('\n\n'.join(notes[-3:]) or '暂无反馈，请核对原任务。'),
        "MEMORY.md": "# 任务记忆 · "+title+"\n\n以下为原任务评论，结论以负责人确认为准。\n\n"+('\n\n'.join(notes) or '暂无评论。')
    }
    check()
    for name, text in docs.items():
        publish(fd, name, GENERATED+'\n'+redact(text)+'\n')
    publish(fd, 'manifest.json', json.dumps(dict(generator='multica-task-workspace:v1',
            workspace_id=issue['workspace_id'],project_id=issue['project_id'],issue_id=issue['id'],
            identifier=issue['identifier'],files=files), ensure_ascii=False, separators=(',',':')))
