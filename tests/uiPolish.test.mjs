import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import { coverStyle } from "../web/src/coverStyle.ts";
import { highlightSnippet } from "../web/src/catalogHighlight.ts";

function luminance(hex) {
  const values=hex.match(/../g).map(value=>parseInt(value,16)/255).map(value=>value<=.04045?value/12.92:((value+.055)/1.055)**2.4);
  return values.reduce((total,value,index)=>total+value*[.2126,.7152,.0722][index],0);
}
function contrast(a,b){const x=luminance(a),y=luminance(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);}
test("semantic colors meet text and contour contrast in light, dark and automatic themes",()=>{
  const css=readFileSync(new URL("../web/src/style.css",import.meta.url),"utf8");
  for(const name of ["success","warning","danger","info"]){
    const groups=[...css.matchAll(new RegExp(`--${name}:#([0-9a-f]{6});\\s*--${name}-bg:#([0-9a-f]{6});\\s*--${name}-line:#([0-9a-f]{6})`,"g"))];
    assert.equal(groups.length,3,name);
    for(const [,ink,bg,line] of groups){assert.ok(contrast(ink,bg)>=4.5,`${name} ${ink}/${bg}: ${contrast(ink,bg)}`);assert.ok(contrast(line,bg)>=3,`${name} ${line}/${bg}: ${contrast(line,bg)}`);}
  }
});
test("cover assignment stays stable, with six palettes and four patterns",()=>{
  const id="4e74c31b-4bb9-4aea-893a-bd8a456fa33a";
  assert.deepEqual(coverStyle(id),coverStyle(id));
  const results=Array.from({length:300},(_,i)=>coverStyle(`material-${i}`));
  assert.equal(new Set(results.map(r=>r.color)).size,6);
  assert.equal(new Set(results.map(r=>r.pattern)).size,4);
});
test("search highlights original Polish spelling, not HTML or folded text",()=>{
  const result=highlightSnippet("Do Łodzi przez Żółtą ulicę","żolta");
  assert.deepEqual(result,{before:"Do Łodzi przez ",match:"Żółtą",after:" ulicę"});
  const nfd=highlightSnippet("A e\u0301 B","e");assert.equal(nfd.match,"e\u0301");
  assert.equal(highlightSnippet("<b>literal</b>","literal").match,"literal");
});
