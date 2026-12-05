import { randomUUID } from "./uuid";
import { useCallback, useEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, envelope, type Settings } from "./api";
import { Rich } from "./cardMedia";
import type { Translate } from "./i18n";
import { useGemSwap, type GemSend, type GemStep } from "./gemSwap";

type Game = "pairs" | "orbit" | "blocks" | "gems";
type GameSettings = { game: Game; set_id: string; direction: "front" | "back"; stars: boolean; sound: boolean;
  pairs: number; static: boolean; ranked: boolean; quiz: "choice" | "written" };
type GameHistory = { id: string; status: string; game: Game; title: string; started_at: string; points: number | null };
type GameError = { prompt: string; given: string; expected: string; explanation: string };
type Tile = { label: string; side: "prompt" | "answer" };
type Figure = [number, number][];
type Question = { number: number; prompt: string; options: string[] | null };
type Signal = "correct" | "wrong" | "invalid" | "placed" | "cascade";
export type GameState = { id: string; status: string; revision: number; settings: GameSettings; title: string; paused: boolean;
  can_play: boolean; running: boolean; phase: "play" | "question" | "feedback" | "done";
  points: number; elapsed_ms: number; mistakes: number; penalties: number; moves: number | null;
  signal: Signal | null; lines: number; cascades: number[]; shuffled: boolean; tiles?: (Tile | null)[];
  pieces?: (Figure | null)[]; board?: number[]; question?: Question; errors?: GameError[]; gem_steps?: GemStep[];
  feedback?: GameError & { correct_target: number | null };
  records?: { id: string; points: number; elapsed_ms: number; created_at: string; rank: number }[] };
type Props = { settings: Settings; t: Translate; offline: boolean };
type Send = GemSend;
type State = GameState;
const types = ["pairs", "orbit", "blocks", "gems"] as const;
const rootKey = ["study", "games"];
const gemNames = [["Rubin", "Ruby"], ["Szafir", "Sapphire"], ["Szmaragd", "Emerald"],
  ["Bursztyn", "Amber"], ["Ametyst", "Amethyst"]] as const;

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

