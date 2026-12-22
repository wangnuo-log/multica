#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(mktemp -d)
mkdir -p "$out/.codex/sessions" "$out/.claude/projects" "$out/.local/share/opencode"
mkdir -p "$out/.config/opencode" "$out/.claude"
echo '{"provider":{"sample":{"models":{"qa":{}}}}}' > "$out/.config/opencode/opencode.jsonc"
echo '{"model":"test-model"}' > "$out/.claude/settings.json"
sid=12345678-1111-4444-8888-123456789012
cat > "$out/.codex/sessions/log.jsonl" <<JSON
{"type":"session_meta","payload":{"id":"$sid","cwd":"$out"}}
{"type":"event_msg","payload":{"type":"user_message","message":"修复测试"}}
{"type":"event_msg","payload":{"type":"agent_message","message":"- [ ] Verify"}}
{"type":"response_item","payload":{"type":"function_call_output","output":"never copy tools"}}
JSON
cat > "$out/.claude/projects/log.jsonl" <<JSON
{"type":"user","sessionId":"$sid","cwd":"$out","message":{"content":"修复测试"}}
{"type":"assistant","sessionId":"$sid","message":{"content":[{"type":"text","text":"- [ ] Verify"},{"type":"thinking","text":"not text"}]}}
JSON
sqlite3 "$out/.local/share/opencode/opencode.db" <<SQL
CREATE TABLE session(id,directory,time_updated,parent_id);
CREATE TABLE message(id,session_id,time_created,data);
CREATE TABLE part(message_id,session_id,time_created,data,id);
INSERT INTO session VALUES('ses_abc','$out',1000,NULL);
INSERT INTO message VALUES('a','ses_abc',1,'{"role":"user"}'),('b','ses_abc',2,'{"role":"assistant"}');
INSERT INTO part VALUES('a','ses_abc',1,'{"type":"text","text":"修复测试"}','1'),('b','ses_abc',2,'{"type":"text","text":"- [ ] Verify"}','2');
SQL
cat > "$out/opencode" <<'FAKE'
#!/bin/bash
set -eu
[[ $* == "run --format json --agent plan --session ses_abc" ]]
read -r input
[[ $input == resume ]]
echo '{"type":"text","sessionID":"ses_abc","part":{"text":"finished"}}'
echo '{"type":"step_finish","sessionID":"ses_abc","part":{"reason":"stop","tokens":{"input":14,"output":8}}}'
FAKE
chmod +x "$out/opencode"
swiftc Library.swift Team.swift StudentTasks.swift LocalChat.swift History.swift Schedule.swift Model.swift Personal.swift tests/HistoryCheck.swift -o "$out/test"
"$out/test" "$out"
