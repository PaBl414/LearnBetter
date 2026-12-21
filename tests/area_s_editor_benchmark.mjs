import { performance } from "node:perf_hooks";
import { mkdirSync, writeFileSync } from "node:fs";
import { DraftMetrics } from "../web/src/draftMetrics.ts";
import { DraftIssueIndex,draftIssues } from "../web/src/draftIssues.ts";
const result={method:"CPU-only draft accounting and issue analysis", profiles:{}};
const median=a=>a.slice().sort((x,y)=>x-y)[Math.floor(a.length/2)];
for(const count of [20,1500,5000]){
  const base=Array.from({length:count},(_,i)=>({id:String(i),front:"Pojęcie "+i,back:"Definicja "+i,options:{hint:"H".repeat(i%200)}}));
  const rows=base.slice(),metrics=new DraftMetrics(base),issues=new DraftIssueIndex(rows);
  const old=[],current=[];
  for(let n=0;n<103;n++){
    const i=Math.floor(count/2),card={...rows[i],back:rows[i].back+"a"};
    rows[i]=card;
    let start=performance.now();
    const full=rows.filter((row,index)=>JSON.stringify(row)!==JSON.stringify(base[index])).length;
    const all=draftIssues(rows);
    const a=performance.now()-start;
    start=performance.now();metrics.edit(card,i);issues.edit(card,i);const indexed=issues.issues;
    const b=performance.now()-start;
    if(full!==metrics.count||JSON.stringify(all)!==JSON.stringify(indexed))throw Error("Mismatch");
    if(n>=3){old.push(a);current.push(b);}
  }
  const stats=a=>({median_ms:median(a),p95_ms:a.slice().sort((x,y)=>x-y)[Math.ceil(a.length*.95)-1],max_ms:Math.max(...a),samples_ms:a});
  result.profiles[count]={baseline:stats(old),current:stats(current)};
}
mkdirSync("build/qa",{recursive:true});writeFileSync("build/qa/editor-benchmark-s.json",JSON.stringify(result,null,2));
console.log(JSON.stringify(Object.fromEntries(Object.entries(result.profiles).map(([k,v])=>[k,{old_p95:v.baseline.p95_ms,new_p95:v.current.p95_ms}]))));
