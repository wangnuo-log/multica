# Multica PI on Intel Macs

Version 2.5.4 starts in the native SwiftUI personal workspace (macOS 13+).
The local library and chat history open without Docker, a Multica login or
a network. Online model calls still require a configured provider.
The optional PI_WEB_DESK=1 build retains the bundled React workspace and
read-only team preview. Use its native tools window for local chat.

## Project analysis

Open 项目, create or open a project, choose a trusted folder and use 新建分析.
Each new analysis captures the project ID and current directory. Changing
the folder only affects future chats. The project shows its threads and tasks. Use 来源对话 to reopen the corresponding conversation.
Existing standalone chats stay independent.

The chat sidebar groups threads by project and working folder. Search by
name or path. Rename a conversation or set a provider model ID below the
input. IDs are remembered per engine and passed via --model. Availability
depends on the provider account and CLI. Choose 工具默认 for the CLI default.

添加文件 accepts up to eight nonempty UTF-8 files inside the working folder
(64 KiB combined). Select a chip to inspect its contents or remove it with
the cross. The app checks paths and compares contents again before launch.
It submits the relative names and full text on stdin. The CLI may retain
them in its session and may read other files in the directory. Removing
a chip only affects an unsent request. The app saves reference names and
model IDs in the history.
Activity labels reflect observed CLI events, not estimated percentages.

提取待办 proposes unchecked Markdown items from completed replies. Review and
confirm before adding tasks. 会话笔记 is local to the conversation. The native
workspace no longer exposes reimbursement or result records. Existing rows
stay in SQLite. Summary routines now write directly to their run history.

## Import and change tools

Open 导入本地会话 in the chat sidebar. Discovery scans JSONL headers under
~/.codex/sessions and ~/.claude/projects, and opens the session index in
~/.local/share/opencode/opencode.db read-only. Choose an alternate directory
or OpenCode database if needed. The client reads local text to count turns and
replies. Results show the total found, current matches and importable count.
Sessions without a readable question are disabled. Click a row for the reason.
Search by title, project name or folder and filter
by tool or modification date. Click for a local excerpt, check the sessions
to import and optionally assign a project. Automatic project matching uses
the working directory. Sessions without a match remain independent.

Codex completed items, legacy events and fallback response messages, Claude user and assistant text, and OpenCode text
parts are supported. The importer skips tool blocks, does not fetch remote
files and limits each JSONL file to 128 MiB. Only import trusted sources.
Local text may contain private material. The importer does not upload it.
Repeat the import to append new turns. The merge uses tool and session ID,
then exact question text and its occurrence number. It fills blank answers
and keeps existing nonempty answers and links. It does not mirror edits,
deletions or branches. The original tool must still recognize the session ID
and working directory to resume.

Opt in during import to extract local task profile suggestions. Rules use
project, tool, model, selected topic keywords, repeated checklist requests
and unchecked items from recent replies. Open a source conversation from
its evidence card. Suggested checklist entries require human review. They
do not create tasks automatically.

Switch the execution tool below the composer. Review the last exchange
excerpt and edit or clear it. Confirmation starts a new session and places
the approved text in an unsent draft. The old conversation remains available.
OpenCode uses run --format json --agent plan with a read-oriented permission
configuration. Its model IDs are provider/model. Configure the CLI separately.
The app also checks ~/.opencode/bin and the local Mira OpenCode runtime.
Claude and OpenCode model menus include IDs from supported local settings
and previously used models. Availability depends on local authentication.

## Local analysis

Choose 本机 AI 对话 and use the compose icon at the top of the conversation
list to start a Codex, Claude Code or OpenCode chat. Collapse individual projects
with the disclosure arrows or hide the list with the sidebar button.
The ellipsis menu on a thread includes rename, milestone notes and a new
conversation in the same folder. The model menu is below the input. The adjacent chart icon opens 模型与上下文:
choose a remembered model or enter a model ID, then apply it to the next turn.
On startup, connected builds also offer visible Codex models from the local
models_cache.json in CODEX_HOME (default ~/.codex). The cached window is
nominal. Cached models may be stale or unavailable to the current account.
For Claude Code, a single-model result with contextWindow provides the last
turn's reported window. Cache reads and conversation totals are displayed
only for reported turns.
Reported input/output token usage is saved with each completed turn. Missing
usage, account balance, context limits and compaction status remain explicitly
unavailable; character counts and attachment bytes are not token occupancy.
No account balance API is configured and the client does not read provider credentials.

