"""Collect the same styles as the Python dashboards, without any site data."""
import json
from pathlib import Path
import sys

scripts = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(scripts))

import invoice_dashboard as finance
import knowledge_dashboard as knowledge
import personal_calendar as calendar
import workbench

template = (scripts / "invoice_dashboard.py").read_text(encoding="utf-8")
invoice = template.split("<style>\n{{THEME}}", 1)[1].split("</style>", 1)[0]
print(json.dumps({
    "board": finance.DASHBOARD_THEME_CSS + invoice,
    "calendar": calendar.STYLE + calendar.TODO_STYLE + workbench.STYLE,
    "knowledge": finance.DASHBOARD_THEME_CSS + knowledge.FORM_CSS + knowledge.GRAPH_CSS
                 + knowledge.STAT_TABS_CSS + knowledge.H_BAR_CSS,
    "palette": finance.PALETTE,
}))
