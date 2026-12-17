const fs = require("node:fs");
const child = require("node:child_process");
fs.cpSync("/source/apps/web", "/app/apps/web", { recursive: true, verbatimSymlinks: true });
fs.cpSync("/source/packages", "/app/packages", { recursive: true, verbatimSymlinks: true });
fs.cpSync("/source/.font-cache", "/font-cache", { recursive: true });
for (const args of [
  ["--filter", "@multica/web", "exec", "next", "typegen"],
  ["--filter", "@multica/core", "typecheck"],
  ["--filter", "@multica/views", "typecheck"],
  ["--filter", "@multica/web", "typecheck"],
]) {
  const checked = child.spawnSync("pnpm", args, { stdio: "inherit", env: { ...process.env, GOMEMLIMIT: "1800MiB", GOMAXPROCS: "2" } });
  if (checked.status !== 0) { console.error("Typecheck failed", { args, status: checked.status, signal: checked.signal }); process.exit(checked.status || 1); }
}
const buildEnv = { ...process.env, NODE_OPTIONS: "--max-old-space-size=1536", WEB_BUILD_TYPECHECKED: "1" };
const result = child.spawnSync("pnpm", ["--filter", "@multica/web", "exec", "next", "build", "--webpack"], { stdio: "inherit", env: buildEnv });
if (result.status !== 0) process.exit(result.status || 1);
for (const [from, to] of [[".next/standalone", "standalone"], [".next/static", "static"], ["public", "public"]]) {
  fs.cpSync(`/app/apps/web/${from}`, `/output/${to}`, { recursive: true, verbatimSymlinks: true });
}
for (const file of ["LICENSE", "NOTICE"]) fs.copyFileSync(`/source/${file}`, `/output/${file}`);
console.log("Password web production artifacts copied with Linux dependencies and preserved relative symlinks.");
