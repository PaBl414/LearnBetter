import { useLayoutEffect, useRef } from "react";

type Point = { y:number; anchor?:string; offset?:number; neighbors:string[] };
const links = () => [...document.querySelectorAll<HTMLAnchorElement>("main a.set-link[id^=set-]")];
const headerBottom = () => document.querySelector(".top")?.getBoundingClientRect().bottom ?? 0;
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
