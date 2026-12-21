export type OrbitPace = "free" | "adaptive";
export type PaceState = { seconds: number; correct: number; wrong: number };

export const initialOrbitPace: PaceState = { seconds: 12, correct: 0, wrong: 0 };

export function adjustOrbitPace(pace: PaceState, passed: boolean): PaceState {
  const correct = passed ? pace.correct + 1 : 0;
  const wrong = passed ? 0 : pace.wrong + 1;
  if (correct === 3 || wrong === 2) {
    return { seconds: Math.max(6, Math.min(24, pace.seconds + (passed ? -2 : 3))), correct: 0, wrong: 0 };
  }
  return { ...pace, correct, wrong };
}
