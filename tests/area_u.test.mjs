import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import ts from "../web/node_modules/typescript/lib/typescript.js";
const source=readFileSync(new URL("../web/src/workshop/workshopDraft.ts",import.meta.url),"utf8").replace('from "../uuid"','from "'+new URL("../web/src/uuid.ts",import.meta.url).href+'"');
const js=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const {History,mergeDraft,newPayload,newItem,codePointOffset}=await import("data:text/javascript;base64,"+Buffer.from(js).toString("base64"));
const base=()=>({title:"Draft",payload:{...newPayload(),items:[newItem("Q","A")]}});
const change=(v,patch)=>({...v,payload:{...v.payload,items:[{...v.payload.items[0],...patch}]}});
test("Unicode offsets use code points",()=>assert.equal(codePointOffset("😀 x",3),2));
test("history groups typing and preserves IDs",()=>{
 const a=base(),h=new History(),b=change(a,{front:"Qx"}),c=change(b,{front:"Qxy"});
 h.record(a,b,"front",100);h.record(b,c,"front",200);
 assert.equal(h.undo.length,1);assert.deepEqual(h.back(c),a);assert.deepEqual(h.forward(a),c);
});
test("independent concurrent edits merge; conflicting edits require choice",()=>{
 const a=base(),b=change(a,{front:"Mine"}),c=change(a,{back:"Remote"});
 const combined=mergeDraft(a,b,c);assert.equal(combined.conflicts.length,0);
 assert.equal(combined.merged.payload.items[0].front,"Mine");assert.equal(combined.merged.payload.items[0].back,"Remote");
 const conflict=mergeDraft(a,b,change(a,{front:"Remote"}),"remote");
 assert.equal(conflict.conflicts.length,1);assert.equal(conflict.merged.payload.items[0].front,"Remote");
});

