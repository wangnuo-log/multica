from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import project_schedule as ps


def sample():
    issue = dict(id="test", title="长标题"*30, status="todo", due_date="2026-01-01",
                 description="## 验收标准\n- [x] 已完成\n- [ ] 未完成\n## 会议依据\n**会议** <script>\n## 补充\n" + "记录\n"*100)
    return ps.render_task(issue,"workspace",(),[(str(i),True) for i in range(50)],"",{},
                          snapshots={"PROGRESS.md":("交接测试", False), "MEMORY.md":("记忆测试",False)})


class PanelTests(unittest.TestCase):
    def test_layout(self):
        page = sample()
        for phrase in ["负责人</dt><dd>待确认", "待开始", "<small>1/2</small>", 'value="1" max="2"',
                       "<details><summary>会议依据", "</details><h4>补充", "交接测试", "记忆测试"]:
            self.assertIn(phrase,page)
        self.assertNotIn("<script>",page)
        self.assertEqual(page.count("优先级"),1)

    def test_done(self):
        page=ps.task_panel(dict(status="done",due_date="2026-01-01"),{},{},"")
        self.assertNotIn("已逾期",page)
        self.assertIn("暂无同步记录",page)
