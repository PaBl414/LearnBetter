import { useEffect, useRef, useState } from "react";
import { SharedGame, type GameState } from "./games";
import type { GemSend, GemStep } from "./gemSwap";
import type { Pack } from "./offlineStore";
import type { Translate } from "./i18n";

type Game = GameState["settings"]["game"];
type Shape = [number,number][];
const figures:Shape[]=[[[0,0]],[[0,0],[0,1]],[[0,0],[1,0]],[[0,0],[0,1],[0,2]],[[0,0],[1,0],[2,0]],
  [[0,0],[1,0],[1,1]],[[0,0],[0,1],[1,1]],[[0,0],[0,1],[1,0],[1,1]],
  [[0,0],[1,0],[2,0],[2,1]],[[0,0],[0,1],[0,2],[1,1]],[[0,1],[0,2],[1,0],[1,1]]];
const indexes=Array.from({length:64},(_,i)=>i);
const lines=[...indexes.filter(i=>i<8).map(i=>indexes.slice(i*8,(i+1)*8)),
  ...indexes.filter(i=>i<8).map(i=>indexes.filter(j=>j%8===i))];
const color=()=>Math.floor(Math.random()*5);
const tiles=()=>Array.from({length:64},color);
const nextPieces=()=>Array.from({length:3},()=>figures[Math.floor(Math.random()*figures.length)]);
const nearby=(a:number,b:number)=>Math.abs(a%8-b%8)+Math.abs(Math.floor(a/8)-Math.floor(b/8))===1;
const shuffled=<T,>(input:T[])=>{
  const items=[...input];
  for(let i=items.length-1;i>0;i--) {
    const j=Math.floor(Math.random()*(i+1));
    [items[i],items[j]]=[items[j],items[i]];
  }
  return items;
};
function matches(board:number[]) {
  const result=new Set<number>();
  for(const line of lines) {
    let start=0;
    for(let i=1;i<=line.length;i++) {
      if(i<line.length&&board[line[i]]%5===board[line[start]]%5) continue;
      if(i-start>=3) for(const key of line.slice(start,i)) result.add(key);
      start=i;
    }
  }
  return result;
}
function swap(board:number[],a:number,b:number) {
  const copy=[...board];
  [copy[a],copy[b]]=[copy[b],copy[a]];
  return copy;
}
function available(board:number[]) {
  return indexes.some(a=>[a+1,a+8].some(b=>b<64&&nearby(a,b)&&board[a]%5!==board[b]%5&&matches(swap(board,a,b)).size));
}
function gems() {
  for(;;) {
    const board=tiles();
    for(const key of indexes) {
      const forbidden=new Set<number>();
      if(key%8>=2&&board[key-1]===board[key-2]) forbidden.add(board[key-1]);
      if(key>=16&&board[key-8]===board[key-16]) forbidden.add(board[key-8]);
      if(forbidden.has(board[key])) board[key]=shuffled([0,1,2,3,4].filter(item=>!forbidden.has(item)))[0];
    }
    if(available(board)) return board;
  }
}

function cells(board:number[],shape:Shape,anchor:number) {
  const row=Math.floor(anchor/8), col=anchor%8;
  if(shape.some(([dr,dc])=>row+dr>=8||col+dc>=8)) return [];
  const keys=shape.map(([dr,dc])=>(row+dr)*8+col+dc);
  return keys.some(key=>board[key]!==0)?[]:keys;
}

