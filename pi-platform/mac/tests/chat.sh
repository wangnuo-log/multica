#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(mktemp -d)
mkdir "$out/bin" "$out/project space"
cat > "$out/bin/codex" <<'FAKE'
#!/bin/bash
set -eu
[[ ${PWD##*/} == "project space" ]]
read -r question
if [[ $question == research ]]; then
  extra=$(/bin/cat)
  [[ $extra == *"• notes A.txt"* && $extra == *"Markdown"* && $extra == *"file body"* ]]
fi
id=12345678-1111-4444-8888-123456789012
if [[ $0 == */codex ]]; then
  args="exec --sandbox read-only --skip-git-repo-check --json"
  [[ $question == first || $question == research ]] || args+=" resume $id"
  [[ $question != research ]] || args+=" --model fixture"
  [[ $* == "$args -" ]]
else
  args="-p --output-format stream-json --verbose --tools Read,Glob,Grep --allowedTools Read,Glob,Grep --permission-mode dontAsk"
  [[ $question == first || $question == research ]] || args+=" --resume $id"
  [[ $question != research ]] || args+=" --model fixture"
  [[ $* == "$args" ]]
fi
case $question in
  wrong) id=22345678-1111-4444-8888-123456789012 ;;
  slow) exec /bin/sleep 10 ;;
  fail) exit 1 ;;
  empty) exit 0 ;;
esac
if [[ $0 == */codex ]]; then
  echo "{\"type\":\"thread.started\",\"thread_id\":\"$id\"}"
  echo "{\"type\":\"item.completed\",\"item\":{\"type\":\"agent_message\",\"text\":\"answer $question\"}}"
  echo '{"type":"turn.completed","usage":{"input_tokens":120,"output_tokens":45}}'
else
  echo "{\"type\":\"system\",\"subtype\":\"init\",\"session_id\":\"$id\"}"
  echo "{\"type\":\"result\",\"subtype\":\"success\",\"session_id\":\"$id\",\"is_error\":false,\"result\":\"answer $question\",\"usage\":{\"input_tokens\":120,\"output_tokens\":45}}"
fi
FAKE
chmod +x "$out/bin/codex"
cp "$out/bin/codex" "$out/bin/claude"
swiftc Library.swift Team.swift StudentTasks.swift LocalChat.swift Model.swift Personal.swift tests/ChatCheck.swift -o "$out/check"
"$out/check" "$out" seed
"$out/check" "$out" reopen
swiftc Library.swift Team.swift StudentTasks.swift LocalChat.swift Model.swift Personal.swift tests/PersonalCheck.swift -o "$out/personal-check"
"$out/personal-check" "$out/isolated"
