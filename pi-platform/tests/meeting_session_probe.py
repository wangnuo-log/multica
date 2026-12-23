"""Two-phase, synthetic-only meeting write probe for a networkless Go server."""
import concurrent.futures
import http.client
import http.cookies
import json
import sys
import threading
from uuid import UUID


def uid(n):
    return str(UUID(int=n))


DAY = "2026-10-12"
SCHEDULE = "/api/meetings/schedule"
MINUTES = "/api/meetings/" + uid(90) + "/minutes"
DAY_URL = "/api/meetings?day=" + DAY


def call(headers, path, data=None, expected=(200,), *, port=9313):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    method = "GET" if data is None else "PATCH" if path == MINUTES else "POST"
    try:
        conn.request(method, path, None if data is None else json.dumps(data), headers)
        response = conn.getresponse()
        body = response.read()
        assert response.status in expected, (method, path, response.status)
        if path == "/auth/password":
            jar = http.cookies.SimpleCookie()
            for key, value in response.getheaders():
                if key.lower() == "set-cookie":
                    jar.load(value)
            return jar
        assert "no-store" in response.getheader("Cache-Control", "")
        return response.status, json.loads(body) if response.status == 200 else None
    finally:
        conn.close()


def login(name, user, password, *, port=9313):
    headers = {"Content-Type": "application/json"}
    jar = call(headers, "/auth/password", {"email": name + "@example.invalid", "password": password}, port=port)
    headers.update({"Cookie": "; ".join(k + "=" + v.value for k, v in jar.items()),
                    "X-CSRF-Token": jar["multica_csrf"].value,
                    "X-Workspace-ID": uid(1), "X-Calendar-Member": uid(user)})
    return headers


def concurrent_edits(writer, participant):
    schedule = dict(id=uid(90), day=DAY, start="10:00", title="Synthetic",
                    kind="team", participants=[uid(4)])
    assert call(writer, SCHEDULE, schedule)[1]["revision"] == 1
    link = dict(revision=1, minutes="First", tasks=uid(5))
    call(participant, MINUTES, link, (409,))
    assert call(writer, MINUTES, link)[1]["revision"] == 2
    barrier = threading.Barrier(2, timeout=5)

    def save(note):
        barrier.wait()
        return call(writer, MINUTES, dict(revision=2, minutes=note), (200, 409))[0]

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        results = list(pool.map(save, ("A", "B")))
    assert sorted(results) == [200, 409]
    winner = ("A", "B")[results.index(200)]
    for headers in (writer, participant):
        row, = call(headers, DAY_URL)[1]
        assert row["minutes"] == winner and row["tasks"][0]["id"] == uid(5)
        if headers is writer:
            assert row["revision"] == 3
        else:
            assert "revision" not in row
    print("PASS participant denied, concurrent updates 200/409, both sessions read winner")


def hidden_link(writer, participant):
    row, = call(writer, DAY_URL)[1]
    assert row["can_change_tasks"] is False and row["tasks"] == []
    call(writer, MINUTES, dict(revision=3, minutes="Rejected", tasks=""), (409,))
    assert call(writer, DAY_URL)[1] == [row]
    assert call(writer, MINUTES, dict(revision=3, minutes="Updated"))[1]["revision"] == 4
    for headers in (writer, participant):
        row, = call(headers, DAY_URL)[1]
        assert row["tasks"] == [] and row["minutes"] == "Updated"
    print("PASS hidden link removal denied atomically, notes editable, both views filtered")


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["concurrent"], ["hidden"]):
        sys.exit("Run with assertions and a synthetic fixture phase")
    password = sys.stdin.read().strip()
    run = concurrent_edits if sys.argv[1] == "concurrent" else hidden_link
    run(login("v", 3, password), login("o", 4, password))
