type Translate = (polish: string, english: string) => string;

export function failureCode(status: number, code?: string): string | undefined;
export function failureText(code: string | undefined, t: Translate): string | undefined;
export function saveState(code: string | undefined, t: Translate): string;
export const portalLanguageKey: string;
export const expiredSessionKey: string;
