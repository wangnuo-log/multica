import json
import unittest
from datetime import date
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import project_gantt
import project_schedule


def sample():
    key = str(uuid4())
    issues = [dict(id=str(uuid4()), project_id=key, title='</script><img src=x>', status=status,
                   start_date=start, due_date=due, status_name=status) for status, start, due in [
        ('started','2026-12-10','2026-12-21'), ('done','2026-12-10','2026-12-15'),
        ('todo',None,'2026-12-12'), ('blocked',None,None), ('canceled',None,None)]]
    return project_gantt.render({key: {'title':'Test <project>'}}, issues, '', '', date(2026,12,1),
                                {}, 'workspace', 'viewer', date(2026,12,17))


class GanttTests(unittest.TestCase):
    def test_projection(self):
        html = sample()
        self.assertNotIn('<img src=x>', html)
        data = json.loads(html.split('const config = ')[1].split(';\n')[0])
        row = data['projects'][0]
        self.assertEqual(len(row['tasks']), 4)
        self.assertEqual(len(row['points']), 2)
        self.assertEqual(row['milestones'][0][2], 'risk')
        self.assertEqual(row['unscheduled'][0][1], 'blocked')
        self.assertTrue(all(t[1]=='待分配' for t in row['tasks']))

    def test_visibility(self):
        uid = str(uuid4())
        issue = dict(id=uid, workspace_id='w', assignee_id='me', assignee_type='member',project_id=None)
        def get(_):
            return dict(issues=[issue,dict(issue,assignee_id='other'),dict(issue,workspace_id='other'),
                                dict(issue,project_id='hidden'),dict(issue,status='done')], total=5)
        self.assertEqual(project_schedule.load_issues(get,'w',{None:{}},user='me'),[issue])

if __name__ == '__main__':
    unittest.main()
