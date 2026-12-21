import type { Side } from "./cardMedia";

export function answerSide(value: string | null): Side {
  return value === "back" ? "back" : "front";
}

export function visibleSide(answer: Side, flipped: boolean): Side {
  return flipped ? answer : answer === "front" ? "back" : "front";
}