export function OfflineGame({pack,mode,finish,t}: {pack:Pack;mode:Game;finish:(points:number)=>Promise<void>;t:Translate}) {
  const ids=useRef<number[]>([]);
  const clock=useRef(performance.now());
  const pending=useRef(0);
  const spawned=useRef(0);
  const saved=useRef(false);
  const [fault,setFault]=useState("");
  const [state,setState]=useState<GameState>(()=>{
    const base:GameState={id:pack.id,status:"active",revision:0,settings:{game:mode,set_id:pack.material,direction:"front",
      stars:false, sound:mode==="gems",pairs:6,static:mode!=="gems",ranked:false,quiz:"choice"},title:pack.title,paused:false,can_play:true,
      running:true,phase:"play",points:0,elapsed_ms:0,mistakes:0,penalties:0,moves:null,signal:null,lines:0,cascades:[],shuffled:false};
    if(mode==="blocks") return {...base,board:indexes.map(()=>0),pieces:nextPieces()};
    if(mode==="gems") return {...base,board:gems(),moves:20};
    if(mode==="pairs") {
      const list=shuffled(pack.cards.slice(0,6).flatMap((card,i)=>[
        {label:card.front,side:"prompt" as const,id:i},{label:card.back,side:"answer" as const,id:i}]));
      ids.current=list.map(item=>item.id);
      return {...base,tiles:list};
    }
    return base;
  });
  const [question,setQuestion]=useState(0);
  const pool=pack.cards;
  const [options,setOptions]=useState<string[]>(()=>[]);
  useEffect(()=>{
    const expected=pool[question%pool.length]?.back;
    if(expected) setOptions(shuffled([expected,...shuffled([...new Set(pool.map(card=>card.back))].filter(item=>item!==expected)).slice(0,3)]));
  },[question,pool]);
  function close(value:GameState) {return {...value,phase:"done" as const,running:false,status:"closed"};}
  useEffect(()=>{
    if(mode!=="orbit"||state.phase==="done") return;
    const timer=setInterval(()=>{
      if(performance.now()-clock.current>=60000) setState(current=>close(current));
    },250);
    return ()=>clearInterval(timer);
  },[mode,state.phase]);
  useEffect(()=>{
    if(state.phase!=="done"||saved.current) return;
    saved.current=true;
    void finish(state.points).catch(error=>{saved.current=false;setFault(String(error));});
  },[state.phase,state.points,finish]);
  const send: GemSend = async (action, values={}, present) => {
    if(state.phase==="done") return;
    const args=values as Record<string,number>;
    if(action==="pair"&&state.tiles) {
      const {first,second}=args;
      if(!state.tiles[first]||!state.tiles[second]||first===second) return;
      const correct=ids.current[first]===ids.current[second]&&state.tiles[first]?.side!==state.tiles[second]?.side;
      const tiles=state.tiles.map((tile,i)=>correct&&(i===first||i===second)?null:tile);
      const next={...state,tiles,points:state.points+Number(correct),mistakes:state.mistakes+Number(!correct),
        signal:correct?"correct" as const:"wrong" as const};
      setState(tiles.every(tile=>tile===null)?close(next):next);
    } else if(action==="place"&&state.board&&state.pieces) {
      const piece=state.pieces[args.piece];
      if(!piece) return;
      const spots=cells(state.board,piece,args.cell);
      if(!spots.length) return;
      const board=[...state.board], pieces=[...state.pieces];
      spots.forEach(index=>{board[index]=figures.indexOf(piece)%5+1;});
      const full=lines.filter(line=>line.every(index=>board[index]));
      full.flat().forEach(index=>{board[index]=0;});
      pieces[args.piece]=null;
      const next={...state,board,pieces,points:state.points+spots.length+full.length*10};
      if(!pieces.some(Boolean)) setState({...next,phase:"question"});
      else setState(pieces.some(item=>item&&indexes.some(index=>cells(board,item,index).length))?next:close(next));
    } else if(action==="swap"&&state.board&&nearby(args.first,args.second)) {
      let board=swap(state.board,args.first,args.second), removed=matches(board);
      if(!removed.size) {
        await present?.({signal:"invalid"});
        setState({...state,signal:"invalid"});
        return;
      }
      let earned=0;
      const cascades=[];
      const steps: GemStep[] = [];
      while(removed.size) {
        steps.push({board:[...board],removed:[...removed]});
        cascades.push(removed.size);
        earned+=10*removed.size;
        pending.current+=[...removed].filter(key=>board[key]>=5).length;
        for(let col=0;col<8;col++) {
          const column=indexes.filter(i=>i%8===col);
          const keep=column.filter(i=>!removed.has(i)).map(i=>board[i]);
          const refill=Array.from({length:8-keep.length},()=>color()+(++spawned.current%5===0?5:0));
          [...refill,...keep].forEach((value,i)=>{board[column[i]]=value;});
        }
        removed=matches(board);
      }
      const shuffled=!available(board);
      if(shuffled) board=gems();
      const moves=(state.moves??0)-1;
      const next={...state,board,moves,points:state.points+earned,signal:"cascade" as const,cascades,shuffled};
      await present?.({signal:"cascade",gem_steps:steps});
      setState(pending.current?{...next,phase:"question"}:moves===0?close(next):next);
    } else if(action==="pick"||action==="answer") {
      const correct=options[args.target]===pool[question%pool.length]?.back;
      const next={...state,mistakes:state.mistakes+Number(!correct),signal:correct?"correct" as const:"wrong" as const};
      setQuestion(question+1);
      if(mode==="orbit") setState({...next,points:Math.max(0,next.points+(correct?100:-25))});
      if(mode==="blocks"&&correct) setState({...next,phase:"play",pieces:nextPieces()});
      if(mode==="blocks"&&!correct) setState(next);
      if(mode==="gems") {
        pending.current--;
        const moves=(state.moves??0)+(correct?2:0);
        const moved={...next,moves};
        setState(pending.current?moved:moves===0?close(moved):{...moved,phase:"play"});
      }
    }
  };
  if(pool.length<2) return <p>{t("Za mało kart do gry.", "Too few cards for this game.")}</p>;
  const display={...state,question:{number:question,prompt:pool[question%pool.length].front,options}};
  return <section className={mode==="gems" ? "offline-gem-game" : "panel"}>
    {(mode!=="gems" || state.phase==="done") &&
      <p>{state.points} {t("pkt", "pts")}{state.moves!==null && " · "+state.moves+" "+t("ruchów","moves")}</p>}
    {state.phase==="done" ? <p role="status">{t("Koniec gry", "Game over")}</p>
      : <SharedGame state={display} t={t} locked={false} send={send} />}
    {fault && <p role="alert">{fault}</p>}
  </section>;
}
