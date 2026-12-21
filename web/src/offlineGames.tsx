import { adjustOrbitPace, initialOrbitPace, type OrbitPace } from "./orbitPace";
import { useEffect, useMemo, useRef, useState } from "react";
import { SharedGame, type GameState, type OrbitMode } from "./games";
import type { GameSend, GemStep } from "./gameMoves";
import { blockPlacement, cellAnchor, type Figure } from "./blockPlacement";
import { boardAfterPlacement, dailyBlockDate, dailyBlockPuzzle, drawBlocks, newBlockChallenge, type BlockMode } from "./blockModes";
import { gemHint, gemMatches, gemNeighbors, gemSwap, gemSwapMatches } from "./gemRules";
import { OrbitHud, ORBIT_DURATION, ORBIT_TRAINING_SIZE } from "./orbit";
import { BlockResult } from "./blockResult";
import { GameStudyResult } from "./gameStudyResult";
import { saveOrbitTraining, type OrbitCheckpoint, type Pack } from "./offlineStore";
import type { Translate } from "./i18n";

type Game = GameState["settings"]["game"];
const indexes=Array.from({length:64},(_,i)=>i);
const color=()=>Math.floor(Math.random()*5);
const tiles=()=>Array.from({length:64},color);
function canPlaceBlock(board: number[], pieces: (Figure | null)[]) {
  return pieces.some(piece => piece && board.some((_, cell) => blockPlacement(board, piece, cellAnchor(cell)).valid));
}

const shuffled=<T,>(input:T[])=>{
  const items=[...input];
  for(let i=items.length-1;i>0;i--) {
    const j=Math.floor(Math.random()*(i+1));
    [items[i],items[j]]=[items[j],items[i]];
  }
  return items;
};
function gems() {
  for(;;) {
    const board=tiles();
    for(const key of indexes) {
      const forbidden=new Set<number>();
      if(key%8>=2&&board[key-1]===board[key-2]) forbidden.add(board[key-1]);
      if(key>=16&&board[key-8]===board[key-16]) forbidden.add(board[key-8]);
      if(forbidden.has(board[key])) board[key]=shuffled([0,1,2,3,4].filter(item=>!forbidden.has(item)))[0];
    }
    if(gemHint(board)) return board;
  }
}

function offlinePairIndexes(cards: Pack["cards"]) {
  const normalize = (value: string) => value.normalize("NFC").toLowerCase().trim().replace(/\s+/gu, " ");
  const edges = new Map<string, Map<string, number>>();
  cards.forEach((card, index) => {
    const front = normalize(card.front), back = normalize(card.back);
    if (!front || !back) return;
    const options = edges.get(front) ?? new Map<string, number>();
    if (!options.has(back)) options.set(back, index);
    edges.set(front, options);
  });
  const owners = new Map<string, { front: string; index: number }>();
  function assign(front: string, visited: Set<string>): boolean {
    for (const [back, index] of edges.get(front) ?? []) {
      if (visited.has(back)) continue;
      visited.add(back);
      const current = owners.get(back);
      if (!current || assign(current.front, visited)) {
        owners.set(back, { front, index });
        return true;
      }
    }
    return false;
  }
  const longest = cards.reduce((size, card) => Math.max(size, card.front.length, card.back.length), 0);
  const limit = longest > 240 ? 3 : longest > 120 ? 4 : 6;
  for (const front of shuffled([...edges.keys()])) {
    assign(front, new Set());
    if (owners.size === limit) break;
  }
  return [...owners.values()].map(item => item.index);
}

type Props = { pack: Pack; mode: Game; finish: (result: GameState) => Promise<boolean>; t: Translate;
  pairTraining?: boolean; blockMode?: BlockMode; orbitMode?: OrbitMode; orbitPace?: OrbitPace; hideTime?: boolean; reduceMotion?: boolean; update: (pack: Pack) => void };

