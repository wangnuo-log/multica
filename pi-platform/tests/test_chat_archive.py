import datetime as dt
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import chat_archive as chat
import chat_archive_sync as worker
from chat_archive_migrate import migrate
from task_archive import identity


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.w, self.u, self.sid, self.p, self.i = [str(uuid4()) for _ in range(5)]
        self.root = self.base / 'private'
        self.tasks = self.base / 'tasks'
        self.src = self.root / 'person' / 'chat'
        self.src.mkdir(parents=True)
        self.issue = self.tasks / 'example'
        (self.issue / identity(self.w, self.i)).mkdir(parents=True)
        env = patch.dict(os.environ, PI_TASK_FINDER_FOLDER='.')
        env.start()
        self.addCleanup(env.stop)
        self.index = {'files': {}, 'path': ['person', 'chat']}
        self.save('report.txt', b'report')
        self.save('private.txt', b'private')

    def save(self, name, data):
        with chat.folder(self.src) as fd:
            worker.save(fd, self.index['files'], (name,), io.BytesIO(data))

    def copy(self, selected=None, check=lambda: None):
        with chat.folder(self.root) as root:
            return chat.share(root, self.index, selected or self.selection(), self.tasks,
                              self.w, self.i, self.sid, check)

    def selection(self):
        return {'report.txt': self.index['files']['report.txt']['sha']}

    def row(self, user, sid):
        when = dt.datetime(2026, 12, 1, 18, tzinfo=dt.timezone.utc)
        return (sid, user, when, 'title', 'member', 'Agent', None)

    def test_readable_names_and_reserved_paths(self):
        with chat.folder(self.root) as root:
            rows = [self.row(self.u, str(uuid4())) for _ in range(3)]
            rows.append(self.row(str(uuid4()), str(uuid4())))
            paths = []
            for row in rows:
                key = chat.index_key(self.w, row[1], row[0])
                path = worker.locate(root, self.w, row, key, {})
                paths.append(path)
                idx = chat.read_index(root, key)
                self.assertEqual(worker.locate(root, self.w, row, key, idx), path)
                chat.verify_path(root, key, idx)
            name = '2026-12-02_Agent_title'
            self.assertEqual(paths, [['member', name + suffix] for suffix in ('', '_02', '_03')]
                             + [['member_02', name]])
            with self.assertRaises(PermissionError):
                chat.verify_path(root, key, {'path': paths[0]})
            self.assertTrue((self.root / 'person' / 'chat' / 'private.txt').exists())

    def test_migrate_retains_original_and_task_copy_identity(self):
        row = self.row(self.u, self.sid)
        key = chat.index_key(self.w, self.u, self.sid)
        legacy = ['member-' + self.u, 'old-' + self.sid]
        (self.root / 'person').rename(self.root / legacy[0])
        (self.root / legacy[0] / 'chat').rename(self.root.joinpath(*legacy))
        self.index['path'] = legacy
        with chat.folder(self.root) as root:
            chat.write_index(root, key, self.index)
        self.assertEqual(self.copy(), 1)
        target = self.base / 'migrated'
        self.assertEqual(migrate(self.root, target, self.w, [row]), (1, 1))
        with self.assertRaises(FileExistsError):
            migrate(self.root, target, self.w, [row])
        self.assertEqual((self.root.joinpath(*legacy) / 'report.txt').read_bytes(), b'report')
        self.root = target
        with chat.folder(target) as root:
            self.index = chat.read_index(root, key)
            self.assertEqual(worker.locate(root, self.w, row, key, self.index),
                             ['member', '2026-12-02_Agent_title'])
        self.assertEqual(self.copy(), 0)
        self.assertEqual(self.copy({'private.txt': self.index['files']['private.txt']['sha']}), 1)

    def test_existing_unmanaged_folder_is_never_adopted(self):
        name = 'member'
        (self.root / name).mkdir()
        (self.root / name / 'existing').write_bytes(b'untouched')
        with chat.folder(self.root) as root:
            key = chat.index_key(self.w, self.u, self.sid)
            path = worker.locate(root, self.w, self.row(self.u, self.sid), key, {})
            self.assertEqual(path[0], 'member_02')
        self.assertEqual((self.root / name / 'existing').read_bytes(), b'untouched')

    def test_select_repeat_then_whole_and_update(self):
        self.assertFalse(list(self.tasks.rglob('*.txt')))
        self.assertEqual(self.copy(), 1)
        self.assertEqual(self.copy(), 0)
        self.assertEqual([f.read_bytes() for f in self.tasks.rglob('*.txt')], [b'report'])
        self.assertEqual((self.src / 'report.txt').read_bytes(), b'report')
        selected = self.selection()
        self.save('report.txt', b'new edition')
        with self.assertRaises(ValueError):
            self.copy(selected)
        self.assertEqual(len(list(self.tasks.rglob('*.txt'))), 1)
        self.assertEqual(self.copy({k: v['sha'] for k, v in self.index['files'].items()}), 2)
        self.assertEqual(len(list(self.tasks.rglob('*.txt'))), 3)

    def test_permission_withdrawn_before_publish(self):
        calls = []

        def check():
            if calls:
                raise PermissionError
            calls.append(1)

        with self.assertRaises(PermissionError):
            self.copy(check=check)
        self.assertFalse(list(self.tasks.rglob('*.txt')))
        self.assertFalse(list(self.tasks.rglob('.partial-*')))

    def test_reject_other_user_project_and_unknown_files(self):
        row = dict(workspace_id=self.w, creator_id=self.u, id=self.sid)
        with self.assertRaises(PermissionError):
            chat.authorize(lambda _: row, self.w, str(uuid4()), self.sid)
        with self.assertRaises(PermissionError):
            chat.target(lambda _: dict(row, id=self.i, project_id=str(uuid4())), self.w, self.p, self.i)
        with self.assertRaises(ValueError):
            self.copy({'../private.txt': 'bogus'})

    def test_link_and_modified_content(self):
        file = self.src / 'report.txt'
        file.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.copy()
        file.unlink()
        file.symlink_to(self.src / 'private.txt')
        with self.assertRaises(OSError):
            self.copy()
        self.assertFalse(list(self.tasks.rglob('*.txt')))

    def test_long_names_preserve_extension_and_distinguish_same_prefix(self):
        names = [worker.filename('文' * 55 + n + '.pptx') for n in ('1', '2')]
        self.assertEqual(len(set(names)), 2)
        self.assertTrue(all(n.endswith('.pptx') for n in names))

    def test_work_directory_excludes_links_and_runtime_metadata(self):
        work = self.base / 'work'
        work.mkdir()
        (work / '.env').write_text('blocked')
        (work / 'safe.csv').write_text('sample')
        (work / 'foreign').symlink_to(self.src / 'private.txt')
        os.link(self.src / 'report.txt', work / 'hardlink')
        files = {}
        with chat.folder(work) as src, chat.folder(self.src) as dst:
            worker.walk(src, dst, files)
        self.assertEqual(list(files), ['工作文件/safe.csv'])
        self.assertNotIn('13800138000', chat.redact('电话13800138000'))
        self.assertNotIn('example-secret', chat.redact('token=example-secret'))


