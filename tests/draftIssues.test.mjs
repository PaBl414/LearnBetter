import assert from "node:assert/strict";
import { test } from "node:test";
import { draftIssues, replaceText, parsePastedTable, lineRange } from "../web/src/draftIssues.ts";
test("TSV preserves quoted delimiters and connected lines",()=>{
  assert.deepEqual(parsePastedTable('a\tb\r\n"c\td"\t"e\r\nf"\r\n'),[['a','b'],['c\td','e\r\nf']]);
  assert.equal(parsePastedTable('"a\tb'),null);
  assert.deepEqual(lineRange('one\r\n😀 two\nthree',2),[5,11]);
});
test("draft issues retain case and use NFC",()=>{
  const rows=[{id:'a',front:'e\u0301',back:'X'},{id:'b',front:'é',back:'X'},{id:'c',front:'é',back:'Y'},{id:'d',front:'É',back:'X'},{id:'e',front:'',back:'X'}];
  assert.deepEqual(draftIssues(rows).map(x=>[x.id,x.kind]),[['a','ambiguous'],['b','duplicate'],['c','ambiguous'],['e','missing']]);
});
test("replacement is literal, scoped and preserves metadata",()=>{
  const rows=[{id:'a',front:'a+b a+b',back:'a+b',media:'same'},{id:'b',front:'a+b',back:'b'}];
  const result=replaceText(rows,'a+b','$1\\','front',new Set(['a']));
  assert.equal(result.hits,2);assert.equal(result.rows[0].front,'$1\\ $1\\');assert.equal(result.rows[0].back,'a+b');assert.equal(result.rows[0].media,'same');assert.equal(result.rows[1],rows[1]);
});
