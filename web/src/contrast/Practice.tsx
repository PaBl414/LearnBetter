import { useState } from "react";
import { api, type Settings } from "../api";
import { Rich } from "../cardMedia";
import type { Translate } from "../i18n";
import { WrittenAnswerDiff } from "../writtenAnswerDiff";
import { Note } from "./Note";
import { contrastError, type Feedback } from "./types";

type Step = { type: "choice" | "written" | "pause"; prompt?: string; language?: string;
  extra: boolean; choices?: { id: string; label: string }[] };

export function Practice({ id, token, settings, offline, t, exit, arm }: {
  id: string; token: string; settings: Settings; offline: boolean; t: Translate; exit: () => void; arm: () => void;
}) {
  const [seed] = useState(() => crypto.getRandomValues(new Uint32Array(1))[0] >>> 1);
  const [steps, setSteps] = useState<Step[]>();
  const [queue, setQueue] = useState<number[]>([]);
  const [position, setPosition] = useState(0);
  const [answer, setAnswer] = useState("");
  const [feedback, setFeedback] = useState<Feedback>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const params = { pair_id: id, token, seed };
  const index = queue[position];
  const step = steps?.[index];
  async function begin() {
    setBusy(true); setMessage("");
    try {
      const { steps } = await api<{ steps: Step[] }>("contrast/practice", params);
      setSteps(steps);
      setQueue(steps.map((_, index) => index));
    } catch (error) { setMessage(contrastError(error, t)); }
    finally { setBusy(false); }
  }
  async function submit(value: string | string[]) {
    if (busy || offline || feedback) return;
    setBusy(true); setMessage("");
    try {
      setFeedback(await api<Feedback>("contrast/practice/check", { ...params, step: index, answer: value }));
    } catch (error) { setMessage(contrastError(error, t)); }
    finally { setBusy(false); }
  }
  function next() {
    if (feedback && !feedback.grade.correct && steps && step?.type === "written" && !step.extra && position < steps.length
      && queue.lastIndexOf(index) === position) {
      // Revisit each missed recall once, after the other card whenever it is still ahead.
      if (position === queue.length - 1) setQueue([...queue, -1, index]);
      else setQueue([...queue, index]);
    }
    setPosition(position + 1);
    setAnswer("");
    setFeedback(undefined);
  }
  const pause = index === -1 || step?.type === "pause";
  return <section className="panel contrast-panel">
    <h2>{t("Rozgrzewka", "Warm-up")}</h2>
    <p>{t("Rozgrzewka bez wpływu na postęp.", "This warm-up leaves your progress unchanged.")}</p>
    {message && <p role="alert">{message}</p>}
    {!steps ? <button className="primary" disabled={busy || offline} onClick={() => void begin()}>{t("Rozpocznij", "Start")}</button> :
      pause ? <div key={position} className="contrast-stack">
        <p>{t("Spróbuj odtworzyć własną wskazówkę z pamięci.", "Try recalling your memory note.")}</p>
        <Note id={id} t={t} settings={settings} offline={offline} readonly />
        <button onClick={next}>{t("Dalej", "Next")}</button>
      </div> : step ? <div className="contrast-stack" key={position}>
        {step.extra && <p>{t("Inna fiszka z zestawu", "Another card from the set")}</p>}
        <h3 lang={step.language}><Rich text={step.prompt ?? ""} /></h3>
        {step.type === "choice" && <div className="form-actions">{step.choices?.map(choice =>
          <button key={choice.id} disabled={busy || !!feedback || offline} onClick={() => void submit([choice.id])}>
            <Rich text={choice.label} />
          </button>)}</div>}
        {step.type === "written" && <form className="catalog-form" onSubmit={event => { event.preventDefault(); void submit(answer); }}>
          <label>{t("Twoja odpowiedź", "Your answer")}<input autoComplete="off" maxLength={4000} value={answer}
            disabled={busy || !!feedback} onChange={event => setAnswer(event.target.value)} /></label>
          {!feedback && <button className="primary" disabled={busy || offline || !answer.trim()}>{t("Sprawdź", "Check")}</button>}
        </form>}
        {feedback && <div role="status">
          <strong>{feedback.grade.correct ? t("Poprawnie", "Correct") : t("Spróbuj zapamiętać odpowiedź", "Try to remember the answer")}</strong>
          {feedback.grade.diff?.length ? <WrittenAnswerDiff parts={feedback.grade.diff} t={t} /> : <p><Rich text={feedback.model} /></p>}
          {!step.extra && <Note id={id} t={t} settings={settings} offline={offline} readonly />}
          <button className="primary" onClick={next}>{t("Dalej", "Next")}</button>
        </div>}
      </div> : <div><p>{t("Rozgrzewka ukończona.", "Warm-up complete.")}</p>
        <button className="primary" onClick={arm}>{t("Sprawdź później", "Check later")}</button></div>}
    <div className="form-actions"><button onClick={exit}>{t("Wróć do porównania", "Return to comparison")}</button></div>
  </section>;
}
