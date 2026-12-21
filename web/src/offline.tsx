import { ConfirmDialog, useCardSwipe } from "./accessibility";
import { SaveStatus } from "./pageStatus";
import "./workspaceModules.css";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Material, type Settings } from "./api";
import { AudioClip, Picture, Rich, CardFace, SwipeHint, type CardMotion } from "./cardMedia";
import { OfflineGame } from "./offlineGames";
import { BlockModeSelect, GameTutorial, OrbitModeSelect, OrbitPaceSelect, type GameState, type OrbitMode } from "./games";
import type { BlockMode } from "./blockModes";
import { grade, type LocalQuestion } from "./offlineRules";
import { visibleSide } from "./flashcardDirection";
import { addEvent, checkPack, download, packs, privateOffline, removePack, resolveRating, syncPack, type Pack } from "./offlineStore";
import { lockVault, unlockVault, vaultContext } from "./offlineVault";
import type { Translate } from "./i18n";

type Props = {t:Translate};
type Mode = "browse"|"review"|"learn"|"write"|"dictation"|"test"|"edit"|"pairs"|"orbit"|"blocks"|"gems";
const names:Record<Mode,[string,string]> = {
  browse:["Fiszki","Flashcards"], review:["Powtórki FSRS","FSRS reviews"], learn:["Ucz się","Learn"],
  write:["Pisanie","Writing"], dictation:["Dyktando","Dictation"], test:["Prywatny test","Private test"],
  edit:["Szkic zmian","Editing draft"],pairs:["Pary","Pairs"],orbit:["Orbity","Orbits"],blocks:["Klocki","Blocks"],gems:["Klejnoty","Gems"],
};
const games=["pairs","orbit","blocks","gems"] as const;
const megabytes=(bytes:number)=>(bytes/1024**2).toFixed(2)+" MiB";
const fault=(error:unknown)=>error instanceof Error?error.message:String(error);

function OfflineQuestion({question,source,submit,busy,t}:Props & {question:LocalQuestion;source:(id:string)=>string;
  submit:(answer:unknown)=>void;busy:boolean}) {
  const [answer,setAnswer]=useState("");
  return <section className="panel catalog-form">
    <Rich text={question.prompt} />
    {question.audio && <AudioClip clip={question.audio} source={source} />}
    {question.image && <Picture media={question.image} t={t} source={source} practice={question.type==="diagram"}
      select={question.type==="diagram"&&!busy?id=>submit([id]):undefined} />}
    {question.type==="diagram" ? question.image?.regions?.map((row,index)=><button key={row.id} disabled={busy} onClick={()=>submit([row.id])}>
      {t("Obszar","Region")} {index+1}</button>)
      : question.choices?.length ? question.choices.map(row=><button key={row.id} disabled={busy} onClick={()=>submit([row.id])}>
        {row.image?<img width={128} alt={t("Wariant obrazka","Image choice")} src={source(row.image)} />:row.label}</button>)
      : <form className="catalog-form" onSubmit={event=>{event.preventDefault();submit(answer);}}>
        <label>{t("Odpowiedź","Answer")}<input value={answer} maxLength={4000} onChange={event=>setAnswer(event.target.value)} required /></label>
        <button disabled={busy}>{t("Zapisz odpowiedź","Save answer")}</button>
      </form>}
  </section>;
}