Chat questions, replies, import excerpts and team issue descriptions/comments render headings, inline
Markdown, lists, checklists, quotes, fenced code and simple pipe tables.
Code can be copied; long code and tables scroll horizontally. HTML is plain
text. Table cells support escaped pipes. Remote images and math rendering
are unsupported. Multiline JSON strings and text/output fields can be
expanded separately from the raw JSON. Fenced code remains literal.
Only HTTP/HTTPS links open from replies.
Only select a trusted directory. Each chat fixes its engine and directory.
The app searches ~/.local/bin, Homebrew, /usr/local/bin, the Codex app
resources and the launch PATH. Install and sign in to the CLI separately.
The app invokes the executable directly with the question on standard
input. Codex uses JSON events and the read-only sandbox. Claude Code uses
stream-json with Read, Glob and Grep. These CLI settings are not an OS
isolation boundary. CLI configuration, authentication, hooks, network
access and charges apply. Project contents may reach the model provider.

LocalChats under the application data directory holds one JSON file per
conversation, separate from personal records and the team API. It stores
questions, answers, turn state, directory, provider session ID and manual
milestones. 会话笔记 saves notes locally without submitting them. Send a
follow-up in the same chat to resume by explicit ID. The provider must
still have that session under the same account. Backing up the app alone
does not preserve the native CLI store. A failed or mismatched resume is
not retried automatically. Check the CLI before resending. Stop requests
termination of the active command. Quitting ends foreground work. An
unfinished turn is marked on reopen. No background worker or automatic
replay is provided.

## Personal automation and profile

Filter routines by enabled or paused state and profile entries by manual
or automatic origin. Automation shows enabled rules, today's successful and
failed attempts, the next eligible time, and expandable execution history.
A failed attempt enables manual retry. Success blocks further runs that day.
A manual run before the scheduled time defers the next attempt to a later day.

The profile summary ranks local tasks, projects, tools and preferences.
The graph groups identical topics across sources. Each topic links to up to
two frequent neighbors from the same sessions. Edges are undirected. Isolated
topics connect to the center. The knowledge graph uses explicit record links.
Hover to highlight neighbors, drag a node to reposition it, or select it for
details. Both node circles and visible labels are clickable. Profile details
show the topic's evidence with links to local source conversations. Click
the central node to see the profile summary. Zoom in to pan. Click the percentage to reset the viewport.
Manual preferences have a save confirmation. Automatic topics accrue directly.
Empty local knowledge libraries show an interactive, read-only literature
review example. Sample nodes never enter the library or profile.

自动化 runs in the open app on launch and every 30 seconds. Daily and weekly
rules use local time. The timer skips rules with any attempt that day,
including failures, to avoid retrying every 30 seconds. Missed runs are eligible
later that same day. The app does not run after quit. Work summaries snapshot
current non-automated tasks in the local execution log. Progress checks create a
task listing outstanding items. Meeting rules extract unchecked Markdown
items from pasted notes. Custom reminders create a task with the supplied
description. Open generated items from the run history to change status.

我的画像 belongs to the current Mac library. New profiles learn from native chats
by default. Pause this in 我的画像. Import analysis is separately opt-in.
Removing an automatic topic suppresses it across sources. Clearing
resets the profile and turns learning off. Profile data, rules, pasted
notes and run links are stored locally in personal.json. They are never
automatically included in a prompt or team publication.

## Build

On an Intel Mac with Swift and Command Line Tools, provide approved local
Linux amd64 release images for the five services named in images.sh, plus
the matching PI workbench image built from pi-platform/Dockerfile. Use only
redistributable, inspected images without business data or secrets. The
private offline payload and signing credentials are outside the repository.

```bash
# Only for PI_WEB_DESK=1, with Node, pnpm and Python 3 installed
# pnpm --filter @multica/desktop... install --frozen-lockfile --ignore-scripts
cd pi-platform/mac
out=$(mktemp -d "$HOME/PI-build.XXXXXX")
WORKBENCH_IMAGE=pi-workbench:local bash images.sh "$out"
bash build.sh "$out" 2.5.4
```

The resulting DMG contains an ad hoc signed app and an Applications link.
It has no Developer ID signature or notarization. Do not disable Gatekeeper.
This build is intended for local verification only.

## Operation

