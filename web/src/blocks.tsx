import { isTextEntry } from "./accessibility";
import { useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type RefObject } from "react";
import { createPortal, flushSync } from "react-dom";
import { blockPlacement, BOARD_SIZE, cellAnchor, figureColor, snapBlockAxis, type Anchor, type Figure } from "./blockPlacement";
import { playBlockSound } from "./blockSound";
import { blockHint } from "./blockModes";
import type { GameSend } from "./gameMoves";
import type { GameState } from "./games";
import type { Translate } from "./i18n";

type Drag = {
  pointer: number; index: number; grip: Anchor; fraction: Anchor; x: number; y: number;
  touch: boolean; active: boolean; anchor: Anchor | null; source: HTMLButtonElement;
};
type Held = { index: number; style: CSSProperties; anchor: Anchor | null };
type Reward = { points: number; lines: number };
type Effect = { index: number; color: number; placement: ReturnType<typeof blockPlacement> };

export function FigurePreview({ piece, color, anchor }: { piece: Figure; color: number; anchor?: Anchor | null }) {
  const columns = 1 + Math.max(...piece.map(([, col]) => col));
  return <span aria-hidden="true" className="game-figure" style={{ gridTemplateColumns: "repeat(" + columns + ", var(--block-width))" }}>
    {piece.map(([row, col]) => <span className="block-tile" key={row * 3 + col} data-square={row * 3 + col}
      data-outside={anchor && !onBoard(anchor.row + row, anchor.col + col) || undefined}
      data-block-color={color} style={{ gridRow: row + 1, gridColumn: col + 1 }} />)}
  </span>;
}

const onBoard = (row: number, col: number) => row >= 0 && col >= 0 && row < BOARD_SIZE && col < BOARD_SIZE;
type TouchLift = "0" | "0.5" | "1";
const touchStorageKey = "lernbetter.blocks.touchLift";

