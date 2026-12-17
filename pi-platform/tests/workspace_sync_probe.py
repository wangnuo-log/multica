"""Run with the deployed task_archive_sync library on PYTHONPATH."""
import sys,io,tempfile
from pathlib import Path
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/task-workspace/scripts'))
import sync
import os
from unittest.mock import patch
w,p,t,a,prop=[str(uuid4()) for _ in range(5)]
issue=dict(id=t,workspace_id=w,project_id=p,identifier='TEST-1',title='test',properties={},attachments=[dict(issue_id=t,workspace_id=w,id=a,filename='a.py',size_bytes=3)])
class API:
    def get(self,path):return [] if 'comments' in path else dict(issues=[issue],total=1)
    def issue(self,uid):return issue
    def project_task(self,*args):return issue
    def property(self,uid,key,val):issue['properties'][key]=val
    def attachment(self,uid):return io.BytesIO(b'abc')
with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, PI_TASK_FINDER_FOLDER="sample"):
    def run():return sync.sync(API(),d,w,{p},prop,sync.base.PlanningEnrollment(frozenset(),'https://example.org',''))
    assert run()==dict(tasks=1,errors=0,copied=1,linked=1)
    assert run()==dict(tasks=1,errors=0,copied=0,linked=0)
    assert (Path(d)/'sample/TEST-1_test'/'上传附件'/a/'a.py').read_bytes()==b'abc'
    issue['title']='renamed'
    assert run()['errors']==0
    assert not (Path(d)/'sample/TEST-1_test').exists()
    assert not (Path(d)/w).exists()
    assert (Path(d)/'sample/TEST-1_renamed'/'上传附件'/a/'a.py').read_bytes()==b'abc'
    issue['project_id']=str(uuid4())
    assert run()['tasks']==0
    print('attachment, duplicate, project scope PASS')
