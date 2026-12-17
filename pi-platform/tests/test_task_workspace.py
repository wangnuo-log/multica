import io
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from uuid import uuid4
import json

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'),str(ROOT/'skills/task-workspace/scripts')]
import records
import context
from task_archive import archive_directory
import project_schedule


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.w, self.p, self.uid = [str(uuid4()) for _ in range(3)]
        self.row = dict(workspace_id=self.w, project_id=self.p, id=self.uid,
                        title="工作", identifier="TEST-1", status="todo")
        self.path=Path(self.temp.name)/self.w/self.uid

    def test_workspace(self):
        with archive_directory(self.temp.name,self.w,self.uid,create=True) as fd:
            def run():
                records.update(fd,self.row,[dict(issue_id=self.uid, content="进展 13800138000"),
                               dict(issue_id='other',content="其他任务")],lambda: None)
            run()
            path=self.path/'TASK.md'
            before=path.stat().st_mtime_ns
            run()
            self.assertEqual(path.stat().st_mtime_ns,before)
            self.assertTrue(all((self.path/d).is_dir() for d in records.FOLDERS))
            with patch.object(context,'ROOT',self.temp.name),patch.object(context,'assigned',return_value=(self.w,self.uid,self.row)):
                result=context.read(Path.cwd())
                self.assertIn("进展",result['PROGRESS.md'])
                self.assertNotIn('13800138000',result['MEMORY.md'])
                self.assertNotIn("其他任务",result['MEMORY.md'])
            (self.path/'03_scripts'/'script.py').write_text('print(1)')
            run()
            self.assertEqual(len(json.loads((self.path/'manifest.json').read_text())['files']),1)

    def test_preview(self):
        html=project_schedule.preview(self.row,("script.py",),io.BytesIO(b"<script>test</script>"),21,{})
        self.assertIn('&lt;script&gt;',html)
        self.assertNotIn('<script>',html)

    def test_existing_notes_not_overwritten(self):
        with archive_directory(self.temp.name,self.w,self.uid,create=True) as fd:
            path=self.path/'MEMORY.md'
            path.write_text('已有人写入')
            with self.assertRaises(FileExistsError):
                records.update(fd,self.row,[],lambda:None)
            self.assertEqual(path.read_text(),'已有人写入')
