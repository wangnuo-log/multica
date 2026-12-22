#!/bin/bash
# Local synthetic checks only. No account, live server or model required.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
export TZ=Asia/Shanghai
out=$(mktemp -d "${TMPDIR:-/tmp}/student-check.XXXXXXXX")
echo "隔离测试目录 $out"
test "$(grep -h '^struct StudentView:' ./*.swift | wc -l | tr -d ' ')" = 1
test "$(grep -h 'StudentView(desk:' ./*.swift | wc -l | tr -d ' ')" = 1
swiftc -D STUDENT_STATE_ONLY StudentTasks.swift tests/StudentTasksCheck.swift -o "$out/state"
"$out/state"
python3 tests/team_fixture.py
if [[ ${1:-} == --layout ]]; then
    bash tests/layout.sh "$out/layout"
fi
