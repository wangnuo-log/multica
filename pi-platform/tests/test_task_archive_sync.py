from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from task_archive import UPLOAD_DIRECTORY, archive_directory, archived_uploads
from task_archive_sync import Multica, PlanningEnrollment, sync_once


class FixtureAPI:
    def __init__(self):
        self.issues = {}
        self.files = {}
        self.lookups = []
        self.details = []
        self.downloads = []
        self.property_writes = []

    def planning_tasks(self, project, agents):
        # Return all rows to exercise the local scope check as well.
        return self.issues.values()

    def project_task(self, project, task_id):
        self.lookups.append((project, task_id))
        issue = self.issues.get(task_id)
        return issue if issue and issue.get("project_id") == project else None

    def issue(self, task_id):
        self.details.append(task_id)
        if task_id not in self.issues:
            raise HTTPError("", 404, "hidden", None, None)
        return self.issues[task_id]

    def attachment(self, aid):
        self.downloads.append(aid)
        return BytesIO(self.files[aid])

    def property(self, task, prop, value):
        self.property_writes.append((task, prop, value))
        properties = self.issues[task]["properties"]
        if value:
            properties[prop] = value
        else:
            properties.pop(prop, None)


class SyncTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.workspace, self.project, self.prop = (str(uuid4()) for _ in range(3))
        self.api = FixtureAPI()

    def add(self, *, project=None):
        task, item = (str(uuid4()) for _ in range(2))
        with archive_directory(self.root, self.workspace, task, create=True):
            pass
        data = task.encode()
        self.api.files[item] = data
        self.api.issues[task] = {
            "id": task, "workspace_id": self.workspace, "project_id": project or self.project,
            "properties": {self.prop: "https://workbench.example.test/docs/projects/task?issue=" + task},
            "title": "同名任务",
            "attachments": [{"id": item, "issue_id": task, "workspace_id": self.workspace,
                             "filename": "同名.txt", "size_bytes": len(data)}],
        }
        path = self.root / self.workspace / task / UPLOAD_DIRECTORY / item / "同名.txt"
        return task, item, path

    def sync(self):
        return sync_once(self.api, self.root, self.workspace, {self.project}, self.prop)

    def test_same_project_and_same_name_keep_distinct_bytes_and_retry_is_idempotent(self):
        a, b = self.add(), self.add()
        self.assertEqual(self.sync(), {"copied": 2, "errors": 0})
        self.assertEqual(self.sync(), {"copied": 0, "errors": 0})
        self.assertCountEqual(self.api.downloads, [a[1], b[1]])
        self.assertNotEqual(a[2].read_bytes(), b[2].read_bytes())
        for task, item, path in (a, b):
            self.assertEqual(path.read_bytes(), self.api.files[item])
            with archive_directory(self.root, self.workspace, task) as fd:
                self.assertEqual(archived_uploads(fd), [("同名.txt", (UPLOAD_DIRECTORY, item, "同名.txt"))])

    def test_short_download_is_invisible_and_retried(self):
        _, item, path = self.add()
        content = self.api.files[item]
        self.api.files[item] = content[:-1]
        self.assertEqual(self.sync(), {"copied": 0, "errors": 1})
        self.assertFalse(path.exists())
        self.assertEqual(list(path.parents[1].iterdir()), [])
        self.api.files[item] = content
        self.assertEqual(self.sync(), {"copied": 1, "errors": 0})
        self.assertEqual(path.read_bytes(), content)

    def test_unapproved_project_hidden_issue_and_foreign_attachment_are_ignored(self):
        private = self.add(project=str(uuid4()))
        hidden = self.add()
        del self.api.issues[hidden[0]]
        foreign = self.add()
        self.api.issues[foreign[0]]["attachments"][0]["issue_id"] = hidden[0]
        self.assertEqual(self.sync(), {"copied": 0, "errors": 0})
        self.assertEqual(self.api.details, [foreign[0]])
        self.assertEqual(self.api.downloads, [])
        self.assertFalse(any(record[2].exists() for record in (private, hidden, foreign)))

    def test_missing_or_mismatched_project_mapping_prevents_detail_requests(self):
        task, _, path = self.add()
        issue = self.api.issues[task]
        for corrupt in (None, {**issue, "id": str(uuid4())}, {**issue, "workspace_id": str(uuid4())},
                        {**issue, "project_id": None}, {**issue, "project_id": str(uuid4())}):
            with self.subTest(mapping=corrupt), patch.object(self.api, "project_task", return_value=corrupt):
                self.assertEqual(self.sync(), {"copied": 0, "errors": 0})
        self.assertEqual(self.api.details, [])
        self.assertEqual(self.api.downloads, [])
        self.assertEqual(self.api.property_writes, [])
        self.assertFalse(path.exists())

    def test_project_lookup_failure_has_no_unfiltered_fallback_and_retries(self):
        task, _, path = self.add()
        with patch.object(self.api, "project_task", side_effect=OSError):
            self.assertEqual(self.sync(), {"copied": 0, "errors": 1})
        self.assertEqual(self.api.details, [])
        self.assertFalse(path.exists())
        self.assertEqual(self.sync(), {"copied": 1, "errors": 0})
        self.assertEqual(self.api.details, [task])

    def test_whitelist_missing_or_not_unique_is_rejected_before_api_calls(self):
        self.add()
        for projects in (set(), {self.project, str(uuid4())}, {"invalid"}):
            with self.subTest(projects=projects), self.assertRaises(ValueError):
                sync_once(self.api, self.root, self.workspace, projects, self.prop)
        self.assertEqual(self.api.lookups, [])
        self.assertEqual(self.api.details, [])

    def test_project_change_before_download_discards_the_operation(self):
        task, _, path = self.add()
        mapping = self.api.issues[task].copy()
        with patch.object(self.api, "project_task", side_effect=[mapping, mapping, None]):
            self.assertEqual(self.sync(), {"copied": 0, "errors": 0})
        self.assertEqual(self.api.downloads, [])
        self.assertFalse(path.exists())

    def test_project_change_during_download_discards_the_staging_file(self):
        task, item, path = self.add()
        mapping = self.api.issues[task].copy()
        with patch.object(self.api, "project_task", side_effect=[mapping, mapping, mapping, None]):
            self.assertEqual(self.sync(), {"copied": 0, "errors": 0})
        self.assertEqual(self.api.downloads, [item])
        self.assertFalse(path.exists())
        self.assertEqual(list(path.parents[1].iterdir()), [])

    def test_scope_loss_before_enrollment_property_write(self):
        task, _, path = self.add()
        agent, marker = (str(uuid4()) for _ in range(2))
        issue = self.api.issues[task]
        issue.update(creator_type="agent", creator_id=agent, properties={})
        enrollment = PlanningEnrollment(frozenset({agent}), "https://workbench.example.test", marker)
        with patch.object(self.api, "project_task", side_effect=[issue, issue, None]):
            result = sync_once(self.api, self.root, self.workspace, {self.project}, self.prop, enrollment)
        self.assertEqual(result, {"copied": 0, "errors": 0})
        self.assertEqual(self.api.property_writes, [])
        self.assertFalse(path.exists())

    def test_server_lookup_uses_both_scope_filters_and_rejects_ambiguous_rows(self):
        task, _, _ = self.add()
        row = self.api.issues[task]
        api = Multica("http://workbench.example.test", self.workspace, "fixture")
        with patch.object(api, "get", return_value={"issues": [row], "total": 1}) as fetch:
            self.assertEqual(api.project_task(self.project, task), row)
        url = urlsplit(fetch.call_args.args[0])
        self.assertEqual(url.path, "/api/issues")
        self.assertEqual(parse_qs(url.query), {"project_id": [self.project], "ids": [task], "limit": ["2"]})
        with patch.object(api, "get", return_value={"issues": [row], "total": 2}):
            self.assertIsNone(api.project_task(self.project, task))

    def test_enrolls_only_native_tasks_of_allowed_agent_and_reconciles_each_missing_field(self):
        approved, _, path = self.add()
        other, _, other_path = self.add()
        private, _, private_path = self.add(project=str(uuid4()))
        agent, marker = (str(uuid4()) for _ in range(2))
        for task, creator in ((approved, agent), (other, str(uuid4())), (private, agent)):
            issue = self.api.issues[task]
            issue.update(creator_type="agent", creator_id=creator, properties={},
                         start_date="2026-12-10", assignee_id=str(uuid4()), priority="none")
            (self.root / self.workspace / task).rmdir()
        enrollment = PlanningEnrollment(frozenset({agent}), "https://workbench.example.test", marker)

        def sync():
            return sync_once(self.api, self.root, self.workspace, {self.project}, self.prop, enrollment)

        self.assertEqual(sync(), {"copied": 1, "errors": 0})
        self.assertTrue(path.is_file())
        self.assertFalse(other_path.exists())
        self.assertFalse(private_path.exists())
        properties = self.api.issues[approved]["properties"]
        self.assertEqual(properties[marker], "待确认 · 截止日、优先级")
        self.assertTrue(properties[self.prop].endswith("?issue=" + approved))
        self.assertEqual(sync(), {"copied": 0, "errors": 0})
        self.assertEqual(len(self.api.property_writes), 2)
        self.api.issues[approved]["due_date"] = "2026-12-12"
        sync()
        self.assertEqual(properties[marker], "待确认 · 优先级")
        self.api.issues[approved]["priority"] = "high"
        sync()
        self.assertNotIn(marker, properties)
        self.assertTrue(path.is_file())


if __name__ == "__main__":
    unittest.main()