@unittest.skipUnless(os.getenv('CHAT_TEST_DSN'), 'requires isolated PostgreSQL')
class SyncTest(unittest.TestCase):
    def test_new_session_history_and_restart(self):
        import psycopg
        with psycopg.connect(os.environ['CHAT_TEST_DSN']) as db, tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db.execute("""
              CREATE TEMP TABLE "user"(id uuid,name text);
              CREATE TEMP TABLE member(workspace_id uuid,user_id uuid);
              CREATE TEMP TABLE agent(id uuid,name text);
              CREATE TEMP TABLE chat_session(id uuid,workspace_id uuid,creator_id uuid,agent_id uuid,
                created_at timestamptz,title text,work_dir text,is_agent_intro bool DEFAULT false,
                explicitly_created_at timestamptz DEFAULT now());
              CREATE TEMP TABLE channel_chat_session_binding(chat_session_id uuid);
              CREATE TEMP TABLE lark_chat_session_binding(chat_session_id uuid);
              CREATE TEMP TABLE chat_message(id uuid,chat_session_id uuid,created_at timestamptz,
                message_kind text,role text,content text);
              CREATE TEMP TABLE attachment(id uuid,filename text,url text,size_bytes int,uploader_type text,
                workspace_id uuid,chat_session_id uuid,chat_message_id uuid);
              CREATE TEMP TABLE agent_task_queue(id uuid,chat_session_id uuid,work_dir text)
            """)
            ws, uid, agent, old, sid, task, msg, aid = [uuid4() for _ in range(8)]
            db.execute('INSERT INTO "user" VALUES (%s,\'Example\')', (uid,))
            db.execute("INSERT INTO member VALUES (%s,%s)", (ws, uid))
            db.execute("INSERT INTO agent VALUES (%s,'Demo')", (agent,))
            path = f'workspace-{str(ws)[-12:]}/task-{str(task)[-12:]}'
            work = base / path / 'workdir'
            work.mkdir(parents=True)
            (work.parent / '.task_owner').write_text(json.dumps(dict(task_id=str(task), workspace_id=str(ws))))
            (work / 'notes.txt').write_text('notes')
            runtime = '/runtime/' + path + '/workdir'
            db.execute("INSERT INTO agent_task_queue VALUES (%s,%s,%s)", (task, sid, runtime))
            db.execute("""INSERT INTO chat_session VALUES
                       (%s,%s,%s,%s,now()-interval '1 day','Old',NULL),
                       (%s,%s,%s,%s,now(),'Demo',%s)""", (old, ws, uid, agent, sid, ws, uid, agent, runtime))
            db.execute("INSERT INTO chat_message VALUES (%s,%s,now(),'message','user','hello')", (msg, sid))
            file = base / 'workspaces' / str(ws) / (str(aid) + '.txt')
            file.parent.mkdir(parents=True)
            file.write_bytes(b'demo')
            db.execute("INSERT INTO attachment VALUES (%s,'file.txt',%s,4,'agent',%s,%s,%s)",
                       (aid, '/uploads/' + str(file.relative_to(base)), ws, sid, msg))
            oldkey = chat.index_key(ws, uid, old)
            newkey = chat.index_key(ws, uid, sid)
            with patch.dict(os.environ, PI_CHAT_RUNTIME_PATH='/runtime', PI_CHAT_WORK_ROOT=tmp,
                            PI_CHAT_UPLOAD_ROOT=tmp), chat.folder(base) as root:
                worker.sync(db, root, ws)
                self.assertIsNone(chat.read_index(root, oldkey))
                index = chat.read_index(root, newkey)
                self.assertEqual(index['warnings'], [])
                self.assertEqual(len(index['files']), 3)
                self.assertIn('工作文件/notes.txt', index['files'])
                chat.write_index(root, oldkey, {})
                (work.parent / '.task_owner').write_text(str(uuid4()))
                (work / 'other.txt').write_text('other session')
                worker.sync(db, root, ws)
                self.assertTrue(chat.read_index(root, oldkey)['warnings'])
                current = chat.read_index(root, newkey)
                self.assertTrue(current['warnings'])
                self.assertEqual(current['files'], index['files'])
