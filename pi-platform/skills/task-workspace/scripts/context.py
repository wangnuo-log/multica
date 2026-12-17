"""Recover one verified native issue workspace using the current daemon task identity."""
import argparse
import hashlib
import shutil
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID, uuid4

sys.path.insert(0, '/opt/tools/project-plan')
from task_archive import archive_directory, archive_file, DIRECTORY_FLAGS, validate_name
from records import redact

ROOT = '/data/task-archive'


def assigned(cwd):
    env = os.environ
    if not env.get('MULTICA_TASK_ID') or not env.get('MULTICA_TOKEN','').startswith('mat_'):
        raise PermissionError('缺少任务身份')
    workspace = str(UUID(env['MULTICA_WORKSPACE_ID']))
    if workspace != env['PI_WORKSPACE_ID']:
        raise PermissionError('工作区不匹配')
    path = Path(cwd).resolve()
    path.relative_to('/workspace/workspaces')
    marker = json.loads((path/'.multica/daemon_task_context.json').read_text())
    if (marker.get('managed_by') != 'multica-daemon-task' or marker.get('chat_session_id')
            or not marker.get('agent_id') or marker['agent_id'] != env.get('MULTICA_AGENT_ID')):
        raise PermissionError('非当前任务')
    uid = str(UUID(marker['issue_id']))
    row = json.loads(subprocess.check_output(['multica','issue','get',uid,'--output','json'],
                                            timeout=6, stderr=subprocess.DEVNULL))
    if (row.get('id') != uid or row.get('workspace_id') != workspace or row.get('archived_at')
            or row.get('project_id') != env['PI_WORKSPACE_PROJECT']):
        raise PermissionError('任务不在试点范围内')
    return workspace, uid, row


def read(cwd):
    ws, uid, row = assigned(cwd)
    result = dict(issue=uid, title=redact(row['title']), status=row.get('status_name') or row.get('status'),
                  description=redact(row.get('description') or '')[:3200])
    try:
        with archive_directory(ROOT,ws,uid) as fd:
            for key, limit in [('PROGRESS.md',3000),('MEMORY.md',2400),('manifest.json',4096)]:
                with archive_file(fd,key) as (stream,size):
                    if key=='MEMORY.md' and size>limit:
                        stream.seek(size-limit)
                    result[key]=redact(stream.read(limit).decode('utf8','replace'))
    except FileNotFoundError:
        result['notice']='目录尚未同步，请读取最新原任务评论。'
    return result


def save(path):
    ws, uid, _ = assigned(Path.cwd())
    if path.is_absolute() or not path.name:
        raise ValueError('需要相对路径')
    for name in path.parts:
        validate_name(name)
        if name.startswith('.'):
            raise ValueError('不归档隐藏文件')
    ext = path.suffix.lower()
    folder = ('03_scripts' if ext in {'.py','.r','.sh','.nf','.ipynb','.rmd','.js','.sql'} else
              '06_figures' if ext in {'.jpg','.png','.svg','.tiff'} else
              '07_reports' if ext in {'.pdf','.pptx','.md','.docx','.html'} else '05_results')
    src = os.open('.', DIRECTORY_FLAGS)
    try:
        for part in path.parts[:-1]:
            child = os.open(part,DIRECTORY_FLAGS,dir_fd=src)
            os.close(src)
            src = child
        with archive_file(src,path.name) as (stream,size), archive_directory(ROOT,ws,uid,(folder,),create=True) as fd:
            digest = hashlib.sha256()
            for chunk in iter(lambda:stream.read(1048576),b''):
                digest.update(chunk)
            name = digest.hexdigest()[:16]+'_'+redact(path.name)
            stream.seek(0)
            tmp = '.multica-upload-'+uuid4().hex
            with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o640,dir_fd=fd),'wb') as out:
                shutil.copyfileobj(stream,out)
            try:
                if assigned(Path.cwd())[:2] != (ws,uid):
                    raise PermissionError('任务上下文已变更')
                try:
                    os.link(tmp,name,src_dir_fd=fd,dst_dir_fd=fd)
                except FileExistsError:
                    with archive_file(fd,name) as (old,_):
                        compare = hashlib.sha256()
                        for chunk in iter(lambda:old.read(1048576),b''):
                            compare.update(chunk)
                        if compare.digest()!=digest.digest():
                            raise
            finally:
                os.unlink(tmp,dir_fd=fd)
        return dict(issue=uid,path=folder+'/'+name,bytes=size)
    finally:
        os.close(src)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--save',type=Path)
    args=parser.parse_args()
    try:
        print(json.dumps(save(args.save) if args.save else read(Path.cwd()),ensure_ascii=False))
    except (ValueError,OSError,KeyError,subprocess.SubprocessError) as error:
        print(json.dumps(dict(error=type(error).__name__)))
        sys.exit(1)
