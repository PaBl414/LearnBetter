import "./workspaceModules.css";
import { randomUUID } from "./uuid";
import type { MoveEffect, PresentMove } from "./gameMoves";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, HttpError, envelope, type Material, type Settings } from "./api";
import { AudioClip, Picture, Rich, type Clip, type Media } from "./cardMedia";
import { BlockModeSelect, SharedGame, type GameState } from "./games";
import { BlockResult } from "./blockResult";
import { GameStudyResult, type StudyResult } from "./gameStudyResult";
import type { BlockMode } from "./blockModes";
import type { Translate } from "./i18n";

type Props = { settings: Settings; t: Translate; offline: boolean };
type Group = { id: string; name: string; coauthor: number; folders: {id: string; name: string}[];
  sets: {id: string; title: string; folder_id?: string; cards?: {front:string;back:string}[]}[] };
type GroupReport = {
  summary?: { participants: number; attempts: number; correct: number } | null;
  activities: {code:string;participant:string;title:string;name:string;attempts:number;correct:number;
    seconds:number;points:number;finished:boolean}[];
  concepts: {question:string;attempts:number;correct:number}[];
};
type Member = { id: string; name: string; team?: string; membership: string; online: boolean; ready?: boolean;
  reserved: number; points: number; position: number; streak: number };
type Question = { prompt: string; type: string; image?: Media; audio?: Clip; choices?: { id: string; label?: string; image?: string }[] };
type Room = { code: string; title: string; status: string; mode: string; membership?: string; me?: string;
  group_membership?: { report: boolean };
  members?: Member[]; locked: boolean; coauthor?: boolean; teams?: string[]; winner?: string; turn: number; scores?: Record<string, number>;
  server_time: number; round_ends: number | null; allowed?: string[] | null; question?: Question; game?: GameState;
  block_result?: Pick<GameState, "board" | "pieces" | "errors" | "block_history">;
  game_summary?: StudyResult;
  card?: { prompt: string; answer: string; media: { front?: Media; back?: Media } }; personal?: {
    position: number; points: number; streak: number; finished: boolean; last: boolean | null };
  poll?: { id: string; prompt: string; choices: string[]; open: boolean; totals?: number[]; voted?: boolean; discussion?: string };
  mistakes?: { question: string; errors: number }[] };
const modes = {
  flashcards: ["Fiszki", "Flashcards"], learn: ["Ucz się", "Learn"], test: ["Test", "Test"], pairs: ["Pary", "Pairs"],
  orbit: ["Orbity indywidualne", "Solo Orbits"], blocks: ["Klocki", "Blocks"], gems: ["Klejnoty", "Gems"],
  race: ["Wyścig indywidualny", "Individual race"], teams: ["Wyścig drużynowy", "Team race"], orbits: ["Orbity grupowe", "Group Orbits"],
} as const;
export const activeRoom = (state: string) => state !== "closed" && state !== "finished";
const errorText = (value: unknown) => value instanceof Error ? value.message : String(value);

function fields(event: FormEvent<HTMLFormElement>) {
  event.preventDefault();
  return new FormData(event.currentTarget);
}