function Reader({pack,update,t,settings}:Props & {pack:Pack;update:(value:Pack)=>void;settings?: Settings}) {
  const [mode,setMode]=useState<Mode>("browse");
  const [pairTraining,setPairTraining] = useState(false);
  const [blockMode, setBlockMode] = useState<BlockMode>("classic");
  const [orbitPace, setOrbitPace] = useState<"free" | "adaptive">(pack.orbitTraining?.state.settings.orbit_pace ?? "free");
  const [orbitMode, setOrbitMode] = useState<OrbitMode>("timed");
  const [index,setIndex]=useState(0);
  const [flip,setFlip]=useState(false);
  const [motion,setMotion]=useState<CardMotion>();
  const [answerSide,setAnswerSide]=useState<"front"|"back">("back");
  const side=visibleSide(answerSide,flip);
  const [error,setError]=useState("");
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  const [draft,setDraft]=useState<{front:string;back:string}|null>(null);
  const [testEnds,setTestEnds]=useState(0);
  const [countdown,setCountdown]=useState(0);
  const [score,setScore]=useState(0);
  const [minutes,setMinutes]=useState(10);
  const start=useRef(performance.now());
  const initial=useRef(Math.max(pack.elapsed,Math.min(366*86400,Math.floor(Date.now()/1000)-pack.issued_at)));
  const time=()=>initial.current+Math.max(0,Math.floor((performance.now()-start.current)/1000));
  const urls=useMemo(()=>Object.fromEntries(Object.entries(pack.blobs).map(([id,blob])=>[id,URL.createObjectURL(blob)])),[pack.id]);
  useEffect(()=>()=>Object.values(urls).forEach(url=>URL.revokeObjectURL(url)),[urls]);
  useEffect(()=>{
    if(!testEnds||mode!=="test") return;
    const timer=setInterval(()=>setCountdown(Math.max(0,Math.ceil((testEnds-performance.now())/1000))),250);
    return ()=>clearInterval(timer);
  },[mode,testEnds]);
  const source=(id:string)=>urls[id]??"";
  const at=pack.issued_at+time();
  const review=pack.cards.filter(card=>{
    const memory=pack.localMemory[card.id];
    return memory ? Date.parse(memory.due)/1000<=at : pack.reserved.includes(card.id)&&at<pack.reservation_ends&&Date.now()/1000<pack.reservation_ends;
  });
  const card=mode==="review"?review[index%Math.max(1,review.length)]:pack.cards[index%Math.max(1,pack.cards.length)];
  const pool=Object.entries(pack.questions).filter(([id])=>mode==="write" ? /^(written|formula|number):/.test(id)
    : mode==="dictation" ? id.startsWith("dictation:") : mode==="test" ? /^(written|choice|diagram|image-choice):/.test(id)
      : /^(choice|written|diagram|image-choice):/.test(id));
  const question=index<pool.length?pool[index]:null;
  async function save(input:Parameters<typeof addEvent>[1], gameResult?:GameState) {
    setBusy(true);setError("");
    try {const value=await addEvent(pack.id,input,time(),gameResult); update(value); return true;}
    catch(failure){setError(fault(failure));return false;}
    finally {setBusy(false);}
  }
  function choose(value:Mode) {setMode(value);setIndex(0);setFlip(false);setDraft(null);setMessage("");setTestEnds(0);setScore(0);}
  function move(amount:number) {
    const next=Math.max(0,index+amount);
    if(mode==="browse") { if(next===index || next>=pack.cards.length) return;
      setMotion({kind:amount>0?"next":"previous",target:pack.cards[next].id+visibleSide(answerSide,false)}); }
    setIndex(next);setFlip(false);setDraft(null);
  }
  const {consumeClick,...swipe}=useCardSwipe(mode==="browse"&&!busy,step=>{if(index+step<0 || index+step>=pack.cards.length)setMessage(step>0?t("Ostatnia fiszka.","Last card."):t("Pierwsza fiszka.","First card."));else {setMessage("");move(step);}});
  const pickedGame=games.find(game=>game===mode);
  if(pack.kind==="document") return <article className="panel">
    <h2>{pack.title}</h2>{pack.paragraphs.map(item=><Rich key={item.id} text={item.text} />)}
  </article>;
  return <>
    <label>{t("Tryb pracy","Study mode")}<select value={mode} onChange={event=>choose(event.target.value as Mode)}>
      {Object.entries(names).map(([key,title])=><option key={key} value={key}>{t(title[0],title[1])}</option>)}
    </select></label>
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    {pickedGame === "pairs" && <label><input type="checkbox" checked={pairTraining} onChange={event=>setPairTraining(event.target.checked)} />{t("Trening z wyjaśnieniami","Practice with explanations")}</label>}
    {pickedGame === "blocks" && <BlockModeSelect daily value={blockMode} t={t} change={setBlockMode} />}
    {pickedGame === "orbit" && <OrbitModeSelect value={orbitMode} t={t} change={setOrbitMode} />}
    {pickedGame === "orbit" && orbitMode === "training" && !pack.orbitTraining?.state.study_summary?.answered &&
      <OrbitPaceSelect t={t} value={orbitPace} change={setOrbitPace} />}
    {pickedGame && <GameTutorial key={pickedGame} game={pickedGame} t={t} />}
    {pickedGame && <OfflineGame key={pickedGame === "blocks" ? blockMode : pickedGame === "orbit" ? orbitMode + (orbitMode === "training" ? orbitPace : "") : pickedGame + String(pairTraining)}
      pairTraining={pairTraining} pack={pack} mode={pickedGame} t={t} blockMode={blockMode} orbitMode={orbitMode} orbitPace={orbitPace} update={update}
      hideTime={settings?.local.hide_time ?? settings?.global.hide_time ?? pack.gameDisplay?.hideTime}
      reduceMotion={settings?.local.reduce_motion ?? settings?.global.reduce_motion ?? pack.gameDisplay?.reduceMotion}
      finish={result=>save({kind:"game",game:pickedGame,points:result.points,
        ...(pickedGame === "blocks" ? { block_mode: blockMode } : {}),
        ...(pickedGame === "orbit" && orbitMode === "training" ? { orbit_mode: orbitMode } : {})}, result)} />}
    {(mode==="browse"||mode==="review")&&card && <section className="panel catalog-form">
      <label>{t("Kierunek","Direction")} <select disabled={busy} value={answerSide} onChange={event=>{setAnswerSide(event.target.value==="front"?"front":"back");setFlip(false);}}>
        <option value="back">{t("Pojęcie → definicja","Term → definition")}</option><option value="front">{t("Definicja → pojęcie","Definition → term")}</option>
      </select></label>
      <button className="flashcard" data-browse-swipe={mode==="browse"||undefined} {...swipe} data-side={side} onClick={event=>{if(consumeClick(event.detail))return;setMotion({kind:"flip",target:card.id+visibleSide(answerSide,!flip)});setFlip(!flip);}}>
        <CardFace text={card[side]} identity={card.id+side} motion={motion} />
      </button>
      {(() => {const media=card.options?.media?.[side];return media&&<>
        {media.image&&source(media.image)&&<Picture media={media} t={t} source={source} />}
        {media.audio&&source(media.audio.digest)&&<AudioClip clip={media.audio} source={source} />}
      </>;})()}
      {mode==="review"&&flip&&<div className="form-actions">
        {[t("Powtórz","Again"),t("Trudne","Hard"),t("Dobrze","Good"),t("Łatwe","Easy")].map((label,index)=>
          <button key={label} disabled={busy} onClick={()=>void save({kind:"rating",card:card.id,rating:index+1,answer_side:answerSide})
            .then(ok=>{if(ok)setFlip(false);})}>{label}</button>)}
      </div>}
      {mode==="browse"&&<SwipeHint t={t}/>}
      {mode==="browse"&&<div className="form-actions"><button onClick={()=>move(-1)} disabled={index<=0}>{t("Poprzednia","Previous")}</button>
        <button onClick={()=>move(1)} disabled={index>=pack.cards.length-1}>{t("Następna","Next")}</button></div>}
    </section>}
    {mode==="review"&&!card&&<p>{t("Brak powtórek i nowych kart z rezerwacji.","No due reviews or reserved new cards.")}</p>}
    {mode==="test"&&!testEnds&&<section className="panel catalog-form">
      <label>{t("Czas w minutach","Minutes")}<input type="number" min={1} max={120} value={minutes} onChange={event=>setMinutes(Number(event.target.value))} /></label>
      <button disabled={!pool.length||minutes<1||minutes>120} onClick={()=>{setCountdown(minutes*60);setTestEnds(performance.now()+minutes*60000);}}>{t("Rozpocznij test","Start test")}</button>
    </section>}
    {mode==="test"&&!!testEnds&&<p role="status">{countdown}s · {index}/{pool.length}</p>}
    {(["learn","write","dictation"].includes(mode)||mode==="test"&&testEnds>0&&countdown>0)&&question&&
      <OfflineQuestion key={question[0]} question={question[1]} source={source} busy={busy} t={t} submit={answer=>{
        const evaluated=grade(question[1],answer);
        void save({kind:"answer",question:question[0],answer}).then(ok=>{
          if(!ok)return;
          setScore(value=>value+Number(evaluated.correct));
          if(mode!=="test") setMessage(evaluated.pending?t("Do samooceny","Needs self-review"):evaluated.correct?
            t("Poprawna odpowiedź","Correct answer"):t("Oczekiwana odpowiedź","Expected answer")+" · "+question[1].model);
          move(1);
        });
      }} />}
    {((mode==="test"&&testEnds>0&&(countdown===0||!question))||["learn","write","dictation"].includes(mode)&&!question)&&
      <p role="status">{pool.length?t("Wynik","Score")+" · "+score+"/"+pool.length:t("Brak pytań dla tego trybu.","There are no questions for this mode.")}</p>}
    {mode==="edit"&&card&&<form className="panel catalog-form" onSubmit={event=>{
      event.preventDefault();const value=draft??{front:card.front,back:card.back};
      void save({kind:"draft",card:card.id,draft:value}).then(ok=>{if(ok)setMessage(t("Szkic zapisany","Draft saved"));});
    }}>
      <label>{t("Karta","Card")}<select value={card.id} onChange={event=>{setIndex(pack.cards.findIndex(item=>item.id===event.target.value));setDraft(null);}}>
        {pack.cards.map(item=><option key={item.id} value={item.id}>{item.front.slice(0,70)}</option>)}</select></label>
      <label>{t("Przód","Front")}<textarea value={draft?.front??card.front} maxLength={4000}
        onChange={event=>setDraft({front:event.target.value,back:draft?.back??card.back})} /></label>
      <label>{t("Tył","Back")}<textarea value={draft?.back??card.back} maxLength={4000}
        onChange={event=>setDraft({front:draft?.front??card.front,back:event.target.value})} /></label>
      <button disabled={busy}>{t("Zapisz szkic","Save draft")}</button>
    </form>}
  </>;
}

