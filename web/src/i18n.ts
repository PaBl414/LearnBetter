import type { Language } from "./api";

export type Translate = (polish: string, english: string) => string;

export function translate(language: Language): Translate {
  return (polish, english) => language === "en" ? english : polish;
}
