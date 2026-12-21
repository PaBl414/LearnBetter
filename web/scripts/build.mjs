import { createHash } from "node:crypto";
import { readFileSync, readdirSync, statSync, existsSync, mkdtempSync, renameSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"..");
const hash=data=>createHash("sha256").update(data).digest("hex");
const entries=["src","public","scripts","package.json","package-lock.json","tsconfig.json","vite.config.ts","app.html","index.html","login.html","pair.html","portal.css","portal.js","api-errors.mjs","api-errors.d.mts"];
function walk(relative){
  const absolute=path.join(root,relative);
  if(!existsSync(absolute))return [];
  return statSync(absolute).isDirectory()?readdirSync(absolute).flatMap(name=>walk(relative+"/"+name)):[relative];
}
function sources(){return hash(entries.flatMap(walk).sort().map(name=>name+"\0"+hash(readFileSync(path.join(root,name)))+"\n").join(""));}
function run(script,args){
  const result=spawnSync(process.execPath,[path.join(root,"node_modules",script),...args],{cwd:root,stdio:"inherit"});
  if(result.error||result.status!==0)throw Error("Frontend build failed: "+script);
}
const before=sources();
const temporary=mkdtempSync(path.join(root,".dist-build-"));
const previous=temporary+"-previous", target=path.join(root,"dist");
try {
  run("typescript/bin/tsc",["--noEmit"]);
  run("vite/bin/vite.js",["build","--outDir",temporary]);
  if(!existsSync(path.join(temporary,"index.html"))||before!==sources())throw Error("Incomplete output or sources changed during build.");
  const output=walk(path.basename(temporary)).sort().map(name=>name.slice(path.basename(temporary).length+1));
  writeFileSync(path.join(temporary,"build-manifest.json"),JSON.stringify({version:1,sources:before,files:Object.fromEntries(output.map(name=>[name,hash(readFileSync(path.join(temporary,name)))]))}));
  if(existsSync(target))renameSync(target,previous);
  try{renameSync(temporary,target);}catch(error){if(existsSync(previous))renameSync(previous,target);throw error;}
  if(existsSync(previous))rmSync(previous,{recursive:true});
}finally{if(existsSync(temporary))rmSync(temporary,{recursive:true});}