export function GamesSetup({ settings, t, offline }: Props) {
  const [params] = useSearchParams();
  const reduceMotion = settings.local.reduce_motion ?? settings.global.reduce_motion;
  const [options, setOptions] = useState<GameSettings>(() => ({
    game: "pairs", set_id: params.get("set") ?? "", direction: "front", stars: false, sound: false, ranked: false,
    quiz: "choice", pairs: 6, static: reduceMotion || matchMedia("(prefers-reduced-motion: reduce)").matches,
  }));
  const [gemSound, setGemSound] = useState(true);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const navigate = useNavigate();
  const query = useQueryClient();
  const catalog = useQuery({ queryKey: ["library", "games"], queryFn: () =>
    api<{ items: { id: string; kind: string; title: string; card_count: number }[] }>("catalog") });
  const history = useQuery({ queryKey: [...rootKey, "history"], queryFn: () => api<GameHistory[]>("games") });
  const sets = catalog.data?.items.filter(item => item.kind === "set" && item.card_count > 0) ?? [];
  function edit(value: Partial<GameSettings>) { setOptions(current => ({ ...current, ...value })); setFailed(false); }
  async function start() {
    setBusy(true); setFailed(false);
    try {
      const session = await api<{ id: string }>("games", { ...envelope(settings), settings: { ...options,
        sound: options.game === "gems" ? gemSound : options.sound,
        ranked: (options.game === "pairs" || options.game === "orbit") && options.ranked,
        static: options.static || reduceMotion,
        seed: crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648 } });
      void query.invalidateQueries({ queryKey: [...rootKey, "history"] });
      navigate("/games/" + session.id);
    } catch { setFailed(true); }
    finally { setBusy(false); }
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Gry", "Games")}</h1>
    <div className="game-types" aria-label={t("Wybór gry", "Choose a game")}>
      {types.map((game, index) => <button key={game} aria-pressed={game === options.game}
        onClick={() => edit({ game })}>{game === "gems" ? <span className="gem-icon" aria-hidden="true" /> :
          <span aria-hidden="true">{["◈", "◉", "▦"][index]}</span>}{name(game, t)}</button>)}
    </div>
    <details className="panel game-help" open><summary>{t("Jak grać", "How to play")}</summary><p>{rules(options.game, t)}</p>
      <p>{options.game === "pairs" || options.game === "orbit" ?
        t("Potrzebujesz co najmniej dwóch rozróżnialnych par.", "You need at least two distinguishable pairs.") :
        t("Potrzebujesz co najmniej sześciu rozróżnialnych par.", "You need at least six distinguishable pairs.")}</p>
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
        <label><input type="checkbox" checked={options.game === "gems" ? gemSound : options.sound}
          onChange={event => options.game === "gems" ? setGemSound(event.target.checked) : edit({ sound: event.target.checked })} />
          {" "}{t("Dźwięki gry", "Game sounds")}</label>
        {(options.game === "pairs" || options.game === "orbit") && <label>
          <input type="checkbox" checked={options.ranked} onChange={event => edit({ ranked: event.target.checked })} />
          {" "}{t("Wariant na rekord · czas biegnie podczas pauzy", "Record variant · timer continues during pause")}</label>}
        {options.game === "pairs" && <label>{t("Maksymalna liczba par", "Maximum pairs")}<select value={options.pairs}
          onChange={event => edit({ pairs: Number(event.target.value) })}>
          {[2, 3, 4, 5, 6].map(count => <option key={count}>{count}</option>)}</select></label>}
        {options.game === "orbit" && <label><input type="checkbox" checked={options.static || reduceMotion} disabled={reduceMotion}
          onChange={event => edit({ static: event.target.checked })} /> {t("Nieruchome cele", "Static targets")}</label>}
        {(options.game === "blocks" || options.game === "gems") && <label>{t("Odpowiedzi na pytania", "Question answers")}
          <select value={options.quiz} onChange={event => edit({ quiz: event.target.value as GameSettings["quiz"] })}>
            <option value="choice">{t("Wybieram odpowiedź", "Choose an answer")}</option>
            <option value="written">{t("Wpisuję odpowiedź", "Type an answer")}</option>
          </select></label>}
        <button className="primary" disabled={!options.set_id}>{t("Zagraj", "Play")}</button>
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
  function pair(first: number, second: number) {
    if (locked || first === second || !state.tiles?.[first] || !state.tiles[second]) return;
    setSelected(null); void send("pair", { first, second });
  }
  return <div className="game-pairs">{state.tiles?.map((tile, index) => tile ? <button
    key={index} data-side={tile.side} draggable={!locked} disabled={locked} aria-pressed={selected === index}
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
    <small>{(tile.side === "answer") === (state.settings.direction === "front") ? t("Pojęcie", "Term") : t("Definicja", "Definition")}</small>
    <span>{tile.label}</span>
  </button> : <span aria-hidden="true" key={index} />)}</div>;
}

function Orbit({ state, t, locked, send }: { state: State; t: Translate; locked: boolean; send: Send }) {
  const question = state.question!;
  const next = useCallback(() => { void send("next"); }, [send]);
  useEffect(() => {
    if (locked) return;
    function press(event: globalThis.KeyboardEvent) {
      if (event.repeat || event.altKey || event.ctrlKey || event.metaKey ||
          (event.target instanceof HTMLElement && event.target.closest("input,textarea,select,[contenteditable=true]"))) return;
      if (state.phase === "feedback" && event.key === "Enter" &&
          !(event.target instanceof HTMLElement && event.target.closest("button,a"))) {
        event.preventDefault(); next();
      }
      if (state.phase !== "feedback" && /^[1-4]$/.test(event.key) && Number(event.key) <= (question.options?.length ?? 0)) {
        event.preventDefault(); void send("pick", { target: Number(event.key) - 1 });
      }
    }
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [locked, next, question.options?.length, send, state.phase]);
  return <section className="game-orbit panel">
    <Rich text={question.prompt} />
    <div className={"orbit-targets" + (!state.settings.static && !state.feedback ? " orbit-moving" : "")}>
      {question.options?.map((option, index) => <button key={index} data-correct={state.feedback?.correct_target === index || undefined}
        aria-disabled={Boolean(state.feedback) || locked} onClick={() => { if (!locked && !state.feedback) void send("pick", { target: index }); }}>
        <span aria-hidden="true">{index + 1}</span> {option}
      </button>)}
    </div>
    {state.feedback && <div role="status" className="game-feedback">
      <p>{t("Poprawna odpowiedź", "Correct answer")} · <strong>{state.feedback.expected}</strong></p>
      {state.feedback.explanation && <Rich text={state.feedback.explanation} />}
      <button className="primary" disabled={locked} onClick={next}>{t("Dalej", "Next")}</button>
    </div>}
  </section>;
}

function FigurePreview({ piece }: { piece: Figure }) {
  return <span aria-hidden="true" className="game-figure">{Array.from({ length: 9 }, (_, i) =>
    <span key={i} data-filled={piece.some(([r, c]) => r * 3 + c === i) || undefined} />)}</span>;
}

function neighbors(first: number, second: number) {
  return Math.abs(Math.floor(first / 8) - Math.floor(second / 8)) + Math.abs(first % 8 - second % 8) === 1;
}

function Board({ state, t, locked, send, sound = false, volume = 80 }:
  { state: State; t: Translate; locked: boolean; send: Send; sound?: boolean; volume?: number }) {
  const [selected, setSelected] = useState<number | null>(null);
  const grid = useRef<HTMLDivElement>(null);
  const gems = state.settings.game === "gems";
  const { frame, moving, swap } = useGemSwap(grid, send, state.settings.static, sound, volume);
  const broken = new Set(frame?.removed);
  function choose(cell: number) {
    if (locked || moving) return;
    if (gems) {
      if (selected === null || !neighbors(selected, cell)) {
        setSelected(selected === cell ? null : cell);
        return;
      }
      setSelected(null); void swap(selected, cell);
    } else if (selected !== null) {
      setSelected(null); void send("place", { piece: selected, cell });
    }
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
  return <div className={gems ? "game-board-area gem-board-area" : "game-board-area"}>
    <div className={"game-grid " + (gems ? "game-gems" : "game-blocks")} ref={grid}
      data-gem-moving={moving || undefined} data-static={gems && state.settings.static || undefined}
      aria-label={gems ? t("Plansza klejnotów", "Gem board") : t("Plansza klocków", "Block board")}>
      {(frame?.board ?? state.board)?.map((tile, index) => {
        const color = gems ? tile % 5 + 1 : tile;
        const marker = gems && tile >= 5;
        const shatter = broken.has(index);
        return <button key={index} data-cell={index} data-color={color}
          data-neighbor={gems && selected !== null && neighbors(selected, index) || undefined}
          disabled={!gems && locked} aria-disabled={gems && (locked || moving) || undefined}
          aria-pressed={gems ? selected === index : undefined}
          aria-label={t("Pole", "Cell") + " " + (Math.floor(index / 8) + 1) + " × " + (index % 8 + 1) +
            (gems ? " · " + t(gemNames[color - 1][0], gemNames[color - 1][1]) + (marker ? " · " + t("Pytanie", "Question") : "") :
              tile ? " · " + t("Zajęte", "Occupied") : "")}
          onClick={() => choose(index)} onKeyDown={event => moveFocus(event, index)}>
          {gems && <span className="gem-piece" data-quiz={marker || undefined} aria-hidden="true">
            <span key={tile} className="gem-stone" data-gem={color} data-broken={shatter || undefined} />
            {marker && !shatter && <small>?</small>}
            {shatter && <span key={frame!.board.join("")} className="gem-fragments gem-stone" data-gem={color}>
              {Array.from({ length: 7 }, (_, shard) => <i key={shard} style={{
                "--direction": (shard * 51 + index * 17) + "deg",
                "--distance": (83 + (shard * 29 % 48)) + "%",
                "--size": (12 + (shard * 5 % 12)) + "%",
              } as CSSProperties} />)}
            </span>}
          </span>}
        </button>;
      })}
    </div>
    {gems && <div className="gem-message" role="status">
      {selected !== null ? t("Wybierz sąsiedni klejnot.", "Choose an adjacent gem.") :
        state.signal === "invalid" ? t("Ta zamiana nie tworzy trójki.", "That swap does not make a match.") :
        state.signal === "cascade" && cleared ? <span className="gem-cleared" key={state.moves}>
          <strong>+{cleared * 10} {t("pkt", "pts")}</strong> · {t("Usunięte klejnoty", "Gems cleared")} {state.cascades.join(" + ")}
          {state.shuffled && " · " + t("Plansza przetasowana", "Board shuffled")}</span> :
        t("Zamień sąsiednie klejnoty i ułóż co najmniej trzy w linii.", "Swap adjacent gems to match at least three.")}
    </div>}
    {!gems && <div className="game-pieces" aria-label={t("Figury", "Pieces")}>{state.pieces?.map((piece, index) => piece ?
      <button key={index} disabled={locked} aria-label={t("Figura", "Piece") + " " + (index + 1) + " · " + piece.length + " " + t("pól", "cells")}
        aria-pressed={selected === index} onClick={() => setSelected(selected === index ? null : index)}>
        <FigurePreview piece={piece} />
      </button> : <span key={index} aria-hidden="true" />)}</div>}
  </div>;
}

function PuzzleQuestion({ state, t, locked, send }: { state: State; t: Translate; locked: boolean; send: Send }) {
  const [value, setValue] = useState("");
  return <section className={"panel catalog-form game-question" + (state.settings.game === "gems" ? " gem-question" : "")}>
    <h2>{t("Pytanie", "Question")}</h2>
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
  const game = state.settings.game;
  if (game === "gems") return <section className="gem-game">
    <dl className="gem-score">
      <div><dt>{t("Punkty", "Points")}</dt><dd key={state.points}>{state.points}</dd></div>
      <div data-low={(state.moves ?? 0) <= 5 || undefined}><dt>{t("Ruchy", "Moves")}</dt><dd key={state.moves}>{state.moves}</dd></div>
    </dl>
    <label className="gem-sound"><input type="checkbox" checked={sound} onChange={event => setSound(event.target.checked)} />
      {t("Dźwięki klejnotów", "Gem sounds")}</label>
    {(state.phase === "question" || state.phase === "feedback") && state.question &&
      <PuzzleQuestion key={state.question.number} {...{state, t, locked, send}} />}
    {state.phase === "play" && <Board {...{state, t, locked, send, sound, volume}} />}
  </section>;
  return <>
    {state.phase === "feedback" && <button disabled={locked} onClick={() => void send("next")}>{t("Dalej", "Continue")}</button>}
    {state.phase === "play" && game === "pairs" && <Pairs {...{state, t, locked, send}} />}
    {state.phase === "play" && game === "orbit" && <Orbit {...{state, t, locked, send}} />}
    {state.phase === "play" && game === "blocks" && <Board {...{state, t, locked, send}} />}
    {state.phase === "question" && <PuzzleQuestion {...{state, t, locked, send}} />}
  </>;
}

function GameResult({ state, t, language }: { state: State; t: Translate; language: string }) {
  const pairGame = state.settings.game === "pairs";
  return <div className="game-results">
    <section className="panel">
      <h2>{t("Osobiste rekordy", "Personal records")}</h2>
      <ol className="study-card-list">
        {state.records?.map(item => <li key={item.id}>
          <strong>{item.rank}. {pairGame ? seconds(item.elapsed_ms) : item.points + " " + t("pkt", "pts")}</strong> · {new Date(item.created_at).toLocaleString(language)}
          {item.id === state.id && " · " + t("Ta rozgrywka", "This game")}
        </li>)}
      </ol>
    </section>
    {!!state.errors?.length && <section className="panel">
      <h2>{t("Przegląd błędów", "Review mistakes")}</h2>
      <ul className="study-card-list">{state.errors.map((error, index) => <li key={index}>
        <Rich text={error.prompt} />
        <p>{t("Twoja odpowiedź", "Your answer")} · {error.given || t("brak", "empty")}</p>
        <p>{t("Oczekiwana", "Expected")} · <strong>{error.expected}</strong></p>
        {error.explanation && <Rich text={error.explanation} />}
      </li>)}</ul>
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
      conceal.current = fetch("/api/v1/games/" + id + "/action", { method: "POST", keepalive: true,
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
      if (!fetched && state.status === "active" && state.settings.game === "orbit" && passed >= 60_000 && !offline) {
        fetched = true; void refetch();
      }
    }
    tick();
    if (!state.running) return;
    const handle = window.setInterval(tick, 100);
    return () => window.clearInterval(handle);
  }, [offline, refetch, state]);

  if (!state) return <p role={session.isError ? "alert" : "status"}>{session.isError ?
    t("Nie można otworzyć gry.", "Could not open the game.") : t("Wczytywanie gry…", "Loading the game…")}</p>;
  const game = state.settings.game;
  const active = state.status === "active";
  const visible = active && !covered && !state.paused;
  const locked = busy || offline || !state.can_play;
  const measured = state.running ? time : state.elapsed_ms;
  return <section className="game-session">
    <Link to={"/games?set=" + state.settings.set_id}>{t("← Gry", "← Games")}</Link>
    <h1 id="page-title" tabIndex={-1}>{name(game, t)} · {state.title}</h1>
    {message && <p role="alert">{message}</p>}
    <div className="game-stats">
      {game === "pairs" ? <span>{t("Czas z karami", "Time with penalties")} <strong>{seconds(measured + (active ? state.penalties * 1000 : 0))}</strong></span> :
        (game !== "gems" || !visible) && <span>{t("Punkty", "Points")} <strong>{state.points}</strong></span>}
      {game === "orbit" && active && <span>{t("Pozostały czas", "Time remaining")} <strong>{seconds(60_000 - measured)}</strong></span>}
      {game === "gems" && !visible && <span>{t("Ruchy", "Moves")} <strong>{state.moves}</strong></span>}
      <span>{t("Błędy", "Mistakes")} <strong>{state.mistakes}</strong></span>
      {game === "orbit" && state.settings.static && <span>{t("Cele statyczne", "Static targets")}</span>}
    </div>
    {active && <div className="form-actions game-actions">
      {!state.can_play && <button disabled={busy || offline} onClick={() => void send("takeover")}>{t("Przejmij grę", "Take over game")}</button>}
      {state.paused ? <button className="primary" disabled={locked || covered} onClick={() => void send("resume")}>{t("Wznów", "Resume")}</button> :
        <button disabled={locked} onClick={() => void send("pause")}>{t("Pauza", "Pause")}</button>}
      <button disabled={locked} onClick={() => {
        if (window.confirm(t("Rozpocząć grę od nowa?", "Restart the game?"))) void send("restart");
      }}>{t("Od nowa", "Restart")}</button>
    </div>}
    {active && !visible && <section className="panel game-covered"><h2>{t("Plansza zasłonięta", "Board covered")}</h2>
      {state.settings.ranked && <p>{t("Czas w wariancie na rekord biegnie dalej.", "The timer continues in the record variant.")}</p>}
    </section>}
    {visible && <>
      {!state.can_play && <p role="status">{t("Rozgrywka jest aktywna na innym urządzeniu.", "The game is active on another device.")}</p>}
      {game === "blocks" && state.signal === "invalid" && <p role="status">{t("Figura się nie mieści.", "That piece does not fit.")}</p>}
      {game === "pairs" && <>
        {state.signal === "wrong" && <p role="status">{t("Błędna para · +1 s", "Wrong pair · +1 s")}</p>}
        <Pairs state={state} t={t} locked={locked} send={send} />
      </>}
      {game === "orbit" && state.question && <Orbit state={state} t={t} locked={locked} send={send} />}
      {game === "blocks" && <>
        {state.lines > 0 && <p role="status">{t("Usunięte linie", "Lines cleared")} · {state.lines}</p>}
        {state.question ? <PuzzleQuestion key={state.question.number} {...{state, t, locked, send}} /> :
          <Board {...{state, t, locked, send}} />}
      </>}
      {game === "gems" && <SharedGame key={state.id} {...{state, t, locked, send}} volume={settings.local.volume ?? settings.global.volume} />}
    </>}
    {!active && <>
      <div className="form-actions game-actions">
        <button className="primary" disabled={busy || offline} onClick={() => void send("restart")}>{t("Zagraj ponownie", "Play again")}</button>
      </div>
      <GameResult state={state} t={t} language={settings.global.language} />
    </>}
  </section>;
}
