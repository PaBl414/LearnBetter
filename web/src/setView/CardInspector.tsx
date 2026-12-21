import { useState } from "react";
import { Link } from "react-router-dom";
import { useCardSwipe } from "../accessibility";
import { CardAudio, DiagramPractice, Picture, Rich, CardFace, SwipeHint, type CardMotion, type Side } from "../cardMedia";
import { visibleSide } from "../flashcardDirection";
import { hasFeature, type Settings } from "../api";
import type { Translate } from "../i18n";
import type { CardResult, CardRow, SetOverview } from "./types";

export function CardInspector({ set, card, row, matched, answer, go, t, settings }:{
  set:SetOverview;card:CardResult["card"];row:CardRow;matched:number;answer:Side;
  go:(step:number)=>void;t:Translate;settings:Settings;
}){
  const [flipped,setFlipped]=useState(false),[motion,setMotion]=useState<CardMotion>(),[boundary,setBoundary]=useState("");
  const side=visibleSide(answer,flipped),media=card.options?.media?.[side];
  const previous=row.result_position>1,next=row.result_position<matched;
  function move(step:number){
    if(step<0?!previous:!next){setBoundary(step<0?t("Pierwsza fiszka.","First card."):t("Ostatnia fiszka.","Last card."));return;}
    go(step);
  }
  const {consumeClick,...swipe}=useCardSwipe(true,move);
  return <section className="panel set-inspector flashcards" aria-label={t("Podgląd fiszki","Card preview")}>
    <div className="set-list-heading"><h2>{t("Podgląd","Preview")} · {row.number}</h2><span>{row.result_position} / {matched}</span></div>
    <button className="flashcard" data-browse-swipe {...swipe} data-side={side} aria-describedby="set-flip-hint"
      onClick={event=>{if(consumeClick(event.detail))return;setBoundary("");setMotion({kind:"flip",target:card.id+visibleSide(answer,!flipped)});setFlipped(!flipped);}}
      onKeyDown={event=>{if(event.key==="ArrowLeft"||event.key==="ArrowRight"){event.preventDefault();move(event.key==="ArrowLeft"?-1:1);}}}>
      <CardFace text={card[side]} identity={card.id+side} motion={motion}/>
    </button>
    <p className="muted" id="set-flip-hint">{t("Kliknij kartę lub naciśnij spację, aby ją odwrócić.","Click the card or press Space to flip it.")}</p>
    <span role="status">{boundary}</span><SwipeHint t={t}/>
    <div className="card-controls">
      <button disabled={!previous} onClick={()=>move(-1)}>{t("Poprzednia","Previous")}</button>
      <button disabled={!next} onClick={()=>move(1)}>{t("Następna","Next")}</button>
    </div>
    {media?.image&&<Picture key={card.id+side} media={media} t={t}/>}
    <CardAudio key={card.id+side} card={card} side={side} t={t} settings={settings} defaultLanguage={set.default_language}/>
    {media?.regions?.length?<DiagramPractice key={card.id+side} media={media} t={t}/>:null}
    {card.options?.hint&&!flipped&&<details><summary>{t("Podpowiedź","Hint")}</summary><Rich text={card.options.hint}/></details>}
    {card.options?.explanation&&flipped&&<details><summary>{t("Wyjaśnienie","Explanation")}</summary><Rich text={card.options.explanation}/></details>}
    {hasFeature(settings.capabilities,"documents")&&card.origins?.map((origin,i)=>origin.missing?
      <span key={i}>{t("Brak pierwotnego fragmentu dokumentu","Original document fragment missing")}</span>:
      <Link key={i} to={"/documents/"+origin.document+(origin.start===null?"":"?start="+origin.start+"&end="+origin.end+"&revision="+origin.revision)+"#"+origin.fragment}>
        {t("Fragment źródłowy","Source fragment")} · {origin.page+1}
      </Link>)}
  </section>;
}
