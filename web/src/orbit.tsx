import { isTextEntry } from "./accessibility";
import { useEffect, useRef, useState } from "react";
import { Rich } from "./cardMedia";
import type { GameState } from "./games";
import type { GameSend } from "./gameMoves";
import type { Translate } from "./i18n";

type Props = { state: GameState; t: Translate; locked: boolean; send: GameSend; reduceMotion?: boolean };
export const ORBIT_DURATION = 60_000;
export const ORBIT_TRAINING_SIZE = 10;

export function OrbitHud({ state, remaining, t, hideTime, reduceMotion }: {
  state: GameState; remaining?: number; t: Translate; hideTime?: boolean; reduceMotion?: boolean;
}) {
  const [delta, setDelta] = useState(0);
  const pace = state.pace;
  const running = Boolean(pace && state.running && !state.paused && state.phase === "play");
  useEffect(() => {
    setDelta(0);
    if (!running || hideTime || reduceMotion) return;
    const start = performance.now();
    const timer = window.setInterval(() => setDelta(performance.now() - start), 100);
    return () => window.clearInterval(timer);
  }, [running, hideTime, reduceMotion, state.question?.number, state.pace_elapsed_ms]);
  const suggested = (pace?.seconds ?? 0) * 1000;
  const paceLeft = Math.max(0, suggested - (state.pace_elapsed_ms ?? 0) - (running ? delta : 0));
  const { correct, streak, best } = state.orbit ?? { correct: 0, streak: 0, best: 0 };
  const attempts = correct + state.mistakes;
  const accuracy = attempts ? Math.round(correct / attempts * 100) : null;
  return <section className="orbit-hud" aria-label={t("Wynik Orbit", "Orbit score")}>
    {state.settings.orbit_mode === "training" && <p className="orbit-training">
      {t("Trening bez czasu", "Untimed practice")} · {state.training_done ?? 0}/{ORBIT_TRAINING_SIZE}
    </p>}
    {pace && !hideTime && state.status === "active" && <div className="orbit-clock">
      <label htmlFor="orbit-pace">{t("Sugerowane tempo", "Suggested pace")}: {pace.seconds} s</label>
      {!reduceMotion && <progress id="orbit-pace" max={suggested} value={paceLeft} />}
      {!reduceMotion && paceLeft === 0 && <span>{t("Odpowiedz w swoim tempie", "Answer at your own pace")}</span>}
    </div>}
    {remaining !== undefined && <div className="orbit-clock" data-urgent={remaining <= 10_000 || undefined}>
      <label htmlFor="orbit-time">{t("Pozostały czas", "Time remaining")}</label>
      <strong>{Math.ceil(remaining / 1000)} {t("s", "s")}</strong>
      <progress id="orbit-time" max={ORBIT_DURATION} value={remaining} />
    </div>}
    <dl className="orbit-stats">
      <div><dt>{t("Punkty", "Points")}</dt><dd>{state.points}</dd></div>
      <div><dt>{remaining === undefined ? t("Najlepsza seria", "Best streak") : t("Seria", "Streak")}</dt>
        <dd>{remaining === undefined ? best : streak}</dd></div>
      <div><dt>{t("Celność", "Accuracy")}</dt>
        <dd>{accuracy === null ? "—" : accuracy + "%"}</dd></div>
      <div><dt>{t("Trafienia", "Hits")}</dt><dd>{correct}</dd></div>
    </dl>
  </section>;
}