export function RoomsHome({ settings, t, offline }: Props) {
  const [error, setError] = useState("");
  const [group, setGroup] = useState("");
  const [invitation, setInvitation] = useState("");
  const [reportOpen, setReportOpen] = useState(false);
  const [mode, setMode] = useState<keyof typeof modes>("flashcards");
  const [blockMode, setBlockMode] = useState<BlockMode>("classic");
  const owner = settings.role === "edit";
  const query = useQueryClient();
  const navigate = useNavigate();
  const rooms = useQuery({queryKey:["rooms"], queryFn:()=>api<Room[]>("rooms"), enabled:owner});
  const groups = useQuery({queryKey:["groups"], queryFn:()=>api<Group[]>("groups"), enabled:owner});
  const report = useQuery({queryKey:["group-report",group], queryFn:()=>api<GroupReport>("groups/"+group+"/report"),
    enabled:owner&&!!group&&reportOpen});
  const library = useQuery({queryKey:["library", "rooms"], queryFn:()=>api<Material[]>("library"), enabled:owner});
  const chosen = groups.data?.find(row => row.id === group);
  const sets = library.data?.filter(item => item.kind === "set" && item.card_count > 0) ?? [];
  async function change(values: object) {
    setError("");
    try {
      const result = await api<Group & {invitation?: string}>("groups", {...envelope(settings), ...values});
      if (result.invitation) setInvitation(location.origin + "/group-view/" + result.invitation);
      if (result.id) setGroup(result.id);
      void query.invalidateQueries({queryKey:["groups"]});
    } catch (failure) { setError(errorText(failure)); }
  }
  async function start(values: FormData) {
    setError("");
    const timestamp = (key: string) => values.get(key) ? Math.floor(new Date(String(values.get(key))).getTime()/1000) : null;
    try {
      const names = String(values.get("teams") || "").split(",").map(value => value.trim()).filter(Boolean);
      const result = await api<{code:string}>("rooms", {...envelope(settings), set_id:values.get("set"), mode,
        title:values.get("title"), group_id:group || null, starts:timestamp("starts"), ends:timestamp("ends"),
        ...(mode === "blocks" ? { block_mode: blockMode } : {}),
        ...(names.length ? {teams:names} : {})});
      void query.invalidateQueries({queryKey:["rooms"]});
      navigate("/rooms/"+result.code);
    } catch (failure) { setError(errorText(failure)); }
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Wspólna nauka", "Group study")}</h1>
    <Link to="/join">{t("Dołącz kodem", "Join with a code")}</Link>
    {error && <p role="alert">{error}</p>}
    {owner && <>
      <form className="panel catalog-form" onSubmit={event => void start(fields(event))}>
        <h2>{t("Nowy pokój", "New room")}</h2>
        <label>{t("Grupa", "Group")}<select value={group} onChange={event => setGroup(event.target.value)}>
          <option value="">{t("Pokój jednorazowy", "One-time room")}</option>
          {groups.data?.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>{t("Zestaw", "Set")}<select name="set" required key={group}><option value="">{t("Wybierz", "Choose")}</option>
          {(chosen ? sets.filter(item => chosen.sets.some(set => set.id === item.id)) : sets)
            .map(item => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
        <label>{t("Nazwa pokoju", "Room name")}<input name="title" maxLength={100} /></label>
        <label>{t("Aktywność", "Activity")}<select value={mode} onChange={event => setMode(event.target.value as keyof typeof modes)}>
          {Object.entries(modes).map(([key, names]) => <option key={key} value={key}>{t(names[0], names[1])}</option>)}</select></label>
        {mode === "blocks" && <BlockModeSelect value={blockMode} t={t} change={setBlockMode} />}
        <label>{t("Drużyny, oddzielone przecinkiem", "Teams, comma-separated")}<input name="teams" placeholder="Niebiescy, Zieloni" /></label>
        <label>{t("Od", "From")}<input type="datetime-local" name="starts" /></label>
        <label>{t("Do", "Until")}<input type="datetime-local" name="ends" /></label>
        <button className="primary" disabled={offline}>{t("Utwórz pokój", "Create room")}</button>
      </form>
      <section className="panel catalog-form">
        <h2>{t("Stałe grupy", "Study groups")}</h2>
        <form className="catalog-form" onSubmit={event => {const data=fields(event); void change({type:"create", name:data.get("name"), coauthor:data.has("coauthor")});}}>
          <label>{t("Nazwa grupy", "Group name")}<input name="name" required maxLength={70} /></label>
          <label><input type="checkbox" name="coauthor" />{t("Współtworzenie zestawów", "Collaborative sets")}</label>
          <button disabled={offline}>{t("Utwórz grupę", "Create group")}</button>
        </form>
        {chosen && <>
          <h3>{chosen.name}</h3>
          <ul>{chosen.sets.map(item => <li key={item.id}><Link to={"/material/"+item.id}>{item.title}</Link> {
            chosen.folders.find(row => row.id === item.folder_id)?.name}</li>)}</ul>
          <form className="catalog-form" onSubmit={event => {const data=fields(event); void change({type:"folder", group, name:data.get("folder")});}}>
            <label>{t("Folder", "Folder")}<input name="folder" required maxLength={70} /></label><button disabled={offline}>{t("Dodaj folder", "Add folder")}</button>
          </form>
          <form className="catalog-form" onSubmit={event => {const data=fields(event); void change({type:"share", group, set_id:data.get("set"), folder:data.get("folder") || null});}}>
            <label>{t("Zestaw", "Set")}<select required name="set" defaultValue=""><option value="">{t("Wybierz", "Choose")}</option>
              {sets.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
            <label>{t("Folder", "Folder")}<select name="folder"><option value="">{t("Główny", "Root")}</option>
              {chosen.folders.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
            <button disabled={offline}>{t("Udostępnij w grupie", "Share with group")}</button>
          </form>
          {!settings.session_context && <form className="catalog-form" onSubmit={event => {const data=fields(event); void change({type:"invite", group, hours:Number(data.get("hours"))});}}>
            <label>{t("Ważność zaproszenia w godzinach", "Invitation expiry in hours")}<input type="number" name="hours" defaultValue={24} min={1} max={168} /></label>
            <button disabled={offline}>{t("Utwórz zaproszenie tylko do odczytu", "Create read-only invitation")}</button>
          </form>}
          {!settings.session_context && invitation && <a href={invitation}>{invitation}</a>}
          <details onToggle={event=>setReportOpen(event.currentTarget.open)}>
            <summary>{t("Raport grupy","Group report")}</summary>
            {!settings.session_context && <a href={"/api/v1/groups/"+group+"/report.csv"}>{t("Pobierz raport CSV","Download CSV report")}</a>}
            {report.error&&<p role="alert">{errorText(report.error)}</p>}
            {settings.session_context && report.data && (report.data.summary ?
              <p>{t("Uczestnicy", "Participants")} {report.data.summary.participants} · {t("Poprawne odpowiedzi", "Correct answers")} {report.data.summary.correct}/{report.data.summary.attempts}</p> :
              <p>{t("Raport zbiorczy pojawia się po odpowiedziach co najmniej pięciu osób, które wyraziły zgodę.",
                "The aggregate report appears once at least five consenting participants have answered.")}</p>)}
            {!settings.session_context && report.data&&<>
              <ul>{report.data.activities.map(row=><li key={row.code+row.participant}>
                <Link to={"/rooms/"+row.code}>{row.title}</Link>{" · "}{row.name}{" · "}
                {row.correct}/{row.attempts}{" · "}{row.seconds}s{" · "}
                {row.finished ? t("Ukończono","Completed") : t("W toku","In progress")}
              </li>)}</ul>
              <h4>{t("Wyniki według pojęcia","Results by concept")}</h4>
              <ul>{report.data.concepts.map(row=><li key={row.question}>{row.question}{" · "}{row.correct}/{row.attempts}</li>)}</ul>
            </>}
          </details>
        </>}
      </section>
      <section className="panel"><h2>{t("Zadania i pokoje", "Assignments and rooms")}</h2>
        <ul>{rooms.data?.map(room => <li key={room.code}><Link to={"/rooms/"+room.code}>{room.title}</Link> · {room.code} · {room.status}</li>)}</ul>
      </section>
    </>}
  </>;
}

function Score({ room, t }: {room:Room; t:Translate}) {
  const sorted = [...(room.members ?? [])].sort((a,b) => b.points-a.points);
  return <ul className="room-scores">{sorted.map(member => <li key={member.id}>
    {sorted.findIndex(other => other.points === member.points)+1}. <strong>{member.name}</strong> {member.team && " · "+member.team}
    {" · "+member.points+" "+t("pkt", "pts")}{member.streak > 0 && " · "+t("seria", "streak")+" "+member.streak}
    {!member.online && " · "+t("poza pokojem", "disconnected")}
  </li>)}</ul>;
}

function Poll({ room, vote, t }: {room:Room; vote?: (index:number)=>void; t:Translate}) {
  const poll=room.poll;
  if (!poll) return null;
  return <section className="panel"><h2>{poll.prompt}</h2>
    <ul>{poll.choices.map((choice, index) => <li key={index}>
      {vote && poll.open ? <button disabled={poll.voted} onClick={() => vote(index)}>{choice}</button> : choice}
      {poll.totals && " · "+poll.totals[index]}</li>)}</ul>
    {!poll.open && poll.discussion && <Rich text={poll.discussion} />}
    {poll.voted && <p>{t("Głos zapisany", "Vote saved")}</p>}
  </section>;
}

export function RoomHost({settings, t, offline}: Props) {
  const {code=""} = useParams();
  const key=["rooms", code];
  const query=useQueryClient();
  const room=useQuery({queryKey:key, queryFn:()=>api<Room>("rooms/"+code+"/host"), refetchInterval:1800});
  const [error,setError]=useState("");
  async function send(type:string, values:object={}) {
    setError("");
    try { await api("rooms/"+code+"/host", {...envelope(settings), type, ...values}); await query.invalidateQueries({queryKey:key}); }
    catch(failure) {setError(errorText(failure));}
  }
  const item=room.data;
  const url=location.origin+"/join/"+code;
  return <>
    <h1 id="page-title" tabIndex={-1}>{item?.title ?? t("Pokój", "Room")}</h1>
    <Link to="/rooms">{t("Pokoje", "Rooms")}</Link>
    {(room.error || error) && <p role="alert">{error || errorText(room.error)}</p>}
    {item && <>
      <section className="panel catalog-form">
        <strong>{code}</strong><a href={url}>{url}</a><img width={128} height={128} src={"/api/v1/rooms/"+code+"/qr"} alt={t("Kod QR dołączenia", "Join QR code")} />
        <p role="status">{item.status}</p>
        <div className="form-actions">
          {item.status==="waiting" && <button disabled={offline} onClick={() => void send("start")}>{t("Rozpocznij", "Start")}</button>}
          {item.status==="paused" && <button disabled={offline} onClick={() => void send("resume")}>{t("Wznów", "Resume")}</button>}
          {item.status==="active" && <button disabled={offline} onClick={() => void send("pause")}>{t("Wstrzymaj", "Pause")}</button>}
          {activeRoom(item.status) && <button disabled={offline} onClick={() => void send("lock", {locked:!item.locked})}>{item.locked ? t("Otwórz wejścia", "Allow joins") : t("Zablokuj wejścia", "Lock joins")}</button>}
          {item.status!=="closed" && <button disabled={offline} onClick={() => void send("close")}>{t("Zamknij pokój", "Close room")}</button>}
          {!settings.session_context && <a href={"/api/v1/rooms/"+code+"/report.csv"}>{t("Raport CSV", "CSV report")}</a>}
        </div>
      </section>
      <section className="panel"><h2>{t("Uczestnicy", "Participants")}</h2>
        {item.status==="waiting" && <p role="status">{t("Gotowi","Ready")}: {item.members?.filter(row=>row.membership==="accepted"&&row.ready).length??0}/{item.members?.filter(row=>row.membership==="accepted").length??0}</p>}
        <ul>{item.members?.filter(row => row.membership==="pending" || row.membership==="accepted").map(row => <li key={row.id} className="form-actions">
          <strong>{row.name}</strong>{item.status==="waiting" && row.membership==="accepted" && <span>{row.ready?t("Gotowy","Ready"):t("Niegotowy","Not ready")}</span>}{row.membership === "pending" && <button disabled={offline} onClick={() => void send("accept",{member:row.id})}>{t("Zatwierdź", "Approve")}</button>}
          {!row.online && row.reserved > 0 && <span>{row.reserved} s</span>}
          {item.mode==="teams" && item.status!=="active" && <select aria-label={t("Drużyna", "Team")} value={row.team ?? ""} onChange={event => void send("team",{member:row.id,team:event.target.value})}>
            <option value="" disabled>{t("Przydziel", "Assign")}</option>{item.teams?.map(team => <option key={team}>{team}</option>)}</select>}
          {activeRoom(item.status) && <button disabled={offline} onClick={() => void send("remove",{member:row.id})}>{t("Usuń", "Remove")}</button>}
        </li>)}</ul>
        <Score room={item} t={t} />
        {item.winner && <p>{t("Wygrywa", "Winner")} · {item.members?.find(member=>member.id===item.winner)?.name ?? item.winner}</p>}
        {Object.keys(item.scores ?? {}).length > 0 && <ul>{Object.entries(item.scores ?? {}).map(([team, score]) =>
          <li key={team}>{item.members?.find(member => member.id === team)?.name ?? team} · {score}</li>)}</ul>}
        {!!item.mistakes?.length && <><h3>{t("Najczęstsze błędy", "Common errors")}</h3><ul>{item.mistakes.map(row => <li key={row.question}>{row.question} · {row.errors}</li>)}</ul></>}
      </section>
      {activeRoom(item.status) && <form className="panel catalog-form" onSubmit={event => {const data=fields(event); void send("poll",{
        prompt:data.get("prompt"), choices:String(data.get("choices")).split("\n").map(line=>line.trim()).filter(Boolean), discussion:data.get("discussion"),
      });}}>
        <h2>{t("Szybka ankieta", "Quick poll")}</h2>
        <label>{t("Pytanie", "Question")}<input name="prompt" required maxLength={200} /></label>
        <label>{t("Opcje, po jednej w wierszu", "One option per line")}<textarea name="choices" required /></label>
        <label>{t("Omówienie", "Discussion")}<textarea name="discussion" maxLength={1500} /></label>
        <button disabled={offline}>{t("Uruchom ankietę", "Start poll")}</button>
      </form>}
      <Poll room={item} t={t} />
      {item.poll?.open && <button disabled={offline} onClick={() => void send("poll-close")}>{t("Zakończ ankietę", "Close poll")}</button>}
    </>}
  </>;
}

function RoomQuestion({ item, allowed, apply, source, t, locked }: {item:Question; allowed?:string[]|null; apply:(value:unknown)=>void;
  source:(digest:string)=>string; t:Translate; locked:boolean}) {
  const [answer,setAnswer]=useState("");
  const permitted = (id: string) => !allowed || allowed.includes(id);
  return <section className="panel catalog-form">
    <Rich text={item.prompt} />
    {item.image && <Picture media={item.image} t={t} practice={item.type==="diagram"} source={source}
      select={item.type==="diagram" && !locked ? id => { if(permitted(id)) apply([id]); } : undefined} />}
    {item.audio && <AudioClip clip={item.audio} source={source} />}
    {item.type==="diagram" ? item.image?.regions?.map((row, index) => permitted(row.id) &&
      <button key={row.id} disabled={locked} onClick={() => apply([row.id])}>{t("Obszar", "Region")} {index+1}</button>)
      : item.choices?.length ? item.choices.filter(row=>permitted(row.id)).map(row => <button key={row.id} disabled={locked} onClick={() => apply([row.id])}>
        {row.image ? <img width={130} src={source(row.image)} alt={row.label ?? t("Wariant obrazkowy", "Image choice")} /> : row.label}</button>)
      : <form className="catalog-form" onSubmit={event=>{event.preventDefault(); apply(answer);}}>
        <label>{t("Odpowiedź", "Answer")}<input required maxLength={4000} value={answer} onChange={event=>setAnswer(event.target.value)} /></label>
        <button disabled={locked}>{t("Zatwierdź", "Submit")}</button></form>}
  </section>;
}

export function GuestRoom({t}: {t:Translate}) {
  const privateRoom = location.protocol === "http:";
  const {code}=useParams();
  const navigate=useNavigate();
  const key=["room-guest",code];
  const query=useQueryClient();
  const [error,setError]=useState("");
  const [flipped,setFlipped]=useState(false);
  const [busy,setBusy]=useState(false);
  const [transfer,setTransfer]=useState("");
  const [pending,setPending]=useState<{operation:string;values:object;me?:string;turn:number;position:number}|null>(null);
  const [history,setHistory]=useState<{question:string;answer:string;correct:number}[]>([]);
  const room=useQuery({queryKey:key, queryFn:()=>api<Room>("rooms/"+code+"/guest"), enabled:!!code,
    retry:(count,error)=>count<4 && !(error instanceof HttpError && [401,403,404].includes(error.status)), retryDelay:count=>Math.min(8000,1000*2**count), refetchInterval:item=>!busy && item.state.data && activeRoom(item.state.data.status) ? 1600 : false});
  const item=room.data;
  const personal=item?.personal;
  const revoked=room.error instanceof HttpError && [401,403,404].includes(room.error.status) && !!item;
  useEffect(()=>{
    if(revoked){setPending(null);setHistory([]);setTransfer("");setFlipped(false);query.removeQueries({queryKey:key});}
    else if(pending && item && (item.membership!=="accepted"||item.me!==pending.me||item.turn!==pending.turn||personal?.position!==pending.position||item.status!=="active")) setPending(null);
  },[revoked,item?.membership,item?.me,item?.turn,personal?.position,item?.status,pending]);
  async function membership(action: "share" | "withdraw" | "leave") {
    try {
      await api("rooms/" + code + "/membership", { action });
      if (action === "leave") {
        setHistory([]);
        query.removeQueries({ queryKey: key });
        navigate("/join");
      } else await room.refetch();
    } catch (failure) { setError(errorText(failure)); }
  }
  async function send(type:string, values:object={}, present?:PresentMove, retryId?:string) {
    if(busy) return;
    setBusy(true); setError("");
    const operation=retryId??randomUUID();
    try {
      if(present) await query.cancelQueries({queryKey:key});
      const result=await api<{transfer?:string;accepted?:boolean;gem_effect?:MoveEffect;block_effect?:MoveEffect}>("rooms/"+code+"/guest",
        {operation,type,...values});
      if(type==="answer") setPending(null);
      if(result.transfer) setTransfer(result.transfer);
      if(result.accepted===false) setError(t("Stan rundy się zmienił.", "The round has changed."));
      const effect=result.gem_effect??result.block_effect;
      if(effect) await present?.(effect);
      await query.invalidateQueries({queryKey:key});
    } catch(failure) {
      setError(errorText(failure));
      if(type==="answer" && item && personal && !(failure instanceof HttpError && failure.status<500)){
        setPending({operation,values,me:item.me,turn:item.turn,position:personal.position});
      }
      await room.refetch();
    }
    finally {setBusy(false);}
  }
  async function join(data: FormData) {
    setError("");
    if (!code) {navigate("/join/"+String(data.get("code")).trim().toUpperCase());return;}
    try {
      await api("rooms/"+code+"/join", {name:data.get("name"), transfer:String(data.get("transfer") || "").trim().toUpperCase() || null});
      await query.invalidateQueries({queryKey:key});
    } catch(failure) {setError(errorText(failure));}
  }
  const source=(digest:string)=>"/api/v1/rooms/"+code+"/media/"+encodeURIComponent(digest);
  const answer=(value:unknown)=>{setFlipped(false);void send("answer",{turn:item?.mode==="teams" || item?.mode==="orbits"
    ? item.turn : personal?.position ?? 0,answer:value});};
  return <main className="room-guest">
    <h1 id="page-title" tabIndex={-1}>{item?.title ?? t("Dołącz do LernBetter", "Join LernBetter")}</h1>
    {error && <p role="alert">{error}</p>}
    {(!code || (!item && !room.isPending)) && <form className="panel catalog-form" onSubmit={event => void join(fields(event))}>
      {!code ? <label>{t("Kod pokoju", "Room code")}<input name="code" required minLength={6} maxLength={8} /></label> :
        <><label>{t("Pseudonim", "Nickname")}<input name="name" required maxLength={70} /></label>
          {!privateRoom && <label>{t("Kod przeniesienia (opcjonalnie)", "Transfer code (optional)")}<input name="transfer" maxLength={12} /></label>}
          <p>{privateRoom ? t("Pokój widzi Twój pseudonim oraz wynik bieżącej gry.", "The room sees your nickname and current game score.") :
            t("Twoje pełne odpowiedzi widzisz Ty i gospodarz. Grupa widzi postęp i wynik.", "Full answers are visible to you and the host. The group sees progress and scores.")}</p></>}
      <button className="primary">{t("Dołącz", "Join")}</button>
    </form>}
    {item?.membership==="pending" && <p role="status">{t("Oczekiwanie na zgodę gospodarza.", "Waiting for host approval.")}</p>}
    {room.isError && !revoked && item && <p role="status">{t("Przerwano połączenie. Ponawiam odczyt stanu pokoju.","Connection interrupted. Rechecking room state.")}</p>}
    {item?.membership==="accepted" && personal && !revoked && <>
      {item.status==="waiting" && <button disabled={busy||room.isError} aria-pressed={!!item.members?.find(row=>row.id===item.me)?.ready} onClick={()=>void send("ready",{ready:!item.members?.find(row=>row.id===item.me)?.ready})}>{item.members?.find(row=>row.id===item.me)?.ready?t("Cofnij gotowość","Not ready"):t("Jestem gotowy","I'm ready")}</button>}
      {pending && <p role="status">{t("Nie potwierdzono odpowiedzi.","Answer not confirmed.")} <button disabled={busy||room.isError} onClick={()=>void send("answer",pending.values,undefined,pending.operation)}>{t("Ponów tę odpowiedź","Retry this answer")}</button></p>}
      <p role="status">{item.status==="active" ? t("Aktywność trwa", "Activity in progress") : item.status==="paused" ?
        t("Wstrzymano", "Paused") : item.status==="waiting" ? t("Oczekiwanie na start", "Waiting to start") : t("Zakończono", "Finished")}</p>
      {item.winner && <p>{t("Wygrywa", "Winner")} · {item.members?.find(row=>row.id===item.winner)?.name ?? item.winner}</p>}
      {item.mode==="orbits" && item.round_ends && item.status==="active" && <p>{Math.max(0,item.round_ends-item.server_time)} s</p>}
      {item.question && <RoomQuestion key={item.turn+":"+personal.position} item={item.question} allowed={item.allowed}
        apply={answer} source={source} t={t} locked={busy||room.isError||!!pending} />}
      {item.card && <section className="panel catalog-form">
        <Rich text={flipped ? item.card.answer : item.card.prompt} />
        {(() => {const media=item.card.media[flipped?"back":"front"];return media && <>
          {media.image && <Picture media={media} t={t} source={source} />}
          {media.audio && <AudioClip clip={media.audio} source={source} />}
        </>;})()}
        <button onClick={()=>setFlipped(!flipped)}>{t("Odwróć", "Flip")}</button>
        {flipped && <div className="form-actions"><button disabled={busy} onClick={()=>answer(true)}>{t("Umiem", "Know it")}</button>
          <button disabled={busy} onClick={()=>answer(false)}>{t("Do powtórki", "Review again")}</button></div>}
      </section>}
      {item.game && <section className="panel"><SharedGame state={item.game} t={t} locked={busy||room.isError}
        send={(action, values, present)=>send("game",{turn:personal.position, move:{action,...values}},present)} /></section>}
      {["pairs","orbit","blocks","gems"].includes(item.mode) && !item.game && !personal.finished && item.status==="active" &&
        <button disabled={busy} onClick={()=>void send("game",{turn:0})}>{t("Uruchom grę", "Start game")}</button>}
      {personal.finished && <p role="status">{t("Ukończono aktywność.", "Activity completed.")}</p>}
      {item.game_summary && <GameStudyResult result={item.game_summary} pairs={item.mode === "pairs"} t={t} />}
      {item.block_result && <BlockResult result={item.block_result} t={t} />}
      {personal.last !== null && <p role="status">{personal.last ? t("Poprawna odpowiedź", "Correct answer") : t("Błąd", "Incorrect")}</p>}
      <Poll room={item} t={t} vote={index=>void send("vote",{index})} />
      <section className="panel"><h2>{t("Wyniki", "Scores")}</h2><Score room={item} t={t} /></section>
      {!privateRoom && activeRoom(item.status) && <button disabled={busy} onClick={()=>void send("transfer")}>{t("Przenieś do innego urządzenia", "Move to another device")}</button>}
      {item.group_membership && <section className="panel catalog-form">
        <h2>{t("Członkostwo i wyniki grupy", "Group membership and scores")}</h2>
        <p>{t("Zgoda pozwala doliczyć Twoje odpowiedzi do zbiorczego wyniku grupy. Możesz ją cofnąć w dowolnej chwili.",
          "Consent includes your answers in the group's aggregate score. You can withdraw it at any time.")}</p>
        <label><input type="checkbox" checked={item.group_membership.report} onChange={event =>
          void membership(event.target.checked ? "share" : "withdraw")} /> {t("Dodawaj moje wyniki do raportu", "Include my scores in the report")}</label>
        <button onClick={() => void membership("leave")}>{t("Opuść grupę", "Leave group")}</button>
      </section>}
      {transfer && <p>{t("Kod przeniesienia", "Transfer code")} · <strong>{transfer}</strong></p>}
      {item.coauthor && <form className="panel catalog-form" onSubmit={event => {
        const form=event.currentTarget;
        const data=fields(event);
        void api("rooms/"+code+"/contribute",{operation:randomUUID(),front:data.get("front"),back:data.get("back")})
          .then(()=>{form.reset();setError(t("Fiszka dodana do zestawu grupy.", "Card added to the group set."));})
          .catch(failure=>setError(errorText(failure)));
      }}>
        <h2>{t("Dodaj fiszkę grupy", "Add a group card")}</h2>
        <label>{t("Przód", "Front")}<input name="front" required maxLength={4000} /></label>
        <label>{t("Tył", "Back")}<input name="back" required maxLength={4000} /></label>
        <button>{t("Dodaj do zestawu", "Add to the set")}</button>
      </form>}
      <button onClick={()=>void api<typeof history>("rooms/"+code+"/answers").then(setHistory).catch(failure=>setError(errorText(failure)))}>{t("Moje odpowiedzi", "My answers")}</button>
      <ul>{history.map((row,index)=><li key={index}>{row.question} · {row.answer} · {row.correct ? "✓" : "×"}</li>)}</ul>
    </>}
  </main>;
}

export function GroupView({t}: {t:Translate}) {
  const {code}=useParams();
  const group=useQuery({queryKey:["group-view",code],queryFn:()=>api<Group>("group-view/"+code),retry:false});
  return <main className="room-guest"><h1 id="page-title" tabIndex={-1}>{group.data?.name ?? t("Zaproszenie grupowe", "Group invitation")}</h1>
    {group.error && <p role="alert">{errorText(group.error)}</p>}
    {group.data && group.data.sets.map(row=><details className="panel" key={row.id}>
      <summary>{row.title} {group.data?.folders.find(folder=>folder.id===row.folder_id)?.name}</summary>
      <dl>{row.cards?.map((card,index)=><div key={index}><dt>{card.front}</dt><dd>{card.back}</dd></div>)}</dl>
    </details>)}
  </main>;
}
