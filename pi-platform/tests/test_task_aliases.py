from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'skills/task-workspace/scripts')]
import aliases


class FinderLinks(unittest.TestCase):
    def test_safe_names(self):
        self.assertEqual(aliases.display_name('TEST-52','示例任务与评估'),'TEST-52_示例任务与评估')
        name = aliases.display_name('TEST-1','../外部:13800138000'+'长'*200)
        self.assertNotIn('/',name)
        self.assertNotIn('13800138000',name)
        self.assertLessEqual(len(name.encode()),220)

    def test_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws,uid = str(uuid4()),str(uuid4())
            target = root/ws/uid
            target.mkdir(parents=True)
            folder = root/'sample'
            def update(name):
                aliases.refresh(root,'sample',ws,{name:uid} if name else {})
            update('TASK-1_old')
            update('TASK-1_old')
            self.assertTrue((folder/'TASK-1_old').samefile(target))
            update('TASK-1_new')
            self.assertFalse((folder/'TASK-1_old').is_symlink())
            (folder/'TASK-1_manual').write_text('keep')
            with self.assertRaises(FileExistsError):
                update('TASK-1_manual')
            update(None)
            self.assertEqual((folder/'TASK-1_manual').read_text(),'keep')
            self.assertTrue(target.is_dir())
            (root/'unsafe').symlink_to(target)
            with self.assertRaises(OSError):
                aliases.refresh(root,'unsafe',ws,{'TASK-1_unsafe':uid})
