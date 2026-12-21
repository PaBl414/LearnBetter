import assert from "node:assert/strict";
import { test } from "node:test";
import { DraftMetrics } from "../web/src/draftMetrics.ts";
import { DraftIssueIndex, draftIssues } from "../web/src/draftIssues.ts";

test("incremental issue and change indexes match a full scan for 200 edits",()=>{
  const base=Array.from({length:5000},(_,i)=>({id:String(i),front:"Term "+i,back:"Answer "+i}));
  let rows=base.slice();
  const metrics=new DraftMetrics(base),issues=new DraftIssueIndex(rows);
  for(let n=0;n<200;n++){
    const i=(n*7919)%rows.length;
    const card=n%4===0?base[i]:{...rows[i],front:n%3===0?"":base[(i+1)%rows.length].front,back:n%2===0?"same":rows[i].back};
    rows[i]=card;metrics.edit(card,i);issues.edit(card,i);
    assert.deepEqual(issues.issues,draftIssues(rows));
    assert.equal(metrics.count,rows.filter((row,i)=>JSON.stringify(row)!==JSON.stringify(base[i])).length);
  }
  rows.reverse();metrics.rebuild(rows);issues.rebuild(rows);
  assert.equal(metrics.count,5000);assert.deepEqual(issues.issues,draftIssues(rows));
});
test("editing back to original value clears change flag; insert/delete count",()=>{
  const rows=[{id:"a",front:"A",back:"a"},{id:"b",front:"B",back:"b"}];
  const metrics=new DraftMetrics(rows);
  metrics.edit({...rows[0],front:"x"},0);assert.equal(metrics.count,1);
  metrics.edit({...rows[0]},0);assert.equal(metrics.count,0);
  metrics.rebuild([rows[1],{id:"c",front:"C",back:"c"}]);assert.equal(metrics.count,3);
});
