from pathlib import Path
import sys
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import task_detail


class DrawerTests(unittest.TestCase):
    def test_formatting(self):
        html = task_detail.markdown("## 验收标准\n- [x] **报告**\n- [ ] 未完成\n## 会议\n<img src=x>\n[危险](javascript:alert)")
        self.assertIn("1/2", html)
        self.assertIn("<strong>报告</strong>", html)
        self.assertNotIn("<img", html)
        self.assertNotIn("href=", html)
        self.assertEqual(task_detail.workflow({"status": "todo"}), "待开始")
        self.assertEqual(task_detail.workflow({"status_name": "已发表"}), "已发表")

    def test_issue_scope(self):
        uid, aid = str(uuid4()), str(uuid4())
        issue = dict(id=uid, workspace_id="w", attachments=[
            dict(id=aid, issue_id=uid, workspace_id="w", filename="稿件.pdf"),
            dict(id=str(uuid4()), issue_id=uid, workspace_id="other", filename="隐私")])
        comments = [dict(issue_id="other", content="隐私"), dict(issue_id=uid, content="反馈")]
        data = task_detail.panels(issue, comments, {}, "workspace", [], [], "")
        self.assertIn("反馈", data['activity'])
        self.assertIn(aid+"/preview", data['files'])
        self.assertNotIn("隐私", str(data))