export function OfflineGame(props: Props) {
  const [round, setRound] = useState(0);
  const training = props.mode === "orbit" && props.orbitMode === "training";
  const key = props.mode === "blocks" ? "blocks/" + (props.blockMode ?? "classic") : training ? "orbit/training" : props.mode;
  const previous = props.pack.orbitTraining;
  const checkpoint = training && round === 0 && previous &&
    (previous.state.study_summary?.answered || (previous.state.settings.orbit_pace ?? "free") === (props.orbitPace ?? "free"))
    ? previous : undefined;
  let latest = round === 0 && !checkpoint ? props.pack.gameResults?.[key] : undefined;
  if (latest?.daily && latest.daily.day !== dailyBlockDate()) latest = undefined;
  return <OfflineRound {...props} key={round} resume={latest} checkpoint={checkpoint}
    restart={() => setRound(value => value + 1)} />;
}

function OfflineRound({pack,mode,finish,t,pairTraining = false,blockMode = "classic",orbitMode = "timed",orbitPace = "free",hideTime,reduceMotion,resume,checkpoint,restart,update}: Props & {
  resume?: GameState; checkpoint?: OrbitCheckpoint; restart: () => void;
}) {
  const training = mode === "orbit" && orbitMode === "training";
  const pool = pack.cards;
  const [queue, setQueue] = useState<OrbitCheckpoint["queue"]>(() => {
    if (checkpoint) return checkpoint.queue;
    if (!training || !pool.length) return [];
    const order = shuffled(pool.map((_, index) => index));
    return Array.from({length: ORBIT_TRAINING_SIZE}, (_, pos) => ({ index: order[pos % order.length], retry: false }));
  });
  const [question,setQuestion] = useState(checkpoint?.question ?? 0);
  const ids=useRef<number[]>([]);
  const [seen] = useState(() => new Set(queue.slice(0, checkpoint?.state.study_summary?.answered ?? 0)
    .map(item => pool[item.index].id)));
  const clock=useRef(performance.now());
  const pending=useRef(0);
  const spawned=useRef(0);
  const saved=useRef(!!resume);
  const nextPace = useRef(checkpoint?.nextPace);
  const paceStartedAt = useRef(checkpoint?.paceStartedAt ?? Date.now());
  const saving = useRef(false);
  const [resultSaved, setResultSaved] = useState(!!resume);
  const [failedSave,setFailedSave]=useState(false);
  const [failedCheckpoint, setFailedCheckpoint] = useState(false);
  const [state,setState]=useState<GameState>(()=>{
    if (resume) return resume;
    if (checkpoint) return checkpoint.state;
    const base:GameState={id:pack.id,status:"active",revision:0,settings:{game:mode,set_id:pack.material,direction:"back",
      stars:false, sound:mode==="gems"||mode==="blocks",pairs:6,static:mode!=="gems"&&mode!=="blocks",
      ranked:false,quiz:"choice",pair_training:pairTraining,block_mode:blockMode,orbit_mode:orbitMode,orbit_pace:training ? orbitPace : "free"},title:pack.title,paused:false,can_play:true,
      running:true,phase:"play",points:0,elapsed_ms:0,mistakes:0,penalties:0,moves:null,signal:null,lines:0,cascades:[],shuffled:false,
      study_summary:{correct:0,answered:0,cards:0}};
    if (mode === "blocks") {
      if (blockMode === "challenges") return { ...base, ...newBlockChallenge(0, 0) };
      if (blockMode === "daily") return { ...base, ...dailyBlockPuzzle(dailyBlockDate()) };
      const board = indexes.map(() => 0);
      return { ...base, board, pieces: drawBlocks(board, blockMode) };
    }
    if(mode==="gems") return {...base,board:gems(),moves:20};
    if(mode==="pairs") {
      const pairs = offlinePairIndexes(pool);
      const list=shuffled(pairs.flatMap(i=>[
        {label:pool[i].front,side:"prompt" as const,id:i},{label:pool[i].back,side:"answer" as const,id:i}]));
      ids.current=list.map(item=>item.id);
      return {...base,tiles:list,settings:{...base.settings,pairs:pairs.length}};
    }
    return training && orbitPace === "adaptive" ? { ...base, pace: initialOrbitPace, pace_elapsed_ms: 0 } : base;
  });
  const card = pool[queue[question]?.index ?? (question % pool.length)];
  const options = useMemo(() => {
    if (!card) return [];
    const distractors = [...new Set(pool.map(item => item.back))].filter(answer => answer !== card.back);
    if (!training) return shuffled([card.back, ...shuffled(distractors).slice(0, 3)]);
    const wrong = distractors.slice(question % Math.max(1, distractors.length))
      .concat(distractors.slice(0, question % Math.max(1, distractors.length))).slice(0, 3);
    wrong.splice(question % (wrong.length + 1), 0, card.back);
    return wrong;
  }, [question, pool, card, training]);
  function record(correct: boolean, cards: string[], error?: NonNullable<GameState["errors"]>[number]) {
    cards.forEach(id => seen.add(id));
    const {correct: passed, answered} = state.study_summary ?? {correct:0,answered:0};
    return {
      study_summary: {correct: passed + Number(correct), answered: answered + 1, cards: seen.size},
      mistakes: state.mistakes + Number(!correct),
      errors: error ? [...(state.errors ?? []), error] : state.errors,
      signal: correct ? "correct" as const : "wrong" as const,
    };
  }
  function saveResult() {
    if (saving.current || resultSaved) return;
    saving.current = true;
    setFailedSave(false);
    void finish(state).then(ok => {
      setResultSaved(ok);
      setFailedSave(!ok);
    }, () => setFailedSave(true)).finally(() => { saving.current = false; });
  }
  function close(value:GameState) {return {...value,phase:"done" as const,running:false,status:"closed"};}
  useEffect(()=>{
    if(mode!=="orbit"||training||state.phase==="done") return;
    const timer=setInterval(()=>{
      if(performance.now()-clock.current>=ORBIT_DURATION) setState(current=>close(current));
    },250);
    return ()=>clearInterval(timer);
  },[mode,state.phase,training]);
  useEffect(() => {
    if (!training || state.phase === "done" || !queue.length) return;
    void saveOrbitTraining(pack.id, { state, question, queue, paceStartedAt: paceStartedAt.current, nextPace: nextPace.current })
      .then(value => { update(value); setFailedCheckpoint(false); }, () => setFailedCheckpoint(true));
  }, [training, state, question, queue, pack.id, update]);
  useEffect(()=>{
    if(state.phase!=="done"||saved.current) return;
    saved.current=true;
    saveResult();
  },[state,finish]);
  const send: GameSend = async (action, values={}, present) => {
    if(state.phase==="done" || state.paused) return;
    const args=values as Record<string,number>;
    if(action==="next" && mode==="pairs" && state.phase==="feedback") {
      setState({...state,phase:"play",feedback:undefined});
    } else if(action==="pair"&&state.tiles&&state.phase==="play") {
      const {first,second}=args;
      if(!state.tiles[first]||!state.tiles[second]||first===second) return;
      const card = pool[ids.current[first]], other = pool[ids.current[second]];
      const firstTile = state.tiles[first], secondTile = state.tiles[second];
      const correct=card.id===other.id&&firstTile.side!==secondTile.side;
      const tiles=state.tiles.map((tile,i)=>correct&&(i===first||i===second)?null:tile);
      const error = correct ? undefined : {prompt:firstTile.label,given:secondTile.label,
        expected:firstTile.side === "prompt" ? card.back : card.front,explanation:card.options?.explanation ?? ""};
      const next:GameState={...state,...record(correct,[card.id,other.id],error),tiles,points:state.points+Number(correct),
        penalties:state.penalties+Number(!correct), ...(error && pairTraining ? {phase:"feedback",feedback:{...error,correct_target:null}} : {})};
      setState(tiles.every(tile=>tile===null)?close(next):next);
    } else if (action === "block_hint" && state.daily) {
      setState({ ...state, daily: { ...state.daily, assisted: true } });
      await present?.({signal:null});
    } else if (action === "retry_challenge" && state.challenge?.failed) {
      const { number, startPoints } = state.challenge;
      const puzzle = state.daily ? { ...dailyBlockPuzzle(state.daily.day), daily: state.daily } :
        newBlockChallenge(number - 1, startPoints);
      setState({ ...state, ...puzzle, points: startPoints, lines: 0,
        signal: null, revision: state.revision + 1 });
    } else if(action==="place"&&state.phase==="play"&&state.board&&state.pieces&&!state.challenge?.failed) {
      const piece=state.pieces[args.piece];
      if(!piece) return;
      const placement=blockPlacement(state.board,piece,cellAnchor(args.cell));
      if(!placement.valid) {
        await present?.({signal:"invalid"});
        return;
      }
      const board = boardAfterPlacement(state.board, piece, placement);
      const pieces = [...state.pieces];
      pieces[args.piece]=null;
      const next={...state,block_history:[...(state.block_history??[]),{board:state.board,pieces:state.pieces,piece:args.piece,cell:args.cell,after:board}].slice(-3),board,pieces,revision:state.revision+1,lines:placement.lines,points:state.points+piece.length+placement.lines*10};
      await present?.({signal:"placed"});
      const fits = canPlaceBlock(board, pieces);
      if (state.challenge) {
        const cleared = state.challenge.cleared + placement.lines;
        const passed = cleared >= state.challenge.goal;
        setState({ ...next, phase: passed ? "question" : "play",
          challenge: { ...state.challenge, cleared, failed: !passed && !fits } });
      } else if (!pieces.some(Boolean)) setState({ ...next, phase: "question" });
      else setState(fits ? next : close(next));
    } else if(action==="swap"&&state.board&&gemNeighbors(args.first,args.second)) {
      let board=gemSwap(state.board,args.first,args.second), removed=gemSwapMatches(state.board,args.first,args.second);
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
        removed=gemMatches(board);
      }
      const shuffled=!gemHint(board);
      if(shuffled) board=gems();
      const moves=(state.moves??0)-1;
      const next={...state,board,moves,revision:state.revision+1,points:state.points+earned,signal:"cascade" as const,cascades,shuffled};
      await present?.({signal:"cascade",gem_steps:steps});
      setState(pending.current?{...next,phase:"question"}:moves===0?close(next):next);
    } else if (mode === "blocks" && action === "next" && state.phase === "feedback") {
      setQuestion(question + 1);
      setState({ ...state, phase: "question", feedback: undefined });
    } else if (mode === "blocks" && action === "answer" && state.phase === "question" && state.board) {
      const given = options[args.target];
      if (given !== card.back) {
        const error = { card: card.id, prompt: card.front, given: given ?? "", expected: card.back,
          explanation: card.options?.explanation ?? "" };
        setState({ ...state, ...record(false,[card.id],error), phase: "feedback",
          feedback: { ...error, correct_target: options.indexOf(card.back) } });
        return;
      }
      setQuestion(question + 1);
      const answered = { ...state, ...record(true,[card.id]), phase: "play" as const, lines: 0 };
      if (state.challenge) {
        const { number, total } = state.challenge;
        setState(number === total ? close(answered) : { ...answered, ...newBlockChallenge(number, state.points) });
        return;
      }
      const pieces = drawBlocks(state.board, blockMode);
      const next = { ...answered, pieces };
      setState(canPlaceBlock(state.board, pieces) ? next : close(next));
    } else if (training && action === "next" && state.phase === "feedback") {
      paceStartedAt.current = Date.now();
      const next = { ...state, pace: nextPace.current ?? state.pace, pace_elapsed_ms: 0, feedback: undefined, phase: "play" as const };
      nextPace.current = undefined;
      setQuestion(question + 1);
      setState(question + 1 >= queue.length ? close(next) : next);
    } else if ((mode === "orbit" && action === "pick" && state.phase === "play") ||
               (mode === "gems" && action === "answer" && state.phase === "question")) {
      const given = options[args.target];
      const correct=given===card.back;
      const error = correct ? undefined : {card:card.id,prompt:card.front,given:given ?? "",
        expected:card.back,explanation:card.options?.explanation ?? ""};
      const next={...state,...record(correct,[card.id],error)};
      if(mode==="orbit") {
        const streak = correct ? (state.orbit?.streak ?? 0) + 1 : 0;
        const points = Math.max(0,next.points+(correct?100:-25));
        const updated = {...next,points,orbit:{correct:next.study_summary.correct,streak,
          best:Math.max(streak,state.orbit?.best ?? 0),delta:points-state.points}};
        if (training) {
          const entry = queue[question];
          updated.training_done = (state.training_done ?? 0) + Number(!entry.retry);
          if (state.pace) {
            if (!entry.retry) {
              const adjusted = adjustOrbitPace(state.pace, correct);
              if (correct) updated.pace = adjusted;
              else nextPace.current = adjusted;
            }
            updated.pace_elapsed_ms = correct ? 0 : Math.max(0, Date.now() - paceStartedAt.current);
            if (correct) paceStartedAt.current = Date.now();
          }
          if (error) {
            if (!entry.retry) {
              const nextQueue = [...queue];
              nextQueue.splice(question + 3, 0, { ...entry, retry: true });
              setQueue(nextQueue);
            }
            setState({ ...updated, phase: "feedback", feedback: { ...error, correct_target: options.indexOf(card.back) } });
            return;
          }
        }
        setQuestion(question+1);
        setState(training && question + 1 >= queue.length ? close(updated) : updated);
      }
      if(mode==="gems") {
        setQuestion(question+1);
        pending.current--;
        const moves=(state.moves??0)+(correct?2:0);
        const moved={...next,moves};
        setState(pending.current?moved:moves===0?close(moved):{...moved,phase:"play"});
      }
    }
  };
  if(pool.length<2 || mode === "pairs" && (state.settings.pairs ?? 0) < 2)
    return <p>{t("Za mało rozróżnialnych kart do gry.", "Too few distinguishable cards for this game.")}</p>;
  const display={...state,question:{number:question,prompt:card.front,options}};
  return <section className={mode==="gems" ? "offline-gem-game" : "panel"}>
    {mode === "orbit" && <OrbitHud state={{ ...display, pace_elapsed_ms: state.phase === "play" && !state.paused
      ? Math.max(0, Date.now() - paceStartedAt.current) : state.pace_elapsed_ms }} t={t}
      hideTime={hideTime} reduceMotion={reduceMotion || window.matchMedia("(prefers-reduced-motion: reduce)").matches} />}
    {mode !== "orbit" && (mode!=="gems" || state.phase==="done") &&
      <p>{state.points} {t("pkt", "pts")}{state.moves!==null && " · "+state.moves+" "+t("ruchów","moves")}</p>}
    {state.phase==="done" ? <>
      <p role="status">{state.daily ? t("Plansza dnia rozwiązana.", "Daily puzzle solved.") :
        state.challenge ? t("Wszystkie wyzwania ukończone.", "All challenges completed.") : mode === "blocks"
        ? t("Koniec gry. Żadna z pozostałych figur nie mieści się na planszy.", "Game over. None of the remaining pieces fit on the board.")
        : t("Koniec gry", "Game over")}</p>
      {mode === "blocks" && <BlockResult result={state} t={t} />}
      <GameStudyResult result={state} pairs={mode === "pairs"} t={t} />
      <div className="form-actions">
        <button type="button" onClick={restart} disabled={!resultSaved}>{t("Zagraj ponownie", "Play again")}</button>
        {failedSave && <button type="button" onClick={saveResult}>{t("Ponów zapis wyniku", "Retry saving the result")}</button>}
      </div>
    </>
      : <>
        {training && <button type="button" onClick={() => {
          if (state.pace && state.phase === "play" && state.paused) paceStartedAt.current = Date.now() - (state.pace_elapsed_ms ?? 0);
          setState({ ...state, paused: !state.paused, pace_elapsed_ms: state.phase === "play" && !state.paused
            ? Math.max(0, Date.now() - paceStartedAt.current) : state.pace_elapsed_ms });
        }}>
          {state.paused ? t("Wznów", "Resume") : t("Pauza", "Pause")}
        </button>}
        {!state.paused && <SharedGame state={display} t={t} locked={false} send={send} />}
        {failedCheckpoint && <p role="alert">{t("Nie udało się zapisać wznowienia treningu.", "Could not save practice progress.")}</p>}
      </>}
  </section>;
}
