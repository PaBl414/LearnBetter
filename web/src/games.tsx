import { BusyIndicator } from "./pageStatus";
import { useConfirm } from "./accessibility";
import "./games.css";
import { Modal, useModal } from "./accessibility";
import { randomUUID } from "./uuid";
import { useCallback, useEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { sessionFetch, api, canRetryCommand, envelope, errorMessage, type Settings } from "./api";
import { Rich } from "./cardMedia";
import type { Translate } from "./i18n";
import { useGemSwap } from "./gemSwap";
import { gemHint, gemNeighbors } from "./gemRules";
import type { GameSend, GemStep } from "./gameMoves";
import { Orbit, OrbitHud, ORBIT_DURATION } from "./orbit";
import { BlockBoard } from "./blocks";
import { BlockResult } from "./blockResult";
import { GameStudyResult, type GameStudy } from "./gameStudyResult";
import type { BlockChallenge, BlockDaily, BlockMode } from "./blockModes";
import { blockPlacement, cellAnchor, FIGURES, type Figure } from "./blockPlacement";
import { gemSwap, gemMatches } from "./gemRules";
import type { OrbitPace, PaceState } from "./orbitPace";

type Game = "pairs" | "orbit" | "blocks" | "gems";
export type OrbitMode = "timed" | "training";
type GameSettings = { game: Game; set_id: string; direction: "front" | "back"; stars: boolean; sound: boolean;
  pairs: number; pair_training?: boolean; static: boolean; ranked: boolean; quiz: "choice" | "written"; block_mode?: BlockMode; orbit_mode?: OrbitMode; orbit_pace?: OrbitPace };
type GameHistory = { id: string; status: string; game: Game; title: string; started_at: string; points: number | null };
type GameError = { card?: string; prompt: string; given: string; expected: string; explanation: string };
type Tile = { label: string; side: "prompt" | "answer" };
type Question = { number: number; prompt: string; options: string[] | null };
type Signal = "correct" | "wrong" | "invalid" | "placed" | "cascade";
export type GameState = { id: string; status: string; revision: number; settings: GameSettings; title: string; paused: boolean;
  can_play: boolean; running: boolean; phase: "play" | "question" | "feedback" | "done";
  points: number; elapsed_ms: number; mistakes: number; penalties: number; moves: number | null;
  signal: Signal | null; lines: number; cascades: number[]; shuffled: boolean; tiles?: (Tile | null)[];
  pieces?: (Figure | null)[]; board?: number[]; question?: Question; errors?: GameError[]; gem_steps?: GemStep[];
  study_summary?: GameStudy;
  feedback?: GameError & { correct_target: number | null };
  challenge?: BlockChallenge | null;
  daily?: BlockDaily;
  block_history?: {board: number[]; pieces: (Figure | null)[]; piece: number; cell: number; after: number[]}[];
  training_done?: number;
  pace?: PaceState;
  pace_elapsed_ms?: number;
  orbit?: { correct: number; streak: number; best: number; delta: number };
  records?: { id: string; points: number; elapsed_ms: number; created_at: string; rank: number }[] };
type Props = { settings: Settings; t: Translate; offline: boolean };
type Send = GameSend;
type State = GameState;
const types = ["pairs", "orbit", "blocks", "gems"] as const;
const rootKey = ["study", "games"];
const gemNames = [["Rubin", "Ruby"], ["Szafir", "Sapphire"], ["Szmaragd", "Emerald"],
  ["Bursztyn", "Amber"], ["Ametyst", "Amethyst"]] as const;

function newGameSettings(options: GameSettings, reduceMotion: boolean) {
  const orbitMode = options.game === "orbit" ? options.orbit_mode ?? "timed" : "timed";
  const training = options.game === "orbit" && orbitMode === "training";
  return { ...options, orbit_mode: orbitMode, orbit_pace: training ? options.orbit_pace ?? "free" : "free",
    ranked: (options.game === "pairs" && !options.pair_training || options.game === "orbit" && !training) && options.ranked,
    static: options.static || reduceMotion || (options.game === "orbit" && window.innerWidth < 700),
    seed: crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648 };
}

function name(game: Game, t: Translate) {
  return ({ pairs: t("Pary", "Pairs"), orbit: t("Orbity", "Orbits"), blocks: t("Klocki", "Blocks"), gems: t("Klejnoty", "Gems") })[game];
}

function rules(game: Game, t: Translate) {
  return ({
    pairs: t("Wybierz dwa pasujące pola lub przeciągnij jedno na drugie. Błędne połączenie dodaje sekundę.",
      "Choose two matching tiles or drag one onto another. A wrong pair adds one second."),
    orbit: t("Trafiaj w poprawny cel kliknięciem, dotykiem albo klawiszem 1–4. Masz 60 sekund. Trafienie daje 100 punktów, błąd odejmuje 25.",
      "Hit the correct target by clicking, tapping, or pressing 1–4. You have 60 seconds. A hit earns 100 points and a miss costs 25."),
    blocks: t("Wybierz figurę i pole na jej lewy górny róg. Pełne linie znikają. Po wykorzystaniu trzech figur odpowiedź odblokuje kolejne.",
      "Select a piece and the cell for its top-left corner. Full lines clear. After using three pieces, answer to unlock the next set."),
    gems: t("Zamieniaj sąsiednie klejnoty, aby ułożyć co najmniej trzy w linii. Masz 20 ruchów. Poprawna odpowiedź dodaje dwa ruchy.",
      "Swap adjacent gems to make a row or column of at least three. You have 20 moves. A correct answer earns two extra moves."),
  })[game];
}

const seconds = (value: number) => (Math.max(0, value) / 1000).toFixed(1) + " s";

function GamePreview({game}:{game:Game}){
  return <span aria-hidden="true" className={"game-preview preview-"+game}>
    {game==="pairs"?<><i>A</i><b>↔</b><i>A</i></>:game==="orbit"?<><i/><i/><i/><i/></>:game==="blocks"?<>{Array.from({length:16},(_,i)=><i key={i} data-filled={[1,5,6,9,10,14].includes(i)||undefined}/>)}</>:<><i/><i/><i/></>}
  </span>;
}
const gameDescription=(game:Game,t:Translate)=>({pairs:t("Połącz pasujące karty.","Match related cards."),orbit:t("Trafiaj w poprawny cel.","Hit the correct target."),blocks:t("Układaj figury i usuwaj linie.","Place pieces and clear lines."),gems:t("Łącz trzy klejnoty w rzędzie.","Match three gems in a row.")})[game];
export function GamesSetup({ settings, t, offline }: Props) {
  const [params] = useSearchParams();
  const reduceMotion = settings.local.reduce_motion ?? settings.global.reduce_motion;
  const [options, setOptions] = useState<GameSettings>(() => ({
    game: types.find(game => game === params.get("game")) ?? "pairs", set_id: params.get("set") ?? "", direction: params.get("direction") === "back" ? "back" : "front", stars: false, sound: false, ranked: false,
    quiz: "choice", pairs: 6, static: reduceMotion || matchMedia("(prefers-reduced-motion: reduce)").matches,
  }));
  const [puzzleSound, setPuzzleSound] = useState(true);
  const puzzle = options.game === "gems" || options.game === "blocks";
  const [busy, setBusy] = useState(false);
  const startLock = useRef(false);
  const [failed, setFailed] = useState(false);
  const navigate = useNavigate();
  const query = useQueryClient();
  const catalog = useQuery({ queryKey: ["library", "games"], queryFn: () =>
    api<{ items: { id: string; kind: string; title: string; card_count: number }[] }>("catalog") });
  const history = useQuery({ queryKey: [...rootKey, "history"], queryFn: () => api<GameHistory[]>("games") });
  const sets = catalog.data?.items.filter(item => item.kind === "set" && item.card_count > 0) ?? [];
  function edit(value: Partial<GameSettings>) { setOptions(current => ({ ...current, ...value })); setFailed(false); }
  async function start() {
    if (startLock.current || offline) return;
    startLock.current=true;
    setBusy(true); setFailed(false);
    try {
      const session = await api<{ id: string }>("games", { ...envelope(settings), settings: newGameSettings({ ...options, sound: puzzle ? puzzleSound : options.sound }, reduceMotion) });
      void query.invalidateQueries({ queryKey: [...rootKey, "history"] });
      navigate("/games/" + session.id);
    } catch { setFailed(true); }
    finally { startLock.current=false; setBusy(false); }
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Gry", "Games")}</h1>
    <div className="game-types" aria-label={t("Wybór gry", "Choose a game")}>
      {types.map(game => <button key={game} aria-pressed={game === options.game}
        onClick={() => edit({ game })}><GamePreview game={game}/><strong>{name(game,t)} {game===options.game&&<span className="game-selected" aria-hidden="true">✓</span>}</strong><small>{gameDescription(game,t)}</small></button>)}
    </div>
    <details className="panel game-help" open><summary>{t("Jak grać", "How to play")}</summary><p>{
      options.game === "orbit" && options.orbit_mode === "training"
        ? t("Odpowiedz na dziesięć pytań. Po pomyłce zobaczysz właściwe skojarzenie i wrócisz do niego w tej rundzie.",
          "Answer ten questions. After a mistake, see the correct match and revisit it in the same round.")
        : rules(options.game, t)}</p>
      <p>{options.game === "pairs" || options.game === "orbit" ?
        t("Potrzebujesz co najmniej dwóch rozróżnialnych par.", "You need at least two distinguishable pairs.") :
        t("Potrzebujesz co najmniej sześciu rozróżnialnych par.", "You need at least six distinguishable pairs.")}</p>
      <GameTutorial key={options.game} game={options.game} t={t} />
    </details>
    <form className="panel catalog-form" onSubmit={event => { event.preventDefault(); void start(); }}>
      <fieldset className="learning-options" disabled={busy || offline}>
        <legend>{t("Ustawienia gry", "Game options")}</legend>
        <label>{t("Zestaw", "Set")}<select required value={options.set_id} onChange={event => edit({ set_id: event.target.value })}>
          <option value="">{t("Wybierz zestaw", "Choose a set")}</option>
          {options.set_id && !sets.some(item => item.id === options.set_id) &&
            <option value={options.set_id}>{t("Bieżący zestaw", "Current set")}</option>}
          {sets.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>
        <label>{t("Kierunek", "Direction")}<select value={options.direction} onChange={event =>
          edit({ direction: event.target.value as GameSettings["direction"] })}>
          <option value="front">{t("Odpowiadam pojęciem", "Answer with the term")}</option>
          <option value="back">{t("Odpowiadam definicją", "Answer with the definition")}</option>
        </select></label>
        <label><input type="checkbox" checked={options.stars} onChange={event => edit({ stars: event.target.checked })} />
          {" "}{t("Tylko fiszki z gwiazdką", "Starred cards only")}</label>
        <label><input type="checkbox" checked={puzzle ? puzzleSound : options.sound}
          onChange={event => puzzle ? setPuzzleSound(event.target.checked) : edit({ sound: event.target.checked })} />
          {" "}{t("Dźwięki gry", "Game sounds")}</label>
        {options.game === "orbit" && <OrbitModeSelect value={options.orbit_mode ?? "timed"} t={t}
          change={orbit_mode => edit({ orbit_mode })} />}
        {options.game === "orbit" && options.orbit_mode === "training" &&
          <OrbitPaceSelect t={t} value={options.orbit_pace ?? "free"} change={orbit_pace => edit({ orbit_pace })} />}
        {(options.game === "pairs" && !options.pair_training || options.game === "orbit" && options.orbit_mode !== "training") && <label>
          <input type="checkbox" checked={options.ranked} onChange={event => edit({ ranked: event.target.checked })} />
          {" "}{t("Wariant na rekord · czas biegnie podczas pauzy", "Record variant · timer continues during pause")}</label>}
        {options.game === "pairs" && <label><input type="checkbox" checked={!!options.pair_training} onChange={event => edit({pair_training: event.target.checked, ranked: false})} />{t("Trening z wyjaśnieniami (bez rekordów)", "Practice with explanations (no records)")}</label>}
        {options.game === "pairs" && <label>{t("Maksymalna liczba par", "Maximum pairs")}<select value={options.pairs}
          onChange={event => edit({ pairs: Number(event.target.value) })}>
          {[2, 3, 4, 5, 6].map(count => <option key={count}>{count}</option>)}</select></label>}
        {options.game === "orbit" && options.orbit_mode !== "training" && <label><input type="checkbox" checked={options.static || reduceMotion || window.innerWidth < 700} disabled={reduceMotion || window.innerWidth < 700}
          onChange={event => edit({ static: event.target.checked })} /> {t("Nieruchome cele", "Static targets")} {t("(włączane także dla długich odpowiedzi lub małego ekranu)", "(also enabled for long answers or a small screen)")}</label>}
        {options.game === "blocks" && <BlockModeSelect daily value={options.block_mode ?? "classic"} t={t}
          change={block_mode => edit({ block_mode })} />}
        {(options.game === "blocks" || options.game === "gems") && <label>{t("Odpowiedzi na pytania", "Question answers")}
          <select value={options.quiz} onChange={event => edit({ quiz: event.target.value as GameSettings["quiz"] })}>
            <option value="choice">{t("Wybieram odpowiedź", "Choose an answer")}</option>
            <option value="written">{t("Wpisuję odpowiedź", "Type an answer")}</option>
          </select></label>}
        <button className="primary" disabled={busy || !options.set_id} aria-busy={busy}>{t("Zagraj", "Play")}<BusyIndicator active={busy}/></button>
      </fieldset>
      {failed && <p role="alert">{t("Nie udało się rozpocząć. Sprawdź liczbę rozróżnialnych par w wybranym zakresie.",
        "Could not start. Check the number of distinguishable pairs in the selected scope.")}</p>}
    </form>
    {!!history.data?.length && <section className="panel">
      <h2>{t("Rozgrywki", "Games played")}</h2>
      <ul className="study-card-list">{history.data.map(item => <li key={item.id}><Link to={"/games/" + item.id}>
        {name(item.game, t)} · {item.title}</Link>{" · "}{item.status === "active" ? t("W toku", "In progress") :
          new Date(item.started_at).toLocaleString(settings.global.language)}</li>)}</ul>
    </section>}
  </>;
}

function Pairs({ state, t, locked, send }: { state: State; t: Translate; locked: boolean; send: Send }) {
  const [selected, setSelected] = useState<number | null>(null);
  const [expanded, setExpanded] = useState<Tile | null>(null);
  const dialog = useModal();
  const pairGrid = useRef<HTMLDivElement>(null);
  const returnToPair = useRef(false);
  useEffect(() => {
    if (locked || !returnToPair.current) return;
    returnToPair.current = false;
    if (document.activeElement === document.body) pairGrid.current?.querySelector<HTMLButtonElement>(".pair-select")?.focus();
  }, [locked, state.tiles]);
  const sideName = (tile: Tile) => (tile.side === "answer") === (state.settings.direction === "front")
    ? t("Pojęcie", "Term") : t("Definicja", "Definition");
  function pair(first: number, second: number) {
    if (locked || first === second || !state.tiles?.[first] || !state.tiles[second]) return;
    returnToPair.current = !!pairGrid.current?.contains(document.activeElement);
    setSelected(null); void send("pair", { first, second });
  }
  return <><p className="sr-only" role="status">{state.signal === "correct" ?
      t("Poprawna para. Zebrane pary", "Correct pair. Matched pairs") + " " + state.points :
      state.signal === "wrong" ? t("Błędna para. Sekundy kary", "Wrong pair. Penalty seconds") + " " + state.penalties : ""}</p>
    <div className="game-pairs" ref={pairGrid}>{state.tiles?.map((tile, index) => <div key={index} className="pair-cell">
    {tile && <><button className="pair-select"
    data-side={tile.side} draggable={!locked} disabled={locked} aria-pressed={selected === index}
    onClick={() => selected === null || selected === index ? setSelected(selected === index ? null : index) : pair(selected, index)}
    onDragStart={event => {
      event.dataTransfer.setData("text/plain", String(index)); event.dataTransfer.effectAllowed = "move";
    }}
    onDragOver={event => event.preventDefault()}
    onDrop={event => {
      event.preventDefault();
      const value = event.dataTransfer.getData("text/plain");
      if (/^\d+$/.test(value)) pair(Number(value), index);
    }}>
    <small>{sideName(tile)}</small>
    <span className="pair-preview">{tile.label}</span>
    </button><button type="button" className="pair-expand" aria-label={t("Powiększ kafelek", "Enlarge tile") + " " + (index + 1)}
      onClick={() => { setExpanded(tile); dialog.open(); }}>{t("Powiększ", "Enlarge")}</button></>}
  </div>)}</div>
    <Modal modal={dialog} className="pair-dialog" aria-label={t("Treść kafelka", "Tile content")} onClose={() => setExpanded(null)}>
      {expanded && <><h2>{sideName(expanded)}</h2><Rich text={expanded.label} /></>}
      <form method="dialog"><button data-dialog-focus>{t("Zamknij", "Close")}</button></form>
    </Modal></>;
}

function GemBoard({ state, t, locked, send, sound = false, volume = 80 }:
  { state: State; t: Translate; locked: boolean; send: Send; sound?: boolean; volume?: number }) {
  const [selected, setSelected] = useState<number | null>(null);
  const [suggestion, setSuggestion] = useState<{ revision: number; board: string; move: NonNullable<ReturnType<typeof gemHint>> } | null>(null);
  const grid = useRef<HTMLDivElement>(null);
  const drag = useRef<{index: number; x: number; y: number; pointer: number} | null>(null);
  const suppressClick = useRef(false);
  const [offset, setOffset] = useState<{index: number; x: number; y: number; target: number | null} | null>(null);
  const { frame, moving, swap } = useGemSwap(grid, send, state.settings.static, sound, volume);
  const broken = new Set(frame?.removed);
  const board = state.board?.join(",") ?? "";
  const hint = suggestion?.revision === state.revision && suggestion.board === board && !moving ? suggestion.move : null;
  function cancelGemDrag(){if(drag.current)suppressClick.current=true;drag.current=null;setOffset(null);}
  useEffect(() => {setSuggestion(null);cancelGemDrag();}, [state.id, state.revision, board, locked]);
  useEffect(()=>{
    const hide=()=>{if(document.hidden)cancelGemDrag();};
    window.addEventListener("blur",cancelGemDrag);document.addEventListener("visibilitychange",hide);
    return()=>{window.removeEventListener("blur",cancelGemDrag);document.removeEventListener("visibilitychange",hide);drag.current=null;};
  },[]);
  function choose(cell: number) {
    if (locked || moving) return;
    if (selected === null || !gemNeighbors(selected, cell)) {
      setSelected(selected === cell ? null : cell);
      return;
    }
    setSelected(null); setSuggestion(null); void swap(selected, cell);
  }
  function moveFocus(event: KeyboardEvent, index: number) {
    const row = Math.floor(index / 8), col = index % 8;
    const next = { ArrowLeft: col > 0 ? index - 1 : index, ArrowRight: col < 7 ? index + 1 : index,
      ArrowDown: row < 7 ? index + 8 : index, ArrowUp: row > 0 ? index - 8 : index }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    grid.current?.querySelector<HTMLButtonElement>('[data-cell="' + next + '"]')?.focus();
  }
  const cleared = state.cascades.reduce((sum, count) => sum + count, 0);
  return <div className="game-board-area gem-board-area">
    <div className="game-grid game-gems" ref={grid}
      data-gem-moving={moving || undefined} data-static={state.settings.static || undefined}
      aria-label={t("Plansza klejnotów", "Gem board")}>
      {(frame?.board ?? state.board)?.map((tile, index) => {
        const color = tile % 5 + 1;
        const marker = tile >= 5;
        const shatter = broken.has(index);
        return <button key={index} data-cell={index} data-color={color}
          data-neighbor={selected !== null && gemNeighbors(selected, index) || undefined}
          data-hint-swap={hint?.first === index || hint?.second === index || undefined}
          data-hint-line={hint?.cells.includes(index) || undefined}
          aria-disabled={locked || moving || undefined}
          aria-pressed={selected === index}
          aria-label={t("Pole", "Cell") + " " + (Math.floor(index / 8) + 1) + " × " + (index % 8 + 1) +
            " · " + t(gemNames[color - 1][0], gemNames[color - 1][1]) + (marker ? " · " + t("Pytanie", "Question") : "")}
          onPointerDown={event => {
            if(!event.isPrimary){cancelGemDrag();return;}
            if (locked || moving || drag.current || event.button !== 0) return;
            suppressClick.current = false;
            drag.current = {index, x:event.clientX, y:event.clientY, pointer:event.pointerId};
            event.currentTarget.setPointerCapture(event.pointerId);
          }}
          onPointerMove={event => {
            const start = drag.current;
            if (!start || start.pointer !== event.pointerId) return;
            const x = event.clientX - start.x, y = event.clientY - start.y;
            const size = event.currentTarget.clientWidth;
            const target = Math.abs(x) > Math.abs(y) ? start.index + Math.sign(x) : start.index + 8 * Math.sign(y);
            setOffset({index:start.index, x:Math.max(-size,Math.min(size,x)), y:Math.max(-size,Math.min(size,y)),
              target: Math.max(Math.abs(x),Math.abs(y)) >= size * .25 && gemNeighbors(start.index,target) ? target : null});
          }}
          onPointerUp={event => {
            const start = drag.current;
            if (!start || start.pointer!==event.pointerId) return;
            const rect = grid.current?.getBoundingClientRect();
            const x = event.clientX-start.x, y = event.clientY-start.y;
            const size = event.currentTarget.clientWidth;
            const target = Math.abs(x)>Math.abs(y) ? index+Math.sign(x) : index+8*Math.sign(y);
            suppressClick.current = Math.hypot(x,y)>10;
            drag.current = null; setOffset(null);
            if(event.currentTarget.hasPointerCapture(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
            if (Math.max(Math.abs(x),Math.abs(y))>=size*.25 && rect && event.clientX>=rect.left && event.clientX<=rect.right &&
                event.clientY>=rect.top && event.clientY<=rect.bottom && gemNeighbors(index,target) && !locked && !moving) {
              setSelected(null); setSuggestion(null); void swap(index,target);
            }
          }}
          onPointerCancel={cancelGemDrag} onLostPointerCapture={cancelGemDrag}
          data-drag-source={offset?.index===index || undefined} data-drag-target={offset?.target===index || undefined}
          onClick={() => {if (!suppressClick.current) choose(index); suppressClick.current=false;}} onKeyDown={event => moveFocus(event, index)}>
          <span className="gem-piece" style={offset?.index===index ? {transform: `translate(${offset.x}px,${offset.y}px)`, position:"relative", zIndex:3} : undefined} data-quiz={marker || undefined} aria-hidden="true">
            <span key={tile} className="gem-stone" data-gem={color} data-broken={shatter || undefined} />
            {marker && !shatter && <small>?</small>}
            {shatter && <span key={frame!.board.join("")} className="gem-fragments gem-stone" data-gem={color}>
              {Array.from({ length: 7 }, (_, shard) => <i key={shard} style={{
                "--direction": (shard * 51 + index * 17) + "deg",
                "--distance": (83 + (shard * 29 % 48)) + "%",
                "--size": (12 + (shard * 5 % 12)) + "%",
              } as CSSProperties} />)}
            </span>}
          </span>
        </button>;
      })}
    </div>
    <button type="button" disabled={locked || moving || !state.board} onClick={() => {
      const move = state.board && gemHint(state.board);
      setSelected(null);
      setSuggestion(move ? { revision: state.revision, board, move } : null);
    }}>{t("Pokaż możliwy ruch", "Show a possible move")}</button>
    <div className="gem-message" role="status">
      {hint ? t("Zamień pola oznaczone podwójnym obrysem. Kropki wskazują klejnoty do zbicia.",
        "Swap the two cells with double outlines. Dots mark the gems that will clear.") :
        selected !== null ? t("Wybierz sąsiedni klejnot.", "Choose an adjacent gem.") :
        state.signal === "invalid" ? t("Ta zamiana nie tworzy trójki.", "That swap does not make a match.") :
        state.signal === "cascade" && cleared ? <span className="gem-cleared" key={state.moves}>
          <strong>+{cleared * 10} {t("pkt", "pts")}</strong> · {t("Usunięte klejnoty", "Gems cleared")} {state.cascades.join(" + ")}
          {state.shuffled && " · " + t("Plansza przetasowana", "Board shuffled")}</span> :
        t("Zamień sąsiednie klejnoty i ułóż co najmniej trzy w linii.", "Swap adjacent gems to match at least three.")}
    </div>
  </div>;
}

export function BlockModeSelect({ value, t, change, daily = false }:
  { value: BlockMode; t: Translate; change: (mode: BlockMode) => void; daily?: boolean }) {
  return <label>{t("Wariant Klocków", "Blocks mode")}
    <select value={value} onChange={event => change(event.target.value as BlockMode)}>
      <option value="classic">{t("Klasyczny", "Classic")}</option>
      <option value="gentle">{t("Spokojna nauka", "Relaxed practice")}</option>
      <option value="challenges">{t("Wyzwania logiczne", "Logic challenges")}</option>
      {daily && <option value="daily">{t("Plansza dnia", "Daily puzzle")}</option>}
    </select>
  </label>;
}

export function OrbitModeSelect({ value, t, change }: { value: OrbitMode; t: Translate; change: (mode: OrbitMode) => void }) {
  return <label>{t("Wariant Orbit", "Orbits mode")}<select value={value}
    onChange={event => change(event.target.value as OrbitMode)}>
    <option value="timed">{t("Runda 60 sekund", "60-second round")}</option>
    <option value="training">{t("Trening bez czasu", "Untimed practice")}</option>
  </select></label>;
}

export function OrbitPaceSelect({ t, value, change }: { t: Translate; value: OrbitPace; change: (pace: OrbitPace) => void }) {
  return <label><input type="checkbox" checked={value === "adaptive"} onChange={event => change(event.target.checked ? "adaptive" : "free")} />
    {t("Tempo adaptacyjne", "Adaptive pace")}</label>;
}

function PuzzleQuestion({ state, t, locked, send }: { state: State; t: Translate; locked: boolean; send: Send }) {
  const [value, setValue] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (state.settings.game === "blocks" || state.settings.game === "gems") heading.current?.focus({ preventScroll: true });
  }, [state.settings.game, state.question?.number, state.phase]);
  return <section className={"panel catalog-form game-question" + (state.settings.game === "gems" ? " gem-question" : "")}>
    <h2 ref={heading} tabIndex={-1}>{t("Pytanie", "Question")}</h2>
    <Rich text={state.question!.prompt} />
    {state.feedback ? <>
      <p role="status">{t("Poprawna odpowiedź", "Correct answer")} · <strong>{state.feedback.expected}</strong></p>
      {state.feedback.explanation && <Rich text={state.feedback.explanation} />}
      <button className="primary" disabled={locked} onClick={() => void send("next")}>{t("Dalej", "Next")}</button>
    </> : state.question?.options ? <div className="form-actions">
      {state.question.options.map((option, target) => <button key={target} disabled={locked}
        onClick={() => void send("answer", { target })}>{option}</button>)}
    </div> : <form className="catalog-form" onSubmit={event => { event.preventDefault(); void send("answer", { text: value }); }}>
      <label>{t("Twoja odpowiedź", "Your answer")}<input value={value} maxLength={4000} disabled={locked}
        onChange={event => setValue(event.target.value)} /></label>
      <button className="primary" disabled={locked || !value.trim()}>{t("Sprawdź", "Check")}</button>
    </form>}
    {!state.feedback && <button disabled={locked} onClick={() => void send("answer")}>{t("Nie wiem", "I don't know")}</button>}
  </section>;
}

export function SharedGame({ state, t, locked, send, volume = 80 }:
  { state: GameState; t: Translate; locked: boolean; send: Send; volume?: number }) {
  const [sound, setSound] = useState(state.settings.sound ?? true);
  const blockAudio = useRef<AudioContext | null>(null);
  const puzzleArea=useRef<HTMLDivElement>(null);
  const previousPhase=useRef(state.phase);
  const pointerPhase=useRef<GameState["phase"]|null>(null);
  const stageEvents={
    onPointerDownCapture:()=>{pointerPhase.current=state.phase;},
    onClickCapture:(event:React.MouseEvent)=>{if(event.detail>0&&pointerPhase.current!==null&&pointerPhase.current!==state.phase){event.preventDefault();event.stopPropagation();}pointerPhase.current=null;},
  };
  useEffect(()=>{
    if(previousPhase.current!==state.phase&&state.phase==="play"&&(state.settings.game==="blocks"||state.settings.game==="gems")){
      const area=puzzleArea.current;area?.querySelector<HTMLElement>(".block-tray button:not(:disabled), .game-grid button:not(:disabled)")?.focus({preventScroll:true});
    }
    previousPhase.current=state.phase;
  },[state.phase,state.settings.game]);
  function changeBlockSound(enabled: boolean) {
    setSound(enabled);
    if (!enabled && blockAudio.current) {
      void blockAudio.current.close().catch(() => undefined);
      blockAudio.current = null;
    }
  }
  useEffect(() => () => {
    const audio = blockAudio.current;
    if (audio) window.setTimeout(() => { void audio.close().catch(() => undefined); }, 450);
    blockAudio.current = null;
  }, []);
  const game = state.settings.game;
  if (game === "orbit") return state.question ? <Orbit {...{state, t, locked, send}} /> : null;
  if (game === "blocks") return <section className="block-game">
    {state.challenge && <p className="block-challenge" role="status">
      {state.daily ? t("Plansza dnia", "Daily puzzle") + " · " + state.daily.day :
        t("Wyzwanie", "Challenge") + " " + state.challenge.number + "/" + state.challenge.total} · {
        t("Usuń linie", "Clear lines")} {state.challenge.cleared}/{state.challenge.goal}
    </p>}
    {state.challenge?.failed && <div className="form-actions">
      <p>{t("Cel nie został osiągnięty.", "The goal was missed.")}</p>
      <button type="button" disabled={locked} onClick={() => void send("retry_challenge")}>{t("Ponów wyzwanie", "Retry challenge")}</button>
    </div>}
    <p className="puzzle-stage-score">{t("Punkty","Points")} · {state.points} · {t("Usunięte linie","Lines cleared")} · {state.lines}</p>
    <div className="puzzle-stage" ref={puzzleArea} data-phase={state.phase} {...stageEvents}>
      {(state.phase === "question" || state.phase === "feedback") && state.question && <>
        <label className="block-sound"><input type="checkbox" checked={sound} onChange={event => changeBlockSound(event.target.checked)} />{t("Dźwięki klocków", "Block sounds")}</label>
        <PuzzleQuestion key={state.question.number} {...{state, t, locked, send}} />
      </>}
      {state.phase === "play" && <BlockBoard {...{state, t, send, sound, volume}} locked={locked || !!state.challenge?.failed}
        setSound={changeBlockSound} audio={blockAudio} />}
    </div>
  </section>;
  if (game === "gems") return <section className="gem-game">
    <dl className="gem-score">
      <div><dt>{t("Punkty", "Points")}</dt><dd key={state.points}>{state.points}</dd></div>
      <div data-low={(state.moves ?? 0) <= 5 || undefined}><dt>{t("Ruchy", "Moves")}</dt><dd key={state.moves}>{state.moves}</dd></div>
    </dl>
    <label className="gem-sound"><input type="checkbox" checked={sound} onChange={event => setSound(event.target.checked)} />
      {t("Dźwięki klejnotów", "Gem sounds")}</label>
    <div className="puzzle-stage" ref={puzzleArea} data-phase={state.phase} {...stageEvents}>
      {(state.phase === "question" || state.phase === "feedback") && state.question &&
        <PuzzleQuestion key={state.question.number} {...{state, t, locked, send}} />}
      {state.phase === "play" && <GemBoard {...{state, t, locked, send, sound, volume}} />}
    </div>
  </section>;
  return <>
    {state.phase === "feedback" && state.feedback && game === "pairs" && <p role="status">{t("Poprawna para", "Correct pair")}: <strong>{state.feedback.prompt} — {state.feedback.expected}</strong> <span>{t("Twój wybór","Your choice")}: {state.feedback.given}</span> {state.feedback.explanation}</p>}
    {state.phase === "feedback" && <button disabled={locked} onClick={() => void send("next")}>{t("Dalej", "Continue")}</button>}
    {state.phase === "play" && game === "pairs" && <Pairs {...{state, t, locked, send}} />}
    {state.phase === "question" && <PuzzleQuestion {...{state, t, locked, send}} />}
  </>;
}

export function GameTutorial({ game, t }: { game: Game; t: Translate }) {
  const modal = useModal();
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" onClick={() => { setOpen(true); modal.open(); }}>
      {t("Wypróbuj ruch", "Try a move")}
    </button>
    <Modal modal={modal} className="game-tutorial" aria-labelledby="game-tutorial-title" onClose={() => setOpen(false)}>
      <h2 id="game-tutorial-title">{name(game, t)}</h2>
      <button type="button" data-dialog-focus onClick={modal.close}>{t("Zamknij", "Close")}</button>
      {open && <TutorialBoard game={game} t={t} />}
    </Modal>
  </>;
}

function TutorialBoard({ game, t }: { game: Game; t: Translate }) {
  const [finished, setFinished] = useState(false);
  const [wrong, setWrong] = useState(false);
  const [state, setState] = useState<GameState>(() => {
    const board = Array.from({ length: 64 }, (_, i) => game === "blocks" ? Number(i < 6) : (Math.floor(i / 8) + i % 8) % 5);
    if (game === "gems") {
      board.splice(0, 3, 0, 0, 1);
      board.splice(8, 3, 1, 2, 0);
    }
    return { id: "tutorial", status: "active", phase: "play", revision: 0, title: "", can_play: true,
      paused: false, running: false, points: 0, elapsed_ms: 0, mistakes: 0, penalties: 0,
      moves: game === "gems" ? 1 : null, signal: null, lines: 0, cascades: [], shuffled: false, board,
      settings: { game, set_id: "", direction: "back", stars: false, sound: false, pairs: 2, static: true, ranked: false, quiz: "choice" },
      tiles: [{ label: "kot", side: "prompt" }, { label: "dog", side: "answer" },
        { label: "pies", side: "prompt" }, { label: "cat", side: "answer" }],
      pieces: [FIGURES[1], null, null], question: { number: 0, prompt: "kot", options: ["cat", "dog"] } };
  });
  const instructions = {
    pairs: t("Połącz kot z cat.", "Match kot with cat."),
    orbit: t("Wybierz cat kliknięciem lub klawiszem 1.", "Choose cat by clicking or pressing 1."),
    blocks: t("Połóż klocek na dwóch wolnych polach górnego rzędu.", "Place the piece in the two empty squares in the top row."),
    gems: t("Zamień trzeci klejnot górnego rzędu z tym poniżej.", "Swap the third gem in the top row with the gem below it."),
  };
  const send: Send = async (action, values, present) => {
    if (finished) return;
    const { first, second, target, cell } = (values ?? {}) as Record<string, number>;
    const matchesPair = game === "pairs" && action === "pair" && Math.min(first, second) === 0 && Math.max(first, second) === 3;
    const picksCat = game === "orbit" && action === "pick" && target === 0;
    const placesBlock = game === "blocks" && action === "place" && cell === 6 &&
      blockPlacement(state.board!, FIGURES[1], cellAnchor(cell)).valid;
    const swapsGems = game === "gems" && action === "swap" && Math.min(first, second) === 2 && Math.max(first, second) === 10;
    if (!(matchesPair || picksCat || placesBlock || swapsGems)) {
      setWrong(true);
      await present?.({ signal: "invalid" });
      return;
    }
    setWrong(false);
    if (swapsGems) {
      const board = gemSwap(state.board!, first, second);
      const removed = Array.from(gemMatches(board));
      await present?.({ signal: "cascade", gem_steps: [{ board, removed }] });
      setState({ ...state, board: state.board!.map((_, i) => (Math.floor(i / 8) + i % 8) % 5) });
    } else if (placesBlock) {
      setState({ ...state, board: state.board!.map(() => 0), pieces: [null, null, null], lines: 1 });
    } else if (matchesPair) {
      setState({ ...state, tiles: state.tiles!.map((tile, i) => i === 0 || i === 3 ? null : tile) });
    }
    setFinished(true);
  };
  return <>
    <p>{instructions[game]}</p>
    <SharedGame state={state} t={t} locked={finished} send={send} />
    <p role="status">{finished ? t("Gotowe", "Done") : wrong ? t("Spróbuj wykonać pokazany ruch.", "Try the indicated move.") : ""}</p>
  </>;
}

function GameResult({ state, t, language }: { state: State; t: Translate; language: string }) {
  const pairGame = state.settings.game === "pairs";
  return <div className="game-results">
    <GameStudyResult result={{ study_summary: state.study_summary, errors: state.errors }}
      pairs={pairGame} direction={state.settings.direction} t={t} />
    {!(state.settings.game === "orbit" && state.settings.orbit_mode === "training" || state.settings.game === "pairs" && state.settings.pair_training) && <section className="panel">
      <h2>{t("Osobiste rekordy", "Personal records")}</h2>
      {state.daily && <p>{state.daily.day} · {state.daily.assisted
        ? t("Z podpowiedzią", "With hint") : t("Bez podpowiedzi", "Without hint")}</p>}
      <ol className="study-card-list">
        {state.records?.map(item => <li key={item.id}>
          <strong>{item.rank}. {pairGame ? seconds(item.elapsed_ms) : item.points + " " + t("pkt", "pts")}</strong> · {new Date(item.created_at).toLocaleString(language)}
          {item.id === state.id && " · " + t("Ta rozgrywka", "This game")}
        </li>)}
      </ol>
    </section>}
  </div>;
}

function tone(context: AudioContext, signal: Signal, volume: number) {
  if (!volume) return;
  const oscillator = context.createOscillator();
  const wave = context.createGain();
  oscillator.type = "sine";
  const start = context.currentTime;
  const good = signal !== "wrong" && signal !== "invalid";
  oscillator.frequency.setValueAtTime(good ? 440 : 260, start);
  oscillator.frequency.setValueAtTime(good ? 660 : 190, start + .07);
  wave.gain.setValueAtTime(Math.max(.001, .075 * volume / 100), start);
  wave.gain.exponentialRampToValueAtTime(.001, start + .15);
  oscillator.connect(wave).connect(context.destination);
  oscillator.start(start); oscillator.stop(start + .16);
}

export function GameSession({ settings, t, offline }: Props) {
  const confirm=useConfirm();
  const { id = "" } = useParams();
  const query = useQueryClient();
  const navigate = useNavigate();
  const session = useQuery({ queryKey: [...rootKey, id], queryFn: () => api<State>("games/" + id) });
  const [showingSwap, setShowingSwap] = useState<State | null>(null);
  const state = showingSwap?.id === id ? showingSwap : session.data;
  const current = useRef(state);
  current.current = state;
  const audio = useRef<AudioContext | null>(null);
  const request = useRef(false);
  const conceal = useRef<Promise<unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [covered, setCovered] = useState(document.hidden);
  const [time, setTime] = useState(0);
  const refetch = session.refetch;
  const installation = settings.installation_id;
  const rematchRequest = useRef<{ id: string; settings: ReturnType<typeof newGameSettings>; command: ReturnType<typeof envelope> }>(undefined);

  async function rematch(previous: State) {
    if (offline || request.current) return;
    request.current = true;
    setBusy(true);
    setMessage("");
    const payload = rematchRequest.current?.id === previous.id ? rematchRequest.current : {
      id: previous.id, command: envelope(settings),
      settings: newGameSettings(previous.settings, settings.local.reduce_motion ?? settings.global.reduce_motion),
    };
    rematchRequest.current = payload;
    try {
      const result = await api<{ id: string }>("games", { ...payload.command, settings: payload.settings });
      rematchRequest.current = undefined;
      void query.invalidateQueries({ queryKey: [...rootKey, "history"] });
      navigate("/games/" + result.id);
    } catch (error) {
      if (!canRetryCommand(error)) rematchRequest.current = undefined;
      setMessage(errorMessage(error, t, true) ?? t("Nie udało się rozpocząć rewanżu.", "Could not start the rematch."));
    } finally {
      request.current = false;
      setBusy(false);
    }
  }

  const send = useCallback<Send>(async (action, values = {}, present) => {
    const previous = current.current;
    if (!previous || offline || request.current) return;
    request.current = true;
    setBusy(true); setMessage("");
    if (present) setShowingSwap(previous);
    if (!present && previous.settings.sound && typeof AudioContext !== "undefined") {
      try {
        audio.current ??= new AudioContext();
        void audio.current.resume().catch(() => undefined);
      } catch { /* Playback is optional. */ }
    }
    try {
      const reply = await api<State>("games/" + id + "/action", { ...envelope(settings, previous.revision), operation: { action, ...values } });
      if (action === "restart" && reply.id !== id) {
        void query.invalidateQueries({ queryKey: [...rootKey, "history"] });
        navigate("/games/" + reply.id);
      } else {
        if (present) await present(reply);
        query.setQueryData<State>([...rootKey, id], stored => stored && stored.revision > reply.revision ? stored : reply);
        if (!present && reply.signal && audio.current) tone(audio.current, reply.signal, settings.local.volume ?? settings.global.volume);
      }
    } catch {
      setMessage(t("Stan gry się zmienił. Odświeżono planszę.", "The game state changed. The board was refreshed."));
      await refetch();
    } finally { request.current = false; setBusy(false); if (present) setShowingSwap(null); }
  }, [id, navigate, offline, query, refetch, settings, t]);

  useEffect(() => {
    function hide() {
      const snapshot = current.current;
      if (!snapshot?.can_play || snapshot.paused || snapshot.status !== "active" || conceal.current) return;
      conceal.current = sessionFetch("games/" + id + "/action", { method: "POST", keepalive: true,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ operation_id: randomUUID(), installation_id: installation,
          base_revision: snapshot.revision, operation: { action: "conceal" } }) })
        .catch(() => undefined).finally(() => { conceal.current = null; });
    }
    async function visibility() {
      if (document.hidden) { setCovered(true); hide(); }
      else { await conceal.current; await refetch(); if (!document.hidden) setCovered(false); }
    }
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("pagehide", hide);
    return () => {
      hide();
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("pagehide", hide);
    };
  }, [id, installation, refetch]);
  useEffect(() => () => { void audio.current?.close(); }, []);

  useEffect(() => {
    if (!state) return;
    let fetched = false;
    const start = performance.now();
    function tick() {
      if (!state) return;
      const passed = state.elapsed_ms + (state.running ? performance.now() - start : 0);
      setTime(passed);
      if (!fetched && state.status === "active" && state.settings.game === "orbit" &&
          state.settings.orbit_mode !== "training" && passed >= ORBIT_DURATION && !offline) {
        fetched = true; void refetch();
      }
    }
    tick();
    if (!state.running || state.settings.game === "orbit" && state.settings.orbit_mode === "training") return;
    const handle = window.setInterval(tick, 100);
    return () => window.clearInterval(handle);
  }, [offline, refetch, state]);

  if (!state) return <p role={session.isError ? "alert" : "status"}>{session.isError ?
    t("Nie można otworzyć gry.", "Could not open the game.") : t("Wczytywanie gry…", "Loading the game…")}</p>;
  const game = state.settings.game;
  const training = game === "orbit" && state.settings.orbit_mode === "training";
  const active = state.status === "active";
  const visible = active && !covered && !state.paused;
  const locked = busy || offline || !state.can_play;
  const measured = state.running ? Math.max(time, state.elapsed_ms) : state.elapsed_ms;
  const remaining = Math.max(0, ORBIT_DURATION - measured);
  const reduceMotion = settings.local.reduce_motion ?? settings.global.reduce_motion;
  return <section className="game-session">
    <Link to={"/games?" + new URLSearchParams({ set: state.settings.set_id, game })}>{t("← Gry", "← Games")}</Link>
    <h1 id="page-title" tabIndex={-1}>{name(game, t)} · {state.title}</h1>
    {message && <p role="alert">{message}</p>}
    {game === "orbit" ? <OrbitHud state={state} remaining={active && !training ? remaining : undefined} t={t} hideTime={settings.local.hide_time ?? settings.global.hide_time} reduceMotion={reduceMotion} /> : <div className="game-stats">
      {game === "pairs" ? <span>{t("Czas z karami", "Time with penalties")} <strong>{seconds(measured + (active ? state.penalties * 1000 : 0))}</strong></span> :
        (game !== "gems" || !visible) && <span>{t("Punkty", "Points")} <strong>{state.points}</strong></span>}
      {game === "gems" && !visible && <span>{t("Ruchy", "Moves")} <strong>{state.moves}</strong></span>}
      <span>{t("Błędy", "Mistakes")} <strong>{state.mistakes}</strong></span>
    </div>}
    {confirm.dialog}
    {active && <div className="form-actions game-actions">
      {!state.can_play && <button disabled={busy || offline} onClick={() => {
        if (window.confirm(t("Przejąć rozgrywkę na tym urządzeniu?", "Take over the game on this device?"))) void send("takeover");
      }}>{t("Przejmij grę", "Take over game")}</button>}
      {state.paused ? <button className="primary" disabled={locked || covered} onClick={() => void send("resume")}>{t("Wznów", "Resume")}</button> :
        <button disabled={locked} onClick={() => void send("pause")}>{t("Pauza", "Pause")}</button>}
      <button disabled={locked} onClick={async () => {
        if(await confirm.ask({title:t("Rozpocząć grę od nowa?","Restart game?"),consequence:t("Bieżąca rozgrywka zostanie zastąpiona.","Your current round will be replaced."),accept:t("Od nowa","Restart"),cancel:t("Anuluj","Cancel")}))void send("restart");
      }}>{t("Od nowa", "Restart")}</button>
    </div>}
    {active && !visible && <section className="panel game-covered"><h2>{t("Plansza zasłonięta", "Board covered")}</h2>
      {state.settings.ranked && <p>{t("Czas w wariancie na rekord biegnie dalej.", "The timer continues in the record variant.")}</p>}
    </section>}
    {visible && <>
      {!state.can_play && <p role="status">{t("Rozgrywka jest aktywna na innym urządzeniu.", "The game is active on another device.")}</p>}
      {game === "pairs" && <>
        {state.signal === "wrong" && <p>{t("Błędna para · +1 s", "Wrong pair · +1 s")}</p>}
        <SharedGame state={state} t={t} locked={locked} send={send} />
      </>}
      {game === "orbit" && state.question && <Orbit state={state} t={t} locked={locked || !training && remaining === 0} send={send} reduceMotion={reduceMotion} />}
      {(game === "blocks" || game === "gems") &&
        <SharedGame key={state.id} {...{state, t, locked, send}} volume={settings.local.volume ?? settings.global.volume} />}
    </>}
    {!active && <>
      {state.status === "closed" && state.challenge && <p role="status">{state.daily
        ? t("Plansza dnia rozwiązana.", "Daily puzzle solved.")
        : t("Wszystkie wyzwania ukończone.", "All challenges completed.")}</p>}
      <div className="form-actions game-actions">
        <button className="primary" disabled={busy || offline} onClick={() => void rematch(state)}>{t("Zagraj ponownie", "Play again")}</button>
      </div>
      <GameResult key={state.id} state={state} t={t} language={settings.global.language} />
      {game === "blocks" && <BlockResult key={state.id} result={state} t={t} />}
    </>}
  </section>;
}
