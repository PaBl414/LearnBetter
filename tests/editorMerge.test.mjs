import assert from "node:assert/strict";
import { test } from "node:test";
import { mergeEditorDraft } from "../web/src/editorMerge.ts";

const card = (id, front = id, back = id + " answer") => ({ id, front, back });
const draft = (...rows) => ({ title: "Test", description: "", language: null, rows });

test("merges independent edits of the same card and preserves both additions", () => {
  const base = draft(card("a"), card("b"));
  const local = draft(card("a", "new question"), card("left"), card("b"));
  const server = draft(card("a", "a", "new answer"), card("b"), card("right"));
  const result = mergeEditorDraft(base, local, server, {});
  assert.deepEqual(result.conflicts, []);
  assert.deepEqual(result.draft.rows, [
    card("a", "new question", "new answer"), card("left"), card("b"), card("right"),
  ]);
});

test("asks for decisions about a deletion, an edited answer and changed order", () => {
  const base = draft(card("a"), card("b"), card("c"), card("d"));
  const local = draft(card("c"), card("a", "a", "local answer"), card("b"));
  const server = draft(card("a", "a", "remote answer"), card("b"), card("c"), card("d", "edited before deletion"));
  const conflicts = mergeEditorDraft(base, local, server, {}).conflicts;
  assert.deepEqual(conflicts.map(conflict => conflict.path), [["card", "a", "back"], ["card", "d"], ["order"]]);
  const choices = Object.fromEntries(conflicts.map(conflict => [conflict.key, "server"]));
  assert.deepEqual(mergeEditorDraft(base, local, server, choices).draft.rows, server.rows);
});

test("a draft with no known base requires a decision for a changed field", () => {
  const listed = mergeEditorDraft(null, draft(card("a")), draft(card("a", "changed")), {}).conflicts;
  assert.equal(listed.length, 1);
  assert.deepEqual(listed[0].path, ["card", "a", "front"]);
  assert.equal(listed[0].baseKnown, false);
});
