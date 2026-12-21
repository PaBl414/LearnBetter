import type { Translate } from "./i18n";
export type SampleRow = {front:string;back:string;line?:number};
export function ImportSample({ rows, total, delimiter, t, lineKind="line" }: {rows:SampleRow[];total:number;delimiter?:string|null;t:Translate;lineKind?:"line"|"record"}) {
  const sample=rows.slice(0,5);
  const name=delimiter==="\t"?t("Tabulator","Tab"):delimiter===";"?t("Średnik","Semicolon"):delimiter===","?t("Przecinek","Comma"):delimiter;
  return <section className="import-sample" aria-label={t("Próbka importu", "Import sample")}>
    <p>{t("Próbka", "Sample")} · {sample.length} / {total}{name&&delimiter!=="auto"&&<> · {t("Separator", "Delimiter")}: {name}</>}</p>
    {sample.length>0&&<ol>{sample.map((row,index)=><li key={row.line??index}>
      {row.line!==undefined&&<span className="sample-line">{lineKind==="record"?t("Rekord","Record"):t("Wiersz","Line")} {row.line}</span>}
      <dl>{(["front","back"] as const).map(side=><div key={side} data-empty={!row[side].trim()}>
        <dt>{side==="front"?t("Pojęcie","Term"):t("Definicja","Definition")}</dt>
        <dd>{row[side].trim()?row[side]:<em>{t("Pusta strona","Empty side")}</em>}</dd>
      </div>)}</dl>
    </li>)}</ol>}
    {total>sample.length&&<p className="muted">{t("Pozostałe pary nie są pokazane w próbce.","The remaining pairs are not shown in the sample.")}</p>}
  </section>;
}
