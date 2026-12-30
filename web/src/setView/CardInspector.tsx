import { useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useCardSwipe } from "../accessibility";
import { CardAudio, DiagramPractice, Picture, Rich, CardFace, SwipeHint, type CardMotion, type Side } from "../cardMedia";
import RecallLink from "../imageRecall/RecallLink";
import { visibleSide } from "../flashcardDirection";
import { hasFeature, type Settings } from "../api";
import type { Translate } from "../i18n";
import type { CardResult, CardRow, SetOverview } from "./types";

export function CardInspector({ set, card, row, previous, next, matched, answer, go, t, settings,
  practice, revealed, onReveal, onReview, reviewDisabled, mediaEnabled }:{
  set:SetOverview;card:CardResult["card"];row:CardRow;matched:number;answer:Side;
  go:(step:number)=>void;t:Translate;settings:Settings;
  previous:boolean;next:boolean;practice:boolean;revealed:boolean;onReveal:()=>void;
  onReview:()=>void;reviewDisabled:boolean;mediaEnabled:boolean;
}){
  const [flipped,setFlipped]=useState(false),[motion,setMotion]=useState<CardMotion>(),[boundary,setBoundary]=useState("");
  const mediaSlot=useRef<HTMLDivElement>(null);
  const side=visibleSide(answer,practice?revealed:flipped),media=card.options?.media?.[side];
  useLayoutEffect(()=>{
    const node=mediaSlot.current;
    return ()=>{node?.querySelectorAll("audio").forEach(audio=>audio.pause());};
  },[side,mediaEnabled]);
  function move(step:number){
    if(step<0?!previous:!next){setBoundary(step<0?t("Pierwsza fiszka.","First card."):t("Ostatnia fiszka.","Last card."));return;}
    go(step);
  }
  const {consumeClick,...swipe}=useCardSwipe(true,move);
  return <section className="panel set-inspector flashcards" aria-label={t("Podgląd fiszki","Card preview")}>
    <div className="set-list-heading"><h2>{t("Podgląd","Preview")} · {row.number}</h2><span>{row.result_position} / {matched}</span></div>
    <button className="flashcard" data-browse-swipe {...swipe} data-side={side}
      aria-label={practice?(revealed?t("Ukryj odpowiedź na fiszce","Hide answer on card"):t("Odsłoń odpowiedź na fiszce","Reveal answer on card"))+" "+row.number:undefined}
      aria-describedby={practice?"set-visible-face":"set-flip-hint"}
      onClick={event=>{if(consumeClick(event.detail))return;setBoundary("");
        if(practice){onReveal();return;}
        setMotion({kind:"flip",target:card.id+visibleSide(answer,!flipped)});setFlipped(!flipped);}}
      onKeyDown={event=>{if(event.key==="ArrowLeft"||event.key==="ArrowRight"){event.preventDefault();move(event.key==="ArrowLeft"?-1:1);}}}>
      <CardFace id="set-visible-face" text={card[side]} identity={card.id+side} motion={practice?undefined:motion}/>
    </button>
    {!practice&&<p className="muted" id="set-flip-hint">{t("Kliknij kartę lub naciśnij spację, aby ją odwrócić.","Click the card or press Space to flip it.")}</p>}
    <span role="status">{boundary}</span><SwipeHint t={t}/>
    <div className="card-controls">
      <button disabled={!previous} onClick={()=>move(-1)}>{t("Poprzednia","Previous")}</button>
      {practice&&revealed&&<button disabled={reviewDisabled} onClick={onReview}>{t("Dodaj do powtórki","Add for review")}</button>}
      <button disabled={!next} onClick={()=>move(1)}>{practice?t("Dalej","Next"):t("Następna","Next")}</button>
    </div>
    {mediaEnabled&&<div className="set-card-media" key={card.id+side} ref={mediaSlot}>
      {media?.image&&<Picture media={media} t={t}/>}
      <CardAudio card={card} side={side} t={t} settings={settings} defaultLanguage={set.default_language}/>
      {media?.image && !!media.regions?.length && hasFeature(settings.capabilities, "image_recall") &&
        <RecallLink card={card.id} side={side} t={t} />}
      {!practice&&media?.regions?.length?<DiagramPractice media={media} t={t}/>:null}
    </div>}
    {!practice&&card.options?.hint&&!flipped&&<details><summary>{t("Podpowiedź","Hint")}</summary><Rich text={card.options.hint}/></details>}
    {!practice&&card.options?.explanation&&flipped&&<details><summary>{t("Wyjaśnienie","Explanation")}</summary><Rich text={card.options.explanation}/></details>}
    {!practice&&hasFeature(settings.capabilities,"documents")&&card.origins?.map((origin,i)=>origin.missing?
      <span key={i}>{t("Brak pierwotnego fragmentu dokumentu","Original document fragment missing")}</span>:
      <Link key={i} to={"/documents/"+origin.document+(origin.start===null?"":"?start="+origin.start+"&end="+origin.end+"&revision="+origin.revision)+"#"+origin.fragment}>
        {t("Fragment źródłowy","Source fragment")} · {origin.page+1}
      </Link>)}
  </section>;
}
