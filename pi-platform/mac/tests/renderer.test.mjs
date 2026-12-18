import test from "node:test";
import assert from "node:assert/strict";
import { load, localFetch } from "../renderer/store.js";

const task = {
  kind: "任务",
  id: "a",
  state: "待办",
  title: "Sample",
  comments: ["Draft"],
};
let source = [task];
const writes = [];
globalThis.window = {
  webkit: {
    messageHandlers: {
      library: {
        postMessage(body) {
          if (body.type === "read") return JSON.stringify(source);
          writes.push(body);
          return JSON.stringify(task);
        },
      },
    },
  },
};
const post = (path, data) =>
  localFetch("/api/" + path, { method: "POST", body: JSON.stringify(data) });

test("local reads and previews cannot create comments", async () => {
  await load();
  const result = await localFetch("/api/issues/a/timeline");
  assert.equal((await result.json())[0].content, "Draft");
  await post("issues/a/comments/trigger-preview", { content: "Check" });
  assert.equal(writes.length, 0);
  assert.equal((await localFetch("https://outside.invalid/api/me")).status, 403);
});

test("the bridge only accepts supported record writes", async () => {
  await load();
  assert.equal((await post("projects/a", { title: "No" })).status, 400);
  assert.equal((await post("issues/a/comments/b", {content:"No"})).status, 400);
  assert.equal(writes.length, 0);
  await post("issues/a/comments", { content: "Draft" });
  assert.equal(writes.length, 1);
  assert.equal(writes[0].sub, "comments");
});

test("a team snapshot replaces private rows and rejects mutations", async () => {
  source = {
    space: { name: "Example" },
    projects: [],
    issues: [{ id: "b", title: "Shared", status: "done" }],
  };
  await load();
  const data = await (await localFetch("/api/issues")).json();
  assert.deepEqual(data.issues.map((i) => i.id), ["b"]);
  assert.equal(data.issues[0].status, "done");
  assert.equal((await post("issues", {title:"No"})).status, 400);
  assert.equal(writes.length, 1);
});
