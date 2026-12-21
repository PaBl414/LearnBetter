import { useEffect, useState, type ReactNode } from "react";
import type { Translate } from "./i18n";
export function RoundProgress({ completed, total, current, t }: { completed:number; total:number; current?:number; t:Translate }) {
  const count=Math.max(0,Math.min(total,completed));
  return <div className="round-progress"><span>{current!==undefined&&total>0?t("Pytanie","Question")+" "+current+" "+t("z","of")+" "+total+" · ":""}{t("Ukończone", "Completed")} {count}{total>0?"/"+total:""}</span>
    {total>0&&<div role="progressbar" aria-label={t("Postęp rundy","Round progress")} aria-valuemin={0} aria-valuemax={Math.max(1,total)} aria-valuenow={count}
      className="round-track" data-segmented={total>0&&total<=12}>
      {total<=12 ? Array.from({length:Math.max(0,total)},(_,i)=><span key={i} data-state={i<count?"done":i+1===current?"current":"waiting"} />)
        : <span className="round-fill" style={{width:100*count/total+"%"}} />}
    </div>}
  </div>;
}
export function FeedbackHeading({ result, fresh, children }: {result:"correct"|"partial"|"wrong";fresh?:boolean;children:ReactNode}) {
  const [animate,setAnimate]=useState(Boolean(fresh&&result==="correct"));
  useEffect(()=>{if(!fresh||result!=="correct")setAnimate(false);else {setAnimate(true);const timer=window.setTimeout(()=>setAnimate(false),160);return ()=>clearTimeout(timer);}},[fresh,result]);
  return <h2 className="feedback-heading" data-fresh={animate||undefined}><span aria-hidden="true" className="feedback-symbol" data-result={result}>{result==="correct"?"✓":result==="partial"?"…":"↻"}</span><span>{children}</span></h2>;
}
