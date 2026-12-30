import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { Side } from "../cardMedia";
import type { Translate } from "../i18n";
import { modeLabel, modes, setupLink, type Mode } from "./model";

export default function RecallLink({ card, side, t }: { card: string; side: Side; t: Translate }) {
  const progress = useQuery({ queryKey: ["study", "image-recall", "card", card, side], retry: false,
    queryFn: ({ signal }) => api<Record<Mode, number>>("image-recall/cards/" + card + "/" + side, undefined, {}, signal) });
  const data = progress.data;
  return <div className="recall-card-entry">
    <Link to={setupLink(card, side)}>{t("Ucz się z obrazu", "Learn from an image")}</Link>
    {data && <details>
      <summary>{t("Mapa", "Map")} · {modes.reduce((sum, mode) => sum + data[mode], 0)} {t("do poprawy", "need work")}</summary>
      <ul>{modes.map(mode => <li key={mode}>{modeLabel(mode, t)} · {data[mode]}</li>)}</ul>
    </details>}
  </div>;
}