Drag the app into Applications and launch the installed copy. The private
database is library.sqlite in `~/Library/Application Support/Multica PI`.
Files imported from the editor are copied under Attachments. Back up
the whole directory with the app closed. This local storage is readable by
the same macOS user and has no additional application-level encryption.

Team mode accepts a system-trusted HTTPS origin, defaulting to
https://localhost:13130. Confirm the server before entering credentials.
A successful login saves the address. 连接设置 shows the current origin and
email. Passwords remain masked at entry and are cleared before login; neither
passwords nor session tokens are persisted. Sign out to change servers or accounts.
Enable 每 30 秒刷新 for periodic project/task reads while team mode is visible.
Refresh preserves filters and the last successful list on a same-space failure;
the error and last-read timestamp remain visible. Switching spaces clears the
old list before requesting the new one. Refresh pauses while editing, viewing
a task or connection settings; it is polling, not a WebSocket subscription.
The read-only Gantt view uses start and due dates and marks today, overdue
and completed tasks. Change the day/week/month scale, drag horizontally,
jump to today or click an offscreen period to locate that task. A single date appears as a one-day marker. Missing or
reversed ranges are grouped separately. Filter by project, assignee or
status and switch to the list. Project and issue pages use the reported
total and offset. If names cannot be resolved, assignee IDs remain visible. Only an explicit save keeps a single offline copy
of those records (including descriptions) across restarts. The copy remains
readable after logout until removed or replaced by the Mac user. Team
credentials are not stored by the native client. The compatibility window
opens the configured server for team agents in a separate, nonpersistent
WebKit session. Sign in there separately. Reopening starts a fresh session.

Use 查看邀请 to accept pending invitations. Select a workspace to switch.
In a chat choose 联合发布, select questions, answers or linked records and
choose a workspace. The selection stays local until confirmed. Choose 编辑并预览 to review the title, body and destination project before
confirming. This creates a separate team issue under server access rules.
Leaving team mode discards the pending selection.

To share one personal task, choose it in the team composer. Review the
title, supply a separate message and select a target project. Confirmation
creates an independent team issue, without automatically attaching local comments, source notes or files. There is no automatic upload, offline write queue or conflict
merge. Do not retry an ambiguous submission before checking the server.

## Version 1 compatibility

The separate full workbench window connects to the existing team service
or starts the old isolated Compose deployment. Only this last option
requires Docker Desktop with Compose v2 and the desktop-linux context.
Legacy site data is kept in place and is not merged into the new SQLite
store. A new legacy site creates its own admin, workspace and empty ledger.
The legacy gateway uses loopback port 24130. No model account, agent
runtime or background chat/task archive worker is included.

The legacy independent site uses a random Compose project recorded under
`~/Library/Application Support/Multica PI`. Keep the entire directory
private, including site.env, TLS files, project ID and workspace ID.
Database and upload volumes belong to Docker Desktop. Quitting the app
leaves the containers available. Check startup.log if launch fails.
Never reset Docker Desktop or remove volumes to troubleshoot an upgrade.

Mount a trusted newer DMG and use the app menu to compare versions offline.
Before upgrading, stop writes and back up the site directory, PostgreSQL
and uploads together. Quit and replace only the app bundle. Reopening
reuses the site identity, named volumes and bind mounts. A different server
schema requires separate migration and restore testing.

## Verification

Run from pi-platform/mac. Both tests generate synthetic fixtures. The chat
test launches fake executables twice with isolated sessions. The HTTPS
fixture requires a free loopback port 24131, Python 3 and OpenSSL.

```bash
bash tests/chat.sh
bash tests/history.sh
python3 tests/team_fixture.py
```

Run the built binary twice with --self-test. The isolated Multica PI 2.3 QA
profile records seed then reopened in result and captures screenshots.
No provider call or team login is needed. Use a separate clean QA profile
when testing the optional web build. For renderer tests use Node 22+ and
`node --test tests/renderer.test.mjs`.

For HTTP persistence tests, use a new private directory named check.
Create a private credentials file containing a synthetic email and random
password as JSON. From the installed Contents/Resources directory, run
`bash start.sh "$check" 24131 < "$check/credentials"`. Run smoke.py with
the absolute check path and seed, stop only that fixture's containers,
rerun start.sh and repeat smoke.py with verify. Never use production data.

## Dispatch and personal tasks

