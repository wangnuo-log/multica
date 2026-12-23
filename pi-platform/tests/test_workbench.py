import unittest
from datetime import date

from test_project_gantt import sample
import personal_calendar
import workbench


class WorkbenchTests(unittest.TestCase):
    def test_tabs_and_action_placement(self):
        todo = personal_calendar.render(date(2026, 12, 17), [], [], 'workspace', user='viewer')
        gantt = sample()
        for page, active in ((todo, 'calendar'), (gantt, 'projects')):
            self.assertEqual(page.count('class="wb-tabs"'), 1)
            self.assertIn('data-tab="%s" aria-current="page"' % active, page)
            self.assertIn('href="/docs/projects"', page)
            self.assertIn('href="/docs/calendar"', page)
            self.assertIn(workbench.preference_key('workspace', 'viewer'), page)
            self.assertIn(workbench.STYLE, page)
        self.assertIn('data-open-meeting', todo)
        self.assertNotIn('data-open-meeting', gantt)
        self.assertIn('仅看我的任务', gantt)
        self.assertNotIn('href="/docs/results"', gantt)
        self.assertNotIn('/calendar/overview', todo + gantt)
        self.assertIn('/${slug}/files?project=${p.id}', gantt)

    def test_preferences_are_scoped(self):
        key = workbench.preference_key
        self.assertNotEqual(key('w', 'u'), key('w', 'v'))
        self.assertNotEqual(key('w', 'u'), key('x', 'u'))
