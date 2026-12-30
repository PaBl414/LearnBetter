import { useId, useRef } from "react";
import type { Translate } from "../i18n";

export type NumberedRegion = { id: string; number: number };

export default function RegionList({ regions, selected, choose, t, label, focus }: {
  regions: NumberedRegion[]; selected?: string; choose: (id: string) => void; t: Translate;
  label?: (region: NumberedRegion) => string;
  focus?: (id?: string) => void;
}) {
  const name = useId();
  const buttons = useRef(new Map<string, HTMLButtonElement>());
  return <ul aria-label={t("Obszary obrazu", "Image regions")} className="recall-region-list" id={name}>
    {regions.map((region, index) => <li key={region.id}>
      <button type="button" ref={button => { if (button) buttons.current.set(region.id, button); else buttons.current.delete(region.id); }}
        aria-pressed={selected === region.id} onFocus={() => focus?.(region.id)} onBlur={() => focus?.()} onClick={() => choose(region.id)} onKeyDown={event => {
          const offset = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
          if (offset === undefined) return;
          event.preventDefault();
          buttons.current.get(regions[(index + offset + regions.length) % regions.length].id)?.focus();
        }}>
        {label?.(region) ?? t("Obszar ", "Region ") + region.number}
      </button>
    </li>)}
  </ul>;
}
