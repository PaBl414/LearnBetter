export type GemStep = { board: number[]; removed: number[] };
export type MoveEffect = { signal: string | null; gem_steps?: GemStep[] };
export type PresentMove = (result: MoveEffect) => Promise<void>;
export type GameSend = (action: string, values?: object, present?: PresentMove) => Promise<void>;
