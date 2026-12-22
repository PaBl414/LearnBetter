import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "../web/node_modules/typescript/lib/typescript.js";

const source = readFileSync(new URL("../web/src/setView/selection.ts", import.meta.url), "utf8")
  .replace('import { api } from "../api";', "const api = (...args) => globalThis.areaVRequest(...args);");
const output = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
const { updateSelection, resultIds, unavailableIds } = await import("data:text/javascript;base64," + Buffer.from(output).toString("base64"));
const rows = { revision: 1, view_token: "token" };

test("selection keeps addition order and removes exactly the requested IDs", () => {
  const updated = updateSelection(["c", "a"], ["b", "a", "d"], true);
  assert.deepEqual(updated, ["c", "a", "b", "d"]);
  assert.deepEqual(updateSelection(updated, ["b", "c"], false), ["a", "d"]);
});

test("range reads finish atomically and reject a displaced snapshot", async () => {
  const controller = new AbortController();
  globalThis.areaVRequest = async (_path, body, _headers, signal) => {
    assert.equal(signal, controller.signal);
    assert.equal(body.from_id, "c");
    assert.equal(body.to_id, "a");
    return body.offset === 0 ? { ids: ["a", "b"], next_offset: 2, total: 3, view_token: "token" } :
      { ids: ["c"], next_offset: null, total: 3, view_token: "changed" };
  };
  await assert.rejects(resultIds("set", {}, rows, controller.signal, "c", "a"), /Selection changed/);
});

test("availability is checked in bounded batches under one revision", async () => {
  const calls = [];
  globalThis.areaVRequest = async (path, body) => {
    assert.equal(path, "set/selection-availability");
    assert.equal(body.revision, 8);
    calls.push(body.ids.length);
    return { revision: 8, unavailable: body.ids.filter(id => id === "102") };
  };
  const ids = Array.from({ length: 205 }, (_, i) => String(i));
  assert.deepEqual(await unavailableIds("set", ids, 8, new AbortController().signal), ["102"]);
  assert.deepEqual(calls, [100, 100, 5]);
});
