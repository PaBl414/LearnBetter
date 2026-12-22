import { useLayoutEffect, useRef } from "react";
import { sessionNotice } from "./api";
import { randomUUID } from "./uuid";
import type { Side } from "./cardMedia";
import type { SearchCriteria } from "./setView/types";
import type { StudyPlan } from "./setView/setStudy";

type Point = { y:number; anchor?:string; offset?:number; neighbors:string[] };
const links = () => [...document.querySelectorAll<HTMLAnchorElement>("main a.set-link[id^=set-]")];
const headerBottom = () => document.querySelector(".top")?.getBoundingClientRect().bottom ?? 0;
const uuid = "[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}";
const returnKeyPattern = new RegExp("^("+uuid+")\\."+uuid+"$", "i");
export type SetPosition = {
  id: string; number: number; offset: number;
};
export type SetMemory = {
  account: string; setId: string; position?: SetPosition; direction: Side; criteria: SearchCriteria;
  selected: string[]; selectionRevision: number; plan?: StudyPlan;
};
const setViews = new Map<string,SetMemory>();
window.addEventListener(sessionNotice, ()=>setViews.clear());

export function rememberSet(view: SetMemory, previousKey?: string) {
  const existing = previousKey && readSetMemory(previousKey, view.account, view.setId);
  const key = existing ? previousKey! : view.setId+"."+randomUUID();
  setViews.delete(key);
  setViews.set(key,view);
  if(setViews.size>80)setViews.delete(setViews.keys().next().value!);
  return key;
}

export function readSetMemory(key: unknown, account: string, setId?: string) {
  const view = typeof key==="string" ? setViews.get(key) : undefined;
  return view?.account===account&&(!setId||view.setId===setId)?view:undefined;
}

export function lastSetMemory(account: string, setId: string) {
  return Array.from(setViews.values()).reverse().find(view=>view.account===account&&view.setId===setId);
}

export function setReturnLocation(key: unknown, account: string) {
  if(typeof key!=="string")return;
  const match=returnKeyPattern.exec(key);
  if(!match)return;
  const view=readSetMemory(key,account,match[1]);
  return { pathname:"/material/"+match[1], search:view?"?answer="+view.direction:"",
    hash:view?.position?"#card-"+view.position.id:"" };
}

export function setPosition(id: string, number: number): SetPosition {
  const row=document.getElementById("card-"+id);
  return {id,number,offset:row?row.getBoundingClientRect().top-headerBottom():20};
}

export function positionSetAnchor(id: string, location?: SetPosition) {
  const element=document.getElementById("card-"+id);
  if(!element)return;
  const offset=location?.offset;
  if(offset!==undefined&&offset>=0&&offset<innerHeight-headerBottom()) {
    window.scrollBy(0,element.getBoundingClientRect().top-headerBottom()-offset);
  }else element.scrollIntoView({block:"start"});
  element.focus({preventScroll:true});
}
function snapshot(materials:boolean): Point {
  const y=window.scrollY;
  if(!materials)return {y,neighbors:[]};
  const nodes=links(), top=headerBottom();
  const index=nodes.findIndex(node=>node.getBoundingClientRect().bottom>top && node.getBoundingClientRect().top<innerHeight);
  return index<0?{y,neighbors:[]}:{y,anchor:nodes[index].id,offset:nodes[index].getBoundingClientRect().top-top,
    neighbors:[nodes[index+1]?.id,nodes[index-1]?.id].filter((id):id is string=>!!id)};
}

/** In-memory, account-local position; an explicit hash or user input always wins. */
export function useViewMemory({ account, path, search, hash, focus, ready }: {
  account?:string;path:string;search:string;hash:string;focus?:string;ready:boolean;
}) {
  const memory=useRef(new Map<string,Point>());
  const lastAccount=useRef(account), lastPath=useRef<string|undefined>(undefined);
  useLayoutEffect(()=>{
    const before=history.scrollRestoration;
    history.scrollRestoration="manual";
    return()=>{history.scrollRestoration=before;};
  },[]);
  useLayoutEffect(()=>{
    if(lastAccount.current!==account){memory.current.clear();lastAccount.current=account;lastPath.current=undefined;}
    if(!ready||!account)return;
    const params=new URLSearchParams(search);params.sort();
    const key=path+"?"+params.toString();
    // The set reader resolves its own card asynchronously before moving focus or scrolling.
    if(/^\/material\/[^/]+$/.test(path)&&(!hash||hash.startsWith("#card-"))) {
      lastPath.current=path;
      return;
    }
    const materials=path==="/library"||path==="/";
    const previous=memory.current.get(key);
    const pathChanged=lastPath.current!==path;lastPath.current=path;
    let waiting=!hash && (!!previous?.anchor || !!focus || pathChanged), cancelled=false, frame=0, timer=0;
    const main=document.querySelector("main")??document.body;
    const capture=()=>{
      if(waiting)return;
      memory.current.set(key,snapshot(materials));
      if(memory.current.size>80)memory.current.delete(memory.current.keys().next().value!);
    };
    const done=()=>{waiting=false;observer.disconnect();window.clearTimeout(timer);};
    const cancel=()=>{cancelled=true;done();};
    const keyInput=(event:KeyboardEvent)=>{if(["PageDown","PageUp","Home","End","ArrowDown","ArrowUp"," "].includes(event.key))cancel();};
    const apply=(force=false)=>{
      if(cancelled||hash||!waiting)return;
      const target=previous?.anchor ? document.getElementById(previous.anchor) : null;
      const listReady=!!main.querySelector('[data-material-list="ready"]');
      const explicit=focus?document.getElementById(focus):null;
      const heading=document.getElementById("page-title");
      if(!force && ((previous?.anchor&&!target&&!listReady)||(focus&&!explicit&&!listReady)||(!heading&&!listReady)))return;
      const neighbor=previous?.neighbors.map(id=>document.getElementById(id)).find(Boolean);
      const anchor=target??neighbor;
      if(anchor&&previous?.offset!==undefined) window.scrollBy(0,anchor.getBoundingClientRect().top-headerBottom()-previous.offset);
      else window.scrollTo(0,previous?.y??0);
      if(pathChanged||focus) (explicit??(materials&&previous?anchor:null)??heading)?.focus({preventScroll:true});
      done();capture();
    };
    const observer=new MutationObserver(()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>apply());});
    if(!hash){
      if(!waiting) { if(previous)window.scrollTo(0,previous.y); else if(!materials)window.scrollTo(0,0); }
      else {observer.observe(main,{childList:true,subtree:true});frame=requestAnimationFrame(()=>apply());timer=window.setTimeout(()=>apply(true),8000);}
    }
    window.addEventListener("scroll",capture,{passive:true});
    window.addEventListener("wheel",cancel,{passive:true});window.addEventListener("touchmove",cancel,{passive:true});
    window.addEventListener("pointerdown",cancel,true);window.addEventListener("keydown",keyInput,true);
    // Record precisely before a material link changes the route, even when no scroll event fired.
    const beforeLink=(event:MouseEvent)=>{if(event.target instanceof Element && event.target.closest("a.set-link"))capture();};
    main.addEventListener("click",beforeLink,true);
    return()=>{done();cancelAnimationFrame(frame);window.removeEventListener("scroll",capture);window.removeEventListener("wheel",cancel);window.removeEventListener("touchmove",cancel);window.removeEventListener("pointerdown",cancel,true);window.removeEventListener("keydown",keyInput,true);main.removeEventListener("click",beforeLink,true);};
  },[account,path,search,hash,focus,ready]);
}
