import { useEffect, useRef, useState, type RefObject } from "react";
import { flushSync } from "react-dom";

export type GemStep = { board: number[]; removed: number[] };
export type GemEffect = { signal: string | null; gem_steps?: GemStep[] };
export type PresentGemEffect = (result: GemEffect) => Promise<void>;
export type GemSend = (action: string, values?: object, present?: PresentGemEffect) => Promise<void>;

const slideTime = 180;
const burstTime = 240;
const rest = (ms: number) => new Promise<void>(resolve => window.setTimeout(resolve, ms));

function playSound(context: AudioContext, success: boolean, volume: number, cascade: number) {
  if (!volume || context.state !== "running") return;
  const start = context.currentTime;
  const level = Math.max(.001, volume / 100 * .15);
  const note = context.createOscillator();
  const envelope = context.createGain();
  note.type = success ? "triangle" : "sine";
  note.frequency.setValueAtTime(success ? 820 + Math.min(cascade, 5) * 90 : 230, start);
  note.frequency.exponentialRampToValueAtTime(success ? 560 : 125, start + .13);
  envelope.gain.setValueAtTime(level, start);
  envelope.gain.exponentialRampToValueAtTime(.001, start + .16);
  note.connect(envelope).connect(context.destination);
  note.start(start);
  note.stop(start + .17);
  if (!success) return;

  const burst = context.createBufferSource();
  const buffer = context.createBuffer(1, Math.ceil(context.sampleRate * .1), context.sampleRate);
  const samples = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1;
  burst.buffer = buffer;
  const filter = context.createBiquadFilter();
  filter.type = "bandpass";
  filter.frequency.setValueAtTime(3400, start);
  const crack = context.createGain();
  crack.gain.setValueAtTime(level * 1.4, start);
  crack.gain.exponentialRampToValueAtTime(.001, start + .09);
  burst.connect(filter).connect(crack).connect(context.destination);
  burst.start(start);
}

export function useGemSwap(grid: RefObject<HTMLDivElement | null>, send: GemSend,
  reduced: boolean, sound: boolean, volume: number) {
  const [frame, setFrame] = useState<GemStep | null>(null);
  const [moving, setMoving] = useState(false);
  const running = useRef(false);
  const tracks = useRef<Animation[]>([]);
  const audio = useRef<AudioContext | null>(null);

  useEffect(() => () => {
    tracks.current.forEach(animation => animation.cancel());
    if (audio.current) {
      void audio.current.close().catch(() => undefined);
      audio.current = null;
    }
  }, []);

  async function swap(first: number, second: number) {
    if (running.current || !grid.current) return;
    const piece = (index: number) => grid.current?.querySelector<HTMLElement>(
      '[data-cell="' + index + '"] .gem-piece');
    const from = piece(first), to = piece(second);
    if (!from || !to) return;
    running.current = true;
    setMoving(true);
    if (sound && volume && typeof AudioContext !== "undefined") {
      try {
        audio.current ??= new AudioContext();
        void audio.current.resume().catch(() => undefined);
      } catch { /* Audio availability does not affect a move. */ }
    }

    const origin = from.getBoundingClientRect(), target = to.getBoundingClientRect();
    const dx = target.left - origin.left, dy = target.top - origin.top;
    const motion = !reduced && !matchMedia("(prefers-reduced-motion: reduce)").matches &&
      typeof from.animate === "function";
    const slide = async (back: boolean) => {
      tracks.current.forEach(animation => animation.cancel());
      tracks.current = [];
      if (!motion || !grid.current) return;
      tracks.current = [from, to].map((element, index) => {
        const direction = index ? -1 : 1;
        const destination = `translate(${dx * direction}px, ${dy * direction}px)`;
        const frames = [{ transform: "translate(0, 0)" }, { transform: destination }];
        return element.animate(back ? frames.reverse() : frames,
          { duration: slideTime, easing: "cubic-bezier(.22,.7,.25,1)", fill: "forwards" });
      });
      await Promise.all(tracks.current.map(animation => animation.finished.catch(() => undefined)));
    };

    let presented = false;
    const forward = slide(false);
    try {
      await send("swap", { first, second }, async result => {
        presented = true;
        await forward;
        if (!grid.current) return;
        if (result.signal !== "cascade") {
          if (result.signal === "invalid" && sound && audio.current) playSound(audio.current, false, volume, 0);
          await slide(true);
          return;
        }
        for (const [index, step] of (result.gem_steps ?? []).entries()) {
          if (!grid.current) return;
          flushSync(() => setFrame(step));
          tracks.current.forEach(animation => animation.cancel());
          tracks.current = [];
          if (sound && audio.current) playSound(audio.current, true, volume, index);
          await rest(motion ? burstTime : 75);
        }
      });
      if (!presented) {
        await forward;
        await slide(true);
      }
    } finally {
      tracks.current.forEach(animation => animation.cancel());
      tracks.current = [];
      running.current = false;
      if (grid.current) {
        setFrame(null);
        setMoving(false);
      }
    }
  }
  return { frame, moving, swap };
}
