const fs = require("node:fs");
const { spawnSync } = require("node:child_process");
for (const name of ["packages", "apps", "scripts", ".github", "docs"]) fs.cpSync(`/source/${name}`, `/app/${name}`, { recursive: true, verbatimSymlinks: true });
const commands = [
  ["--filter", "@multica/core", "exec", "vitest", "run", "auth/store.test.ts", "api/password-schemas.test.ts"],
  ["--filter", "@multica/views", "exec", "vitest", "run", "auth/login-page.test.tsx"],
  ["test:scripts"],
  ["--filter", "@multica/core", "exec", "eslint", "api/client.ts", "api/password-schemas.ts", "api/password-schemas.test.ts", "api/schemas.ts", "auth/store.ts", "auth/store.test.ts", "config/index.ts", "platform/auth-initializer.tsx"],
  ["--filter", "@multica/views", "exec", "eslint", "auth/login-page.tsx", "auth/login-page.test.tsx", "auth/password-input.tsx", "settings/components/account-tab.tsx", "settings/components/password-account-page.tsx", "settings/components/password-settings.tsx", "settings/index.ts"],
  ["--filter", "@multica/web", "exec", "eslint", "app/(auth)/account/page.tsx", "app/(auth)/login/page.tsx", "next.config.ts"],
];
for (const args of commands) {
  const result = spawnSync("pnpm", args, { stdio: "inherit" });
  if (result.status !== 0) process.exit(result.status || 1);
}
