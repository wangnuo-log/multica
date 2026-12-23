"""Networkless two-server meeting probe. The host controls only the row-lock gate."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import time

from meeting_session_probe import call, login, uid, SCHEDULE, MINUTES, DAY

PORTS = (9313, 9314)
GATE = Path("/gate")


def sync(label):
    (GATE / label).touch()
    for _ in range(400):
        if (GATE / (label + ".ok")).exists():
            return
        time.sleep(.05)
    raise TimeoutError(label)


def run(password):
    writers = [login("v", 3, password, port=p) for p in PORTS]
    readers = [login("o", 4, password, port=p) for p in PORTS]

    def write(i, path, data, statuses=(200,)):
        return call(writers[i], path, data, statuses, port=PORTS[i])

    days = (DAY, "2026-10-13", "2026-10-14")
    base = dict(id=uid(90), title="Initial", start="10:00", day=DAY, kind="team", location="A")
    write(0, SCHEDULE, dict(base, participants=[uid(4)]))
    write(1, MINUTES, dict(revision=1, minutes="Initial", tasks=uid(5)))

    def verify(schedule, minutes, revision):
        snapshots = []
        for i, port in enumerate(PORTS):
            for person in (writers[i], readers[i]):
                for day in days:
                    _, rows = call(person, "/api/meetings?day=" + day, port=port)
                    if day != schedule["day"]:
                        assert rows == []
                        continue
                    row, = rows
                    assert all(row[key] == value for key, value in schedule.items())
                    assert row["participants"] == ["Owner"] and row["minutes"] == minutes
                    assert [task["id"] for task in row["tasks"]] == [uid(5)]
                    if person is writers[i]:
                        assert row["revision"] == revision
                        snapshots.append(row)
                    else:
                        assert "revision" not in row
        assert snapshots[0] == snapshots[1]
        return snapshots[0]["revision"]

    old, before = base, "Initial"
    for step in (1, 2):
        rev = verify(old, before, step * 2)
        new = dict(base, day=days[step], title=f"Changed {step}", start=f"1{step}:15", location=f"B{step}")
        after = f"Notes {step}"
        paths = (SCHEDULE, MINUTES)

        def submit(kind, version):
            data = dict(new, revision=str(version)) if kind == 0 else dict(minutes=after, revision=version)
            return write(kind ^ (step - 1), paths[kind], data, (200, 409))

        sync(f"lock{step}")
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(submit, step - 1, rev)
            sync(f"first{step}")
            second = pool.submit(submit, 2 - step, rev)
            sync(f"both{step}")
            results = [first.result(), second.result()]
        assert sorted(status for status, _ in results) == [200, 409]
        winner = (step - 1) if results[0][0] == 200 else (2 - step)
        assert next(body for status, body in results if status == 200)["revision"] == rev + 1
        refreshed = verify(new if winner == 0 else old, after if winner else before, rev + 1)
        status, saved = submit(1 - winner, refreshed)
        assert status == 200 and saved["revision"] == rev + 2
        verify(new, after, rev + 2)
        print("PASS", rev, "winner", paths[winner], "200/409; refreshed retry", rev + 2,
              "both instances and participant agree")
        old, before = new, after


if __name__ == "__main__":
    if not __debug__ or not GATE.is_dir():
        sys.exit("Requires assertions and the isolated gate")
    run(sys.stdin.read().strip())