export function BlockBoard({ state, t, locked, send, sound, setSound, volume, audio }: {
  state: GameState; t: Translate; locked: boolean; send: GameSend; sound: boolean;
  setSound: (enabled: boolean) => void; volume: number; audio: RefObject<AudioContext | null>;
}) {
  const { board: boardState, pieces: pieceState } = state;
  const board = boardState ?? [];
  const pieces = pieceState ?? [];
  const grid = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const sending = useRef(false);
  const ghost = useRef<HTMLDivElement>(null);
  const returnAnimation = useRef<Animation | null>(null);
  const hintFrame = useRef<number | null>(null);
  const authorizedHint = useRef<string | null>(null);
  const focusAfterPlace = useRef(false);
  const [focusCell, setFocusCell] = useState(0);
  const [hint, setHint] = useState<Anchor | null>(null);
  const [finding, setFinding] = useState(false);
  const [touchLiftSetting, setTouchLift] = useState<TouchLift>(() => {
    try {
      const saved = localStorage.getItem(touchStorageKey);
      if (saved === "0" || saved === "0.5") return saved;
    } catch { /* Storage is optional. */ }
    return "1";
  });
  const [selected, setSelected] = useState<number | null>(null);
  const [hover, setHover] = useState<Anchor | null>(null);
  const [held, setHeld] = useState<Held | null>(null);
  const [invalid, setInvalid] = useState<"outside" | "blocked" | null>(null);
  const [reward, setReward] = useState<Reward | null>(null);
  const [effect, setEffect] = useState<Effect | null>(null);
  const firstFits = useMemo(() => {
    return pieceState?.map(figure => figure && boardState
      ? boardState.findIndex((_, cell) => blockPlacement(boardState, figure, cellAnchor(cell)).valid) : -1) ?? [];
  }, [pieceState, boardState]);

  function cancelDrag() {
    const current = drag.current;
    drag.current = null;
    if (current?.source.hasPointerCapture(current.pointer)) current.source.releasePointerCapture(current.pointer);
    returnAnimation.current?.cancel();
    returnAnimation.current = null;
    setHeld(null);
  }

  function stopHint() {
    if (hintFrame.current !== null) cancelAnimationFrame(hintFrame.current);
    hintFrame.current = null;
  }

  useEffect(() => {
    if (drag.current || returnAnimation.current) cancelDrag();
    stopHint();
    setFinding(false);
    setHint(null);
    setSelected(null);
    setHover(null);
    if (!locked && authorizedHint.current !== null) {
      const requested = authorizedHint.current;
      authorizedHint.current = null;
      if (state.daily?.assisted && requested === JSON.stringify([boardState, pieceState])) findHint();
    }
  }, [locked, state.revision, boardState, pieceState]);

  useEffect(() => {
    if (!locked && focusAfterPlace.current) {
      focusAfterPlace.current = false;
      grid.current?.parentElement?.querySelector<HTMLButtonElement>(".block-tray button")?.focus({ preventScroll: true });
    }
  }, [locked, pieceState]);

  useEffect(() => {
    function escape(event: globalThis.KeyboardEvent) {
      if (event.key !== "Escape") return;
      const focused = document.activeElement;
      const area = grid.current?.parentElement;
      if (!drag.current && !returnAnimation.current && !area?.contains(focused)) return;
      const activePiece = area?.querySelector<HTMLButtonElement>('.block-tray button[aria-pressed="true"]');
      cancelDrag();
      stopHint();
      setFinding(false);
      setHint(null);
      setSelected(null);
      setHover(null);
      activePiece?.focus({ preventScroll: true });
    }
    window.addEventListener("keydown", escape);
    const hide=()=>{if(document.hidden)cancelDrag();};
    document.addEventListener("visibilitychange",hide);
    window.addEventListener("blur", cancelDrag);
    return () => {
      window.removeEventListener("keydown", escape);
      window.removeEventListener("blur", cancelDrag);
      document.removeEventListener("visibilitychange",hide);
      const current=drag.current;drag.current=null;
      if(current?.source.hasPointerCapture(current.pointer)) current.source.releasePointerCapture(current.pointer);
      stopHint();
      returnAnimation.current?.cancel();
    };
  }, []);

  function select(index: number, focusBoard = false) {
    if (locked || sending.current || returnAnimation.current) return;
    stopHint();
    setFinding(false);
    setHint(null);
    setSelected(current => !focusBoard && current === index ? null : index);
    setInvalid(null);
    setReward(null);
    if (focusBoard) {
      const firstFit = Math.max(0, firstFits[index] ?? -1);
      focusBoardCell(firstFit);
    }
  }

  function enableAudio() {
    if (!sound || !volume || typeof AudioContext === "undefined") return;
    try {
      audio.current ??= new AudioContext();
      void audio.current.resume().catch(() => undefined);
    } catch { /* Playback is optional. */ }
  }

  function cue(name: Parameters<typeof playBlockSound>[1], size = 1) {
    const context = audio.current;
    if (sound && context) {
      if (context.state === "running") playBlockSound(context, name, volume, size);
      else if (context.state !== "closed") {
        void context.resume().then(() => playBlockSound(context, name, volume, size)).catch(() => undefined);
      }
    }
  }

  function motionAllowed() {
    return !state.settings.static && !document.documentElement.matches('[data-motion="true"]') &&
      !matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  async function place(index: number, anchor: Anchor, keyboard = false) {
    if (locked || sending.current || !pieces[index]) return;
    const piece = pieces[index];
    const placement = blockPlacement(board, piece, anchor);
    enableAudio();
    setReward(null);
    if (!placement.valid) {
      setInvalid(placement.outside ? "outside" : "blocked");
      cue("blocked");
      return;
    }
    setInvalid(null);
    focusAfterPlace.current = keyboard;
    stopHint();
    setFinding(false);
    setHint(null);
    setSelected(null);
    setHover(null);
    sending.current = true;
    try {
      await send("place", { piece: index, cell: anchor.row * BOARD_SIZE + anchor.col }, async result => {
        if (result.signal !== "placed") {
          if (result.signal === "invalid") cue("blocked");
          return;
        }
        const { lines } = placement;
        cue(lines > 1 ? "combo" : lines ? "clear" : "place", piece.length);
        const motion = motionAllowed();
        const feedback = { points: piece.length + 10 * lines, lines };
        if (!motion) {
          setReward(feedback);
          return;
        }
        flushSync(() => {
          setReward(feedback);
          setEffect({ index, color: figureColor(piece), placement });
        });
        await new Promise<void>(resolve => window.setTimeout(resolve, lines ? 275 : 120));
      });
    } finally {
      sending.current = false;
      setEffect(null);
    }
  }

  function getHeld(current: Drag, x: number, y: number): Held | null {
    const first = grid.current?.firstElementChild?.getBoundingClientRect();
    const last = grid.current?.lastElementChild?.getBoundingClientRect();
    if (!first || !last || first.width === 0) return null;
    const stepX = (last.left - first.left) / (BOARD_SIZE - 1);
    const stepY = (last.top - first.top) / (BOARD_SIZE - 1);
    if (stepX <= 0 || stepY <= 0) return null;
    const viewport = window.visualViewport;
    const bottom = viewport ? viewport.offsetTop + viewport.height : window.innerHeight;
    const liftRatio = Number(touchLiftSetting);
    const touchLift = Math.min(stepY * liftRatio, 44 * liftRatio, Math.max(0, bottom - last.bottom));
    const yLifted = y - (current.touch ? touchLift : 0);
    const gripX = current.grip.col * stepX + current.fraction.col * first.width;
    const gripY = current.grip.row * stepY + current.fraction.row * first.height;
    const centerX = x + (.5 - current.fraction.col) * first.width;
    const centerY = yLifted + (.5 - current.fraction.row) * first.height;
    const inside = x >= first.left && x <= last.right && yLifted >= first.top && yLifted <= last.bottom;
    const anchor = current.active && inside ? {
      row: snapBlockAxis((centerY - first.top - first.height / 2) / stepY - current.grip.row,
        current.anchor?.row, first.height / stepY),
      col: snapBlockAxis((centerX - first.left - first.width / 2) / stepX - current.grip.col,
        current.anchor?.col, first.width / stepX),
    } : null;
    return { index: current.index, anchor, style: {
      left: x - gripX, top: yLifted - gripY,
      "--block-width": first.width + "px", "--block-height": first.height + "px",
      "--block-gap-x": Math.max(0, stepX - first.width) + "px",
      "--block-gap-y": Math.max(0, stepY - first.height) + "px",
    } as CSSProperties };
  }

  function begin(event: PointerEvent<HTMLButtonElement>, index: number, piece: Figure) {
    if (!event.isPrimary) {cancelDrag();return;}
    if (locked || sending.current || drag.current || returnAnimation.current || event.button !== 0) return;
    stopHint();
    setFinding(false);
    setHint(null);
    const target = event.target as HTMLElement;
    const square = target.dataset.square;
    const [row, col] = square === undefined ? piece[0] : [Math.floor(Number(square) / 3), Number(square) % 3];
    const bounds = square === undefined ? null : target.getBoundingClientRect();
    const x = event.clientX, y = event.clientY;
    const current: Drag = { pointer: event.pointerId, index, grip: { row, col }, x, y,
      fraction: bounds ? { row: (y - bounds.top) / bounds.height, col: (x - bounds.left) / bounds.width } : { row: .5, col: .5 },
      touch: event.pointerType === "touch", active: false, anchor: null, source: event.currentTarget };
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = current;
    setHeld(getHeld(current, x, y));
    setInvalid(null);
    setReward(null);
  }

  function move(event: PointerEvent<HTMLButtonElement>) {
    const current = drag.current;
    if (current?.pointer !== event.pointerId || locked) return;
    const x = event.clientX, y = event.clientY;
    if (!current.active && Math.hypot(x - current.x, y - current.y) >= 6) {
      current.active = true;
      setSelected(null);
    }
    const next = getHeld(current, x, y);
    current.anchor = next?.anchor ?? null;
    setHeld(next);
  }

  function drop(event: PointerEvent<HTMLButtonElement>) {
    const current = drag.current;
    if (current?.pointer !== event.pointerId) return;
    const final = getHeld(current, event.clientX, event.clientY);
    const anchor = final?.anchor;
    const figure = pieces[current.index];
    const placement = anchor && figure ? blockPlacement(board, figure, anchor) : null;
    if (!locked && current.active && figure && !placement?.valid) {
      enableAudio();
      cue("blocked");
      setInvalid(!placement || placement.outside ? "outside" : "blocked");
      returnToTray(current, final);
      return;
    }
    cancelDrag();
    if (!locked) {
      if (!current.active) select(current.index);
      else if (anchor) void place(current.index, anchor);
    }
  }

  function returnToTray(current: Drag, final: Held | null) {
    if (!final || !motionAllowed()) {
      cancelDrag();
      return;
    }
    drag.current = null;
    if (current.source.hasPointerCapture(current.pointer)) current.source.releasePointerCapture(current.pointer);
    flushSync(() => setHeld({ ...final, anchor: null }));
    const from = ghost.current?.getBoundingClientRect();
    const to = current.source.querySelector(".game-figure")?.getBoundingClientRect();
    if (!from?.width || !from.height || !to?.width || !ghost.current?.animate) {
      setHeld(null);
      return;
    }
    const animation = ghost.current.animate([
      { transform: "none" },
      { transform: "translate(" + (to.left - from.left) + "px," + (to.top - from.top) + "px) scale(" +
        to.width / from.width + "," + to.height / from.height + ")" },
    ], { duration: 160, easing: "ease-out", fill: "forwards" });
    returnAnimation.current = animation;
    void animation.finished.then(() => {
      if (returnAnimation.current !== animation) return;
      returnAnimation.current = null;
      setHeld(null);
    }).catch(() => undefined);
  }

  function focusBoardCell(cell: number) {
    setFocusCell(cell);
    setHover(cellAnchor(cell));
    (grid.current?.children[cell] as HTMLButtonElement | undefined)?.focus();
  }

  function showHint() {
    if (state.daily && !state.daily.assisted) {
      const position = JSON.stringify([boardState, pieceState]);
      void send("block_hint", {}, async () => { authorizedHint.current = position; });
    } else {
      findHint();
    }
  }

  function findHint() {
    stopHint();
    setFinding(true);
    setHint(null);
    setInvalid(null);
    setReward(null);
    const goal = state.challenge ? state.challenge.goal - state.challenge.cleared : undefined;
    const search = blockHint(board, pieces, goal);
    function step() {
      const deadline = performance.now() + 5;
      while (performance.now() < deadline) {
        const next = search.next();
        if (!next.done) continue;
        hintFrame.current = null;
        setFinding(false);
        if (next.value) {
          setSelected(next.value.index);
          setHint(cellAnchor(next.value.cell));
          focusBoardCell(next.value.cell);
        }
        return;
      }
      hintFrame.current = requestAnimationFrame(step);
    }
    hintFrame.current = requestAnimationFrame(step);
  }

  function moveFocus(event: KeyboardEvent, index: number) {
    const { row, col } = cellAnchor(index);
    const next = { ArrowLeft: col > 0 ? index - 1 : index, ArrowRight: col < BOARD_SIZE - 1 ? index + 1 : index,
      ArrowDown: row < BOARD_SIZE - 1 ? index + BOARD_SIZE : index,
      ArrowUp: row > 0 ? index - BOARD_SIZE : index }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setHint(null);
    focusBoardCell(next);
  }

  useEffect(() => {
    function choosePiece(event: globalThis.KeyboardEvent) {
      if (locked || drag.current || event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey ||
          event.repeat || !/^[1-3]$/.test(event.key) || document.querySelector("dialog[open]") ||
          isTextEntry(event.target)) return;
      const buttons = pieceState?.flatMap((piece, index) => piece ? [index] : []);
      const choice = buttons?.[Number(event.key) - 1];
      if (choice !== undefined) {
        event.preventDefault();
        select(choice, true);
      }
    }
    window.addEventListener("keydown", choosePiece);
    return () => window.removeEventListener("keydown", choosePiece);
  });

  const index = held?.index ?? selected;
  const anchor = held ? held.anchor : hover ?? hint;
  const piece = index === null ? null : pieces[index];
  const color = piece ? figureColor(piece) : undefined;
  const placement = !locked && piece && anchor ? blockPlacement(board, piece, anchor) : null;
  const lines = placement?.lines ?? 0;
  return <div className="game-board-area block-board-area">
    <div className="game-grid game-blocks" ref={grid} role="group" aria-label={t("Plansza klocków", "Block board")}
      onPointerLeave={() => setHover(null)}>
      {board.map((tile, cell) => {
        const { row, col } = cellAnchor(cell);
        const placedColor = effect?.placement.occupied.has(cell) ? effect.color : 0;
        const clearing = effect?.placement.cleared.has(cell);
        const tileColor = placedColor || tile;
        const target = placement?.occupied.has(cell) ? placement.valid ? "valid" : "blocked" : undefined;
        const distance = effect?.placement.wave.get(cell);
        const wave = distance === undefined ? undefined : { "--block-wave-delay": distance * 13 + "ms" } as CSSProperties;
        return <button key={cell} type="button" className="block-cell" data-clearing={placement?.cleared.has(cell) || undefined}
          style={wave} tabIndex={cell === focusCell ? 0 : -1}
          disabled={locked} aria-label={t("Pole", "Cell") + " " + (row + 1) + " × " +
            (col + 1) + (tile ? " · " + t("Zajęte", "Occupied") : "")}
          onFocus={() => { setFocusCell(cell); setHover({ row, col }); }} onBlur={() => setHover(null)}
          onPointerEnter={() => setHover({ row, col })} onKeyDown={event => moveFocus(event, cell)}
          onClick={event => { if (!held && selected !== null) void place(selected, { row, col }, event.detail === 0); }}>
          {tileColor > 0 && <span className="block-tile" data-block-color={tileColor}
            data-effect={clearing ? "clear" : placedColor ? "land" : undefined} aria-hidden="true" />}
          {clearing && <span className="block-sparks" aria-hidden="true" />}
          {target && <span className="block-target" data-placement={target} data-block-color={color} aria-hidden="true"
            data-collision={placement?.collisions.has(cell) || undefined} />}
        </button>;
      })}
    </div>
    <div className="block-controls">
      <div className="block-feedback" role="status">
        {placement?.outside || invalid === "outside" ? t("Poza planszą", "Outside the board") :
          placement?.collisions.size ? t("Pola są zajęte.", "Cells are occupied.") :
          placement?.valid && piece ? <span className="block-line-count">
            +{piece.length + 10 * lines} {t("pkt", "pts")} · {piece.length} {t("pól", "cells")} · {lines} {t("linie", "lines")}
          </span> :
          invalid || state.signal === "invalid" ? t("Figura się nie mieści.", "That piece does not fit.") :
          reward ? <span className="block-reward" data-combo={reward.lines > 1 || undefined} data-animate={!!effect || undefined}>
            <strong>+{reward.points} {t("pkt", "pts")}</strong>
            {reward.lines > 0 && " · " + t("Usunięte linie", "Lines cleared") + " " + reward.lines}
          </span> : state.lines > 0 ? t("Usunięte linie", "Lines cleared") + " · " + state.lines : ""}
      </div>
      <div className="game-pieces block-tray" role="group" aria-label={t("Figury", "Pieces")}>
        {pieces.map((figure, i) => {
          if (!figure) return null;
          const noFit = firstFits[i] === -1;
          return <button key={i} type="button" disabled={locked}
            aria-label={t("Figura", "Piece") + " " + (i + 1) + " · " + figure.length + " " + t("pól", "cells") +
              (noFit ? " · " + t("Brak miejsca na planszy", "No room on the board") : "")}
            aria-pressed={selected === i} data-dragging={held?.index === i || effect?.index === i || undefined}
            data-no-fit={noFit || undefined}
            onPointerDown={event => begin(event, i, figure)} onPointerMove={move} onPointerUp={drop}
            onPointerCancel={event => { if (drag.current?.pointer === event.pointerId) cancelDrag(); }}
            onLostPointerCapture={event => { if (drag.current?.pointer === event.pointerId) cancelDrag(); }}
            onClick={event => { if (event.detail === 0) select(i, true); }}>
            <FigurePreview piece={figure} color={figureColor(figure)} />
          </button>;
        })}
      </div>
      <p className="block-help">{t("Przeciągnij figurę na planszę lub wybierz ją i wskaż pole.",
        "Drag a piece onto the board or select it and choose a cell.")}</p>
      <p className="block-keyboard-help">{t("Klawisze 1–3 wybierają figurę. Strzałki przesuwają, Enter układa.",
        "Keys 1–3 select a piece. Arrow keys move it, Enter places it.")}</p>
      <button className="block-hint" type="button" disabled={locked || finding || !!held || !firstFits.some(cell => cell >= 0)}
        onClick={showHint}>{finding ? t("Szukam ruchu…", "Finding a move…") : t("Pokaż ruch", "Show a move")}</button>
      <details className="block-touch">
        <summary>{t("Ustawienia dotyku", "Touch settings")}</summary>
        <label>{t("Położenie figury", "Piece position")}
          <select value={touchLiftSetting} onChange={event => {
            const value = event.target.value as TouchLift;
            setTouchLift(value);
            try { localStorage.setItem(touchStorageKey, value); } catch { /* Storage is optional. */ }
          }}>
            <option value="0">{t("Pod palcem", "Under finger")}</option>
            <option value="0.5">{t("Pół pola wyżej", "Half a cell higher")}</option>
            <option value="1">{t("Jedno pole wyżej", "One cell higher")}</option>
          </select>
        </label>
      </details>
      <label className="block-sound"><input type="checkbox" checked={sound} onChange={event => setSound(event.target.checked)} />
        {t("Dźwięki klocków", "Block sounds")}</label>
    </div>
    {held && piece && color && createPortal(<div className="block-drag-ghost" ref={ghost} aria-hidden="true" style={held.style}>
      <FigurePreview piece={piece} color={color} anchor={held.anchor} />
    </div>, document.body)}
  </div>;
}
