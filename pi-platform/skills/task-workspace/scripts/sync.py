"""Extend the existing single-project archive worker with a project-wide pass."""
import logging
import os
import aliases
from urllib.parse import urlencode
from uuid import UUID

import task_archive_sync as base
from task_archive import UPLOAD_DIRECTORY, archive_directory
from records import update


def discover(api, project):
    offset = 0
    while True:
        page = api.get('/api/issues?'+urlencode(dict(project_id=project, limit=100, offset=offset,
                                                     sort='created_at', direction='asc')))
        yield from page['issues']
        offset += len(page['issues'])
        if offset >= page['total']:
            return
        if not page['issues']:
            raise ValueError("项目分页不完整")


def sync(api, root, workspace, projects, property_id, planning=None):
    if len(projects)!=1 or not planning:
        raise ValueError('需要单个试点项目和原有归档配置')
    project = str(UUID(next(iter(projects))))
    stats = dict(copied=0, errors=0, tasks=0, linked=0)
    folder = os.environ.get("PI_TASK_FINDER_FOLDER")
    shortcuts = {}
    for row in discover(api, project):
        uid = str(UUID(row['id']))
        if not base.in_scope(row, workspace, project, uid) or row.get('archived_at'):
            continue

        def check():
            item = api.project_task(project, uid)
            if not base.in_scope(item, workspace, project, uid) or item.get('archived_at'):
                raise base.ProjectScopeChanged

        try:
            check()
            issue = api.issue(uid)
            if not base.in_scope(issue, workspace, project, uid):
                continue
            comments = api.get('/api/issues/'+uid+'/comments')
            if not isinstance(comments, list):
                raise ValueError('评论读取失败')
            files = [a for a in issue.get('attachments') or [] if a.get('issue_id') == uid]
            for c in comments:
                if c.get('issue_id') == uid and not c.get('deleted_at') and c.get('id'):
                    files.extend(a for a in c.get('attachments') or [] if a.get('comment_id') == c['id'])
            check()
            with archive_directory(root, workspace, uid, create=True) as fd:
                for a in files:
                    if a.get('workspace_id') != workspace or a.get('size_bytes', -1)<0:
                        continue
                    with archive_directory(root, workspace, uid, (UPLOAD_DIRECTORY,), create=True) as uploads:
                        stats['copied'] += base.save_attachment(uploads,str(UUID(a['id'])),a['filename'],
                                                               a['size_bytes'],api.attachment,check)
                update(fd, issue, comments, check)
            check()
            verified = api.issue(uid)
            if not base.in_scope(verified,workspace,project,uid):
                continue
            current = (verified.get('properties') or {}).get(property_id)
            if not current:
                check()
                api.property(uid, property_id, planning.origin+base.TASK+'?issue='+uid)
                stats['linked'] += 1
            if planning.matches(issue) and (not current or base.matches_link(current,uid)):
                fresh = api.issue(uid)
                if base.in_scope(fresh,workspace,project,uid):
                    planning.reconcile(api,root,workspace,fresh,property_id,check)
            if folder:
                name = aliases.display_name(verified['identifier'],verified['title'])
                if name in shortcuts and shortcuts[name] != uid:
                    raise ValueError("任务显示名称冲突")
                shortcuts[name] = uid
            stats['tasks'] += 1
        except (OSError, KeyError, ValueError, TypeError, base.ProjectScopeChanged) as exc:
            logging.warning("工作目录同步待复查 %s %s", uid, type(exc).__name__)
            stats['errors'] += 1
    if folder and not stats['errors']:
        try:
            aliases.refresh(root, folder, workspace, shortcuts)
        except (OSError, ValueError) as exc:
            logging.warning("工作目录快捷方式未更新 %s", type(exc).__name__)
            stats['errors'] += 1
    return stats


if __name__ == '__main__':
    base.sync_once = sync
    raise SystemExit(base.main())
