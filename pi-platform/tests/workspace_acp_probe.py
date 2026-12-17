"""Offline protocol probe in an isolated, networkless Docker container."""
import os, json, subprocess, sys
from pathlib import Path
from uuid import uuid4

ws, project, agent, task, issue = [str(uuid4()) for _ in range(5)]
cwd = Path('/workspace/workspaces/test')
(cwd/'.multica').mkdir(parents=True)
(cwd/'.multica/daemon_task_context.json').write_text(json.dumps(dict(
    managed_by='multica-daemon-task',agent_id=agent,issue_id=issue)))
os.chdir(cwd)
os.environ.update(MULTICA_TASK_ID=task,MULTICA_AGENT_ID=agent,MULTICA_WORKSPACE_ID=ws,
                  PI_WORKSPACE_ID=ws,PI_WORKSPACE_PROJECT=project,MULTICA_TOKEN='mat_'+str(uuid4()),
                  PATH='/tmp:'+os.environ['PATH'])
for name,text in [('node','cat'),('multica',"echo '"+json.dumps({"workspace_id":ws,"project_id":project,
        "id":issue,"title":"Simulated"})+"'")]:
    path=Path('/tmp')/name
    path.write_text('#!/bin/sh\n'+text+'\n')
    path.chmod(0o755)
os.environ['PI_TASK_FINDER_FOLDER']='sample'
root=Path('/data/task-archive/sample/TEST-1_sample')
(root/('.multica-id-'+ws+'-'+issue)).mkdir(parents=True)
for name in ['PROGRESS.md','MEMORY.md','manifest.json']:
    (root/name).write_text("previous-result-abc")

def invoke():
    request=dict(jsonrpc="2.0",id=1,method="session/prompt",params=dict(prompt=[dict(type="text",text="resume")]))
    data=subprocess.check_output(['kimi','acp'],input=json.dumps(request).encode()+b'\n',timeout=10)
    return json.loads(data)['params']['prompt']

assert "previous-result-abc" in invoke()[1]['text']
Path('analysis.py').write_text("print(1)")
for _ in range(2):
    result = json.loads(subprocess.check_output(['python3','-B','/opt/task-workspace/scripts/context.py','--save','analysis.py']))
assert (root/result['path']).read_text()=='print(1)'
assert len(list((root/'03_scripts').iterdir()))==1
os.environ['PI_WORKSPACE_PROJECT']=str(uuid4())
assert len(invoke())==1
print('ACP context, save, retry and scope PASS')