In a local conversation, use 起草派发任务 to prepare an editable request.
Sending that request uses the selected local harness. Select only the messages
to share in 联合发布. Review the destination and all fields before confirming.
The client requires a goal, acceptance criteria, output, authority limits,
a workspace recipient and an ordered date range. Assignment can immediately
trigger platform automation. Describing limits cannot grant or enforce access.
A platform agent must be configured to ask questions in task comments,
wait for answers and return results on that issue.

团队空间 → 我的任务 shows the connected account's assignments. Reports and
extension requests are comments. Optional review mentions an agent and the
separate review checkbox requests a status update. The platform decides
whether each operation is permitted. A request for more time does not change
the deadline. In-app reminders use local calendar dates and the active
workspace snapshot while the client runs. Enable refresh for updated tasks.
Local student.json stores account-scoped task titles, reminder state,
report text and receipts. Retry matching covers the same open dispatch
draft and identical reports in the same local scope, without a distributed
lock across clients.

Run the standalone state check and the loopback-only HTTPS fixture with
synthetic credentials and simulated assignment notifications and agent
responses. Keep port 24131 free. These checks do not require a live server.

```bash
out=$(mktemp -d)
swiftc -D STUDENT_STATE_ONLY StudentTasks.swift tests/StudentTasksCheck.swift -o "$out/student"
"$out/student"
python3 tests/team_fixture.py
```

## Window layout and isolated preview

The native window keeps its size when switching sections. Navigation scrolls
independently above the settings menu. The task board scrolls horizontally
through all seven states; each column scrolls vertically. Project details and
analysis milestones scroll within their content areas so input controls stay
inside the window.

`PI_PREVIEW=1 bash build.sh "$out" 2.5.4` creates a separate preview identity.
Its window is titled `Multica PI 2.5.4 · 离线模拟试用` and it uses
`~/Library/Application Support/Multica PI 2.5.4 Preview`. Open that app from
its build folder to try it alongside the installed client. Do not drag a
preview over the installed app. The native preview skips Docker assets and DMG creation. It simulates model replies and two teams in memory. Real API calls, CLI launches and legacy tools are disabled. The preview does not import personal data.

On a logged-in macOS desktop, `bash tests/layout.sh /absolute/new/output`
compiles a minimal native test app and seeds a unique synthetic library. It
captures small, regular, screen-width and actual full-screen windows, switches
sections, and checks that pages do not change the window size. It also records
scroll and editor evidence. This is native SwiftUI verification; no browser,
model provider, real team login or production library is used. A headless
runner cannot substitute for this GUI test.

## Isolated connected trial

`PI_CLIENT_TRIAL=1 bash build.sh "$out" 2.5.4` builds a separate native app with
real CLI execution and team HTTPS requests. It uses
`~/Library/Application Support/Multica PI 2.5.4 Connected Trial` and bundle ID
`org.multicapi.local.connectedtrial254`; it never opens the installed app's
personal library. It has no sample records or model account bundled. Open
团队空间 → 连接设置 and supply your own trusted server origin, email and password.
The connected build starts on the chat page in a separate 2.5.4 library.
Opening team login tests the default localhost address via GET /api/me
without credentials. An HTTP 401 confirms reachability only. For other
origins, click 检测连接 explicitly. Login automatically reads projects and
recent tasks if the account belongs to exactly one workspace. Multiple
workspaces require a selection. The client never reuses other apps' tokens.
The complete team workbench opens the same server in a separate WebKit login.
This mode omits Docker images and the legacy independent-site creation entry.
Do not combine it with PI_PREVIEW or PI_WEB_DESK. The offline preview remains
a different app/profile with synthetic replies and teams.

Verification for 2.5.0 uses fake CLI events, a loopback HTTPS fixture and native
SwiftUI layout snapshots. No real model call, account login, balance lookup,
research data or team publication is part of those checks. Browser tests do
not replace the native window checks. Real account interoperability and
VoiceOver remain unverified.


## Isolated native acceptance

Run `bash tests/isolated.sh` on an Intel Mac to build a separate LAYOUT_TEST
app. Run the printed launcher directly for interactive checks. Reuse the same
launcher to check persistence. Pass `--self-test` for a new synthetic profile
and window checks each time. Each launcher has its own temporary directory.
Use synthetic attachments and projects inside that directory only. The import
panel reads only the profile's import-fixture folder in this build.
Model and team actions are simulated. No production app is installed or
launched. This is application data isolation, not an operating system sandbox.
