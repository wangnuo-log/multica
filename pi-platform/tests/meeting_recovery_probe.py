"""Manual direct routing during one graceful restart in an isolated fixture."""
from pathlib import Path
import sys
import time

from meeting_session_probe import DAY, MINUTES, SCHEDULE, call, login, uid

PRIMARY, OTHER = 9313, 9314
MOVED = "2026-10-13"


def gate(event):
    root = Path("/gate")
    (root / event).touch()
    for _ in range(900):
        if (root / (event + ".ok")).is_file():
            return
        time.sleep(.1)
    raise TimeoutError(event)


def run(password):
    # Retain both original login sessions across the switch and restart.
    writer = login("v", 3, password, port=PRIMARY)
    guest = login("o", 4, password, port=OTHER)
    initial = dict(id=uid(90), title="Initial", day=DAY, start="10:15", kind="team", location="A")
    moved = dict(initial, day=MOVED, title="Rescheduled", start="12:30", location="B")

    def snapshot(ports, schedule, minutes, revision):
        rows = []
        for port in ports:
            for headers in (writer, guest):
                for day in (DAY, MOVED):
                    _, data = call(headers, "/api/meetings?day=" + day, port=port)
                    if day != schedule["day"]:
                        assert data == []
                        continue
                    row, = data
                    assert all(row[k] == value for k, value in schedule.items())
                    assert row["participants"] == ["Owner"] and row["minutes"] == minutes
                    assert [task["id"] for task in row["tasks"]] == [uid(5)]
                    if headers is writer:
                        assert row["revision"] == revision
                        rows.append(row)
                    else:
                        assert "revision" not in row
        assert all(row == rows[0] for row in rows)
        return rows[0]

    call(writer, SCHEDULE, dict(initial, participants=[uid(4)]), port=PRIMARY)
    call(writer, MINUTES, dict(revision=1, minutes="Before", tasks=uid(5)), port=PRIMARY)
    both = (PRIMARY, OTHER)
    old = snapshot(both, initial, "Before", 2)
    gate("stop")
    try:
        call(writer, "/api/meetings?day=" + DAY, port=PRIMARY)
    except ConnectionRefusedError:
        print("9313 refused after shutdown")
    else:
        raise AssertionError("9313 still reachable")

    assert snapshot([OTHER], initial, "Before", 2) == old
    _, response = call(writer, SCHEDULE, dict(moved, revision=str(old["revision"])), port=OTHER)
    assert response["revision"] == 3
    saved = snapshot([OTHER], moved, "Before", 3)
    print("9314 direct schedule save 200 with original 9313 login, revision 3")
    gate("restart")
    assert snapshot(both, moved, "Before", 3) == saved
    draft = dict(revision=old["revision"], minutes="Recovered")
    call(writer, MINUTES, draft, (409,), port=PRIMARY)
    current = snapshot(both, moved, "Before", 3)
    assert current == saved
    _, response = call(writer, MINUTES, dict(draft, revision=current["revision"]), port=PRIMARY)
    assert response["revision"] == 4
    snapshot(both, moved, "Recovered", 4)
    print("PASS restarted 9313 stale notes 409, refreshed save 200, revision 4 on both nodes")


if __name__ == "__main__":
    if not __debug__ or not Path("/gate").is_dir():
        sys.exit("Requires assertions and an isolated gate")
    run(sys.stdin.read().strip())