export function Orbit({ state, t, locked, send, reduceMotion }: Props) {
  const question = state.question!;
  const options = question.options ?? [];
  const feedback = state.feedback;
  const arena = useRef<HTMLElement>(null);
  const prompt = useRef<HTMLDivElement>(null);
  const continueButton = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef(false);

  function next() {
    if (locked) return;
    returnFocus.current = document.activeElement === continueButton.current;
    void send("next");
  }

  useEffect(() => {
    if (feedback && (arena.current?.contains(document.activeElement) || document.activeElement === document.body)) {
      continueButton.current?.focus({ preventScroll: true });
    } else if (!feedback && returnFocus.current) {
      returnFocus.current = false;
      prompt.current?.focus({ preventScroll: true });
    }
  }, [feedback]);

  useEffect(() => {
    if (locked) return;
    function press(event: KeyboardEvent) {
      const target = event.target instanceof HTMLElement ? event.target : null;
      if (event.defaultPrevented || event.repeat || event.altKey || event.ctrlKey || event.metaKey ||
          isTextEntry(event.target)) return;
      if (feedback && event.key === "Enter" &&
          target !== continueButton.current && (!target?.closest("button,a") || arena.current?.contains(target))) {
        event.preventDefault();
        returnFocus.current = true;
        void send("next");
      } else if (!feedback && /^[1-4]$/.test(event.key) && Number(event.key) <= options.length) {
        event.preventDefault();
        void send("pick", { target: Number(event.key) - 1 });
      }
    }
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [feedback, locked, options.length, send]);

  const [narrow, setNarrow] = useState(() => window.innerWidth < 640);
  useEffect(() => {
    const observer = new ResizeObserver(entries => setNarrow(entries[0].contentRect.width < 600));
    if (arena.current) observer.observe(arena.current);
    return () => observer.disconnect();
  }, []);
  const fallback = narrow || options.some(option => option.length > 55) || question.prompt.length > 110;
  const moving = !state.settings.static && !reduceMotion && !feedback && !fallback;
  const delta = state.orbit?.delta ?? 0;
  return <section className="game-orbit panel" ref={arena}>
    {fallback && !state.settings.static && <p className="orbit-shortcuts">{t("Układ statyczny dla czytelności", "Static layout for readability")}</p>}
    <div className="orbit-arena" data-moving={moving || undefined} data-readable={fallback || undefined} data-count={options.length}>
      <div ref={prompt} className="orbit-prompt" tabIndex={-1}>
        <Rich text={question.prompt} />
      </div>
      {options.map((option, index) => {
        const correct = feedback?.correct_target === index;
        const wrong = Boolean(feedback && !correct && feedback.given === option);
        const label = correct ? t("Poprawna", "Correct") : wrong ? t("Twój wybór", "Your choice") : "";
        return <div key={index} className={"orbit-lane orbit-lane-" + (index + 1)}>
          <button type="button" className="orbit-target" data-correct={correct || undefined}
            data-wrong={wrong || undefined} aria-disabled={Boolean(feedback) || locked}
            aria-keyshortcuts={String(index + 1)}
            onClick={() => { if (!locked && !feedback) void send("pick", { target: index }); }}>
            <span className="orbit-number" aria-hidden="true">{index + 1}</span>
            <span className="orbit-answer">{option}</span>
            {label && <small className="orbit-answer-label">{label}</small>}
          </button>
        </div>;
      })}
    </div>
    <div className="orbit-footer">
      <p className="orbit-response" role="status" data-correct={!feedback && state.signal === "correct" || undefined}>
        {feedback ? <>{t("Poprawna odpowiedź", "Correct answer")} <strong>{feedback.expected}</strong>
          {delta < 0 && <span className="orbit-delta"> {delta} {t("pkt", "pts")}</span>}</>
          : state.signal === "correct" ? <strong>{t("Trafienie", "Hit")} +100 {t("pkt", "pts")}</strong> : null}
      </p>
      {feedback ? <button type="button" ref={continueButton} className="primary" aria-disabled={locked} onClick={next}>
        {t("Dalej", "Next")} <kbd>Enter</kbd>
      </button> : <span className="orbit-shortcuts">{t("Klawisze", "Keys")} <kbd>1–{options.length}</kbd></span>}
    </div>
    {feedback?.explanation && <div className="orbit-explanation"><Rich text={feedback.explanation} /></div>}
  </section>;
}