export function OfflinePage({t}:Props) {
  const privateMode = privateOffline();
  const [unlocked, setUnlocked] = useState(!privateMode || !!vaultContext());
  const [checked, setChecked] = useState(!privateMode);
  const [signInRequired, setSignInRequired] = useState(false);
  const [items,setItems]=useState<Pack[]>([]);
  const [online,setOnline]=useState<{sets:Material[];settings:Settings}|null>(null);
  const [selected,setSelected]=useState("");
  const [integrity,setIntegrity]=useState<{id:string;result:Awaited<ReturnType<typeof checkPack>>}|null>(null);
  const [progress,setProgress]=useState("");
  const [discard,setDiscard]=useState<Pack|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const pack=items.find(item=>item.id===selected);
  useEffect(()=>{setDiscard(null);setProgress("");},[selected,unlocked]);
  const update=useCallback((value:Pack)=>setItems(current=>[...current.filter(item=>item.id!==value.id),value]),[]);
  useEffect(()=>{
    void packs().then(setItems).catch(reason=>setError(fault(reason)));
    const check=async()=>{
      if(!navigator.onLine){setOnline(null);setChecked(true);return;}
      try {
        // A failed login must not reload the offline shell.
        const response=await fetch("/api/v1/preferences",{signal:AbortSignal.timeout(3500)});
        if(!response.ok){
          setOnline(null);
          if (privateMode && response.status === 401) {
            setSignInRequired(true);
            lockVault(); setUnlocked(false); setItems([]); setSelected("");
          }
          return;
        }
        const settings=await response.json() as Settings;
        setSignInRequired(false);
        const vault = vaultContext();
        if (privateMode && vault && vault.account !== settings.installation_id) {
          lockVault(); setUnlocked(false); setItems([]); setSelected("");
        }
        const sets=settings.role==="edit"?await api<Material[]>("library"):[];
        setOnline({settings,sets});
      }catch{setOnline(null);setSignInRequired(false);}
      finally { setChecked(true); }
    };
    void check();
    window.addEventListener("online",check);
    window.addEventListener("offline",check);
    const timer=setInterval(check,12000);
    return ()=>{clearInterval(timer);window.removeEventListener("online",check);window.removeEventListener("offline",check);};
  },[privateMode]);
  async function run(action:()=>Promise<void>) {
    if(busy)return;
    setBusy(true);setError("");
    try{await action();}catch(reason){setError(fault(reason));}finally{setBusy(false);}
  }
  return <main className="room-guest">
    <h1 id="page-title" tabIndex={-1}>{t("Nauka offline","Offline study")}</h1>
    <Link to="/">{t("LernBetter w LAN","LernBetter on the LAN")}</Link>
    {error&&<p role="alert">{error}</p>}
    {privateMode && !checked && <p role="status">{t("Sprawdzam dostęp do konta…", "Checking account access…")}</p>}
    {privateMode && signInRequired && <p>{t("Zaloguj się, aby otworzyć pakiety na tym koncie.",
      "Sign in to open this account's packs.")} <Link to="/">{t("Logowanie", "Sign in")}</Link></p>}
    {privateMode && checked && !signInRequired && !unlocked && <form className="panel catalog-form" onSubmit={event => {
      event.preventDefault();
      const form = event.currentTarget;
      const phrase = String(new FormData(form).get("phrase") ?? "");
      form.reset();
      void run(async () => {
        await unlockVault(online?.settings.installation_id, phrase);
        setItems(await packs()); setUnlocked(true);
      });
    }}>
      <label>{t("Osobne hasło offline", "Separate offline password")}<input name="phrase" type="password" autoComplete="off" maxLength={128} required /></label>
      <button disabled={busy}>{t("Odblokuj pakiety", "Unlock packs")}</button>
      <p>{t("Przy pierwszym włączeniu ustaw osobne hasło od 12 znaków. Odłączenie dostępu z panelu nie usuwa pakietu z urządzenia bez sieci.",
        "When enabling offline study, set a separate password of at least 12 characters. Remote revocation cannot erase a disconnected pack.")}</p>
    </form>}
    {privateMode && unlocked && <button onClick={() => {
      lockVault(); setUnlocked(false); setItems([]); setSelected("");
    }}>{t("Zablokuj pakiety", "Lock packs")}</button>}
    {unlocked && online?.settings.role==="edit"&&<form className="panel catalog-form" onSubmit={event=>{
      event.preventDefault();
      const id=String(new FormData(event.currentTarget).get("material"));
      void run(async()=>{const result=await download(online.settings,id);update(result);setSelected(result.id);setIntegrity({id:result.id,result:await checkPack(result)});});
    }}>
      <p>{t("Używaj zaufanego urządzenia. Przeglądarka może usunąć pobrane dane. Cofnięcie dostępu nie usuwa odłączonej kopii.",
        "Use a trusted device. The browser can delete downloads. Revoking access does not erase disconnected copies.")}</p>
      <label>{t("Materiał","Material")}<select name="material" required defaultValue=""><option value="">{t("Wybierz","Choose")}</option>
        {online.sets.filter(item=>item.kind==="set"||item.kind==="document").map(item=><option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
      <button className="primary" disabled={busy}>{t("Pobierz na urządzenie","Download to device")}</button>
    </form>}
    <section className="panel catalog-form"><h2>{t("Pobrane","Downloads")}</h2><ul>{items.map(item=><li key={item.id}>
      <button onClick={()=>setSelected(item.id)}>{item.title}</button> · {megabytes(item.bytes)} · {t("Kompletny","Complete")}
      {" · "+(item.synced?new Date(item.synced).toLocaleString():t("Bez synchronizacji","Not synchronized"))}
      {" · "+item.events.length+" "+t("w kolejce","queued")}
    </li>)}</ul></section>
    {pack&&<>
      <div className="form-actions">
        <button disabled={busy||online?.settings.role!=="edit"} onClick={()=>void run(async()=>{try{update(await syncPack(pack,message=>window.confirm(message),(done,total)=>setProgress(done+"/"+total)));}finally{setItems(await packs());}})}>{t("Synchronizuj","Sync")}</button>
        <button disabled={busy} onClick={()=>void run(async()=>{const latest=(await packs()).find(item=>item.id===pack.id);if(latest){update(latest);setDiscard(latest);}})}>{t("Usuń z urządzenia","Remove from device")}</button>
      </div>
      {pack.outcomes.filter(item=>item.status==="conflict"||item.status==="changed"||item.status==="draft").map(item=><section className="panel" key={item.id}>
        <p>{item.status==="conflict"?t("Konflikt powtórki FSRS","FSRS rating conflict"):item.status==="draft"?t("Szkic zsynchronizowany","Draft synchronized"):t("Zachowano bez nadpisania nowszych danych","Saved without overwriting newer data")}</p>
        {item.draft&&<p>{item.draft.front} · {item.draft.back}</p>}
        {item.status==="conflict"&&<>
          <p>{item.online_due} · {item.offline_due}</p>
          {(["online","offline"] as const).map(choice=><button key={choice} disabled={busy||!online}
            onClick={()=>void run(async()=>update(await resolveRating(pack,item.id,choice)))}>{choice==="online"?
              t("Zachowaj ocenę z serwera","Keep server rating"):t("Użyj oceny lokalnej","Use offline rating")}</button>)}
        </>}
      </section>)}
      <div className="panel"><button disabled={busy} onClick={()=>void run(async()=>setIntegrity({id:pack.id,result:await checkPack(pack)}))}>{t("Sprawdź gotowość offline","Check offline readiness")}</button>
      <SaveStatus t={t} phase={busy&&progress?"sending":pack.events.length?"local":pack.synced?"saved":undefined}/>
      {progress && <p role="status">{t("Potwierdzone próby","Confirmed events")}: {progress}</p>}
      {integrity?.id===pack.id && <p role="status">{t("Brakujące pliki","Missing files")}: {integrity.result.missing}; {t("Aplikacja offline","Offline shell")}: {integrity.result.shell.complete?t("gotowa","ready"):t("niepotwierdzona","unverified")} ({integrity.result.shell.version}); {t("Rezerwacja nowych powtórek","New review reservation")}: {integrity.result.expired?t("wygasła","expired"):t("ważna","valid")}</p>}</div>
      {discard?.id===pack.id && <ConfirmDialog request={{title:t("Usunąć kopię z tego urządzenia?","Remove copy from this device?"),consequence:<><p>{t("Próby","Attempts")}: {discard.events.filter(item=>item.kind!=="draft").length} · {t("Szkice","Drafts")}: {discard.events.filter(item=>item.kind==="draft").length} · {t("Konflikty","Conflicts")}: {discard.outcomes.filter(item=>item.status==="conflict").length}</p><p>{t("Dane zapisane na serwerze pozostaną. Niewysłane dane zostaną utracone.","Server data stays. Unsent work will be lost.")}</p></>,accept:t("Trwale usuń kopię","Permanently remove copy"),cancel:t("Anuluj","Cancel")}} onCancel={()=>setDiscard(null)}
        extra={online?.settings.role==="edit"&&<button disabled={busy} onClick={()=>void run(async()=>{setDiscard(null);try{update(await syncPack(discard,message=>window.confirm(message),(done,total)=>setProgress(done+"/"+total)));}finally{setItems(await packs());}})}>{t("Najpierw synchronizuj","Sync first")}</button>}
        onConfirm={()=>void run(async()=>{try{await removePack(discard);setSelected("");}finally{setDiscard(null);setItems(await packs());}})}/> }
      <Reader key={pack.id} {...{pack,update,t}} settings={online?.settings} />
    </>}
  </main>;
}
