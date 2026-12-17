from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'skills/task-workspace/scripts')]
import aliases
import os
from unittest.mock import patch
from task_archive import archive_directory, identity, InvalidPath, list_entries


class FinderDirectories(unittest.TestCase):
    def test_safe_names(self):
        self.assertEqual(aliases.display_name('TEST-52','示例任务与评估'),'TEST-52_示例任务与评估')
        name = aliases.display_name('TEST-1','../外部:13800138000'+'长'*200)
        self.assertNotIn('/',name)
        self.assertNotIn('13800138000',name)
        self.assertLessEqual(len(name.encode()),220)

    @patch.dict(os.environ, PI_TASK_FINDER_FOLDER="sample")
    def test_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws, uid = str(uuid4()), str(uuid4())
            folder = root / 'sample'
            def update(name):
                aliases.prepare(root, 'sample', ws, uid, name)
            update('TASK-1_old')
            update('TASK-1_old')
            old = folder / 'TASK-1_old'
            self.assertFalse(old.is_symlink())
            inode = old.stat().st_ino
            (old / 'saved').write_text('keep')
            update('TASK-1_new')
            with archive_directory(root, ws, uid) as fd:
                self.assertEqual(os.fstat(fd).st_ino, inode)
                self.assertEqual(list_entries(fd), [('saved', False)])
            with self.assertRaises(FileNotFoundError):
                with archive_directory(root, str(uuid4()), uid, create=True):
                    self.fail()
            (folder / 'TASK-1_manual').mkdir()
            with self.assertRaises(FileExistsError):
                update('TASK-1_manual')
            aliases.retire(root, 'sample', ws, set())
            with self.assertRaises(FileNotFoundError):
                with archive_directory(root, ws, uid):
                    self.fail()
            update('TASK-1_back')
            self.assertEqual((folder / 'TASK-1_back/saved').read_text(), 'keep')
            self.assertFalse((root / ws).exists())
            (folder / 'TASK-1_manual' / identity(ws, uid)).mkdir()
            with self.assertRaises(InvalidPath):
                update('TASK-1_back')

    @patch.dict(os.environ, PI_TASK_FINDER_FOLDER=".")
    def test_project_mount(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, uid = str(uuid4()), str(uuid4())
            aliases.prepare(tmp, ".", ws, uid, "TEST-1_first")
            aliases.prepare(tmp, ".", ws, uid, "TEST-1_last")
            task = Path(tmp) / "TEST-1_last"
            self.assertEqual(list(Path(tmp).iterdir()), [task])
            self.assertFalse(task.is_symlink())
            with archive_directory(tmp, ws, uid) as fd:
                self.assertEqual(os.fstat(fd).st_ino, task.stat().st_ino)
            for name in (".", ".."):
                with self.assertRaises(InvalidPath):
                    with archive_directory(tmp, ws, uid, (name,)):
                        self.fail()
            with self.assertRaises(InvalidPath):
                aliases.prepare(tmp, "..", ws, uid, "TEST-1_bad")

    def test_no_follow_or_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws, uid = str(uuid4()), str(uuid4())
            (root / 'unsafe').symlink_to(root)
            with self.assertRaises(OSError):
                aliases.prepare(root, 'unsafe', ws, uid, 'TASK-1_test')
            (root / ws / uid).mkdir(parents=True)
            with self.assertRaises(FileExistsError):
                aliases.prepare(root, 'sample', ws, uid, 'TASK-1_test')
