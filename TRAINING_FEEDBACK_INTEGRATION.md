# Native personal training

Enable PI_NATIVE_TRAINING=1 on the dashboard and web service. The existing
PI_TRAINING_WORKSPACE_SLUG setting selects the workspace for Settings → My training.
Leave it unset for the default workspace slug. Turning the new flag off restores
the original embedded page. The original owner's plan editor is unchanged.

GET and PUT /docs/api/member-training/self require a signed-in workspace member.
X-Workspace-ID and X-Member-Viewer are assertions checked against the configured
workspace, session and platform roster. The server derives the target from the
session. PUT also requires X-Requested-With: pi-members and JSON {id,text}.
Retries of the same text with the same UUID are idempotent. The server checks
membership again after reading and before saving. Responses are not cached.
Storage uses the existing per-workspace plan and feedback database.

Run test_native_training with the dashboard scripts and tests on PYTHONPATH,
and run Vitest for training-feedback-form and member-training-frame in packages/views.
For a browser check use two synthetic accounts. Assign a plan through the original
owner form, open My training as its recipient, submit feedback and reload. Check
the other account's personal history remains separate.
