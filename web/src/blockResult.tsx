import { useState } from "react";
import { FigurePreview } from "./blocks";
import { blockPlacement, cellAnchor, figureColor } from "./blockPlacement";
import type { GameState } from "./games";
import type { Translate } from "./i18n";

type Result = Pick<GameState, "board" | "pieces" | "block_history">;

export function BlockResult({ result, t }: { result: Result; t: Translate }) {
  const [replay,setReplay] = useState(-1);
  const [after,setAfter] = useState(false);
  const step = result.block_history?.[replay];
  const board = step ? after ? step.after : step.board : result.board;
  const pieces = step ? after ? step.pieces.map((piece,i)=>i===step.piece?null:piece) : step.pieces : result.pieces;
  const count = board ? pieces?.reduce((sum,piece)=>sum+(piece ? board.filter((_,i)=>blockPlacement(board,piece,cellAnchor(i)).valid).length : 0),0) : 0;
  const [selected, setSelected] = useState<number | null>(null);
  const [cell, setCell] = useState<number | null>(null);
  const figure = selected === null ? null : pieces?.[selected];
  const preview = board && figure && cell !== null ? blockPlacement(board, figure, cellAnchor(cell)) : null;
  return <section className="panel block-result">
    {!!result.block_history?.length && <div className="form-actions"><label>{t("Ostatnie ruchy","Recent moves")} <select value={replay} onChange={event=>{const index=Number(event.target.value); setReplay(index);setAfter(false);setSelected(result.block_history?.[index]?.piece??null);setCell(result.block_history?.[index]?.cell??null);}}>
      <option value={-1}>{t("Koniec gry","Final board")}</option>
      {result.block_history.map((_,i)=><option key={i} value={i}>{t("Ruch","Move")} {i+1}</option>)}
    </select></label>{step && <button onClick={()=>setAfter(!after)}>{after?t("Przed ruchem","Before move"):t("Po ruchu","After move")}</button>}</div>}
    {board && <>
      <h2>{t("Ostatnia plansza", "Final board")}</h2>
      <div className="game-grid game-blocks" role="group" aria-label={t("Ostatnia plansza", "Final board")}>
        {board.map((color, index) => {
          const anchor = cellAnchor(index);
          const occupied = preview?.occupied.has(index);
          return <button key={index} type="button" className="block-cell"
            aria-label={t("Pole", "Cell") + " " + (anchor.row + 1) + " × " + (anchor.col + 1) +
              (color ? " · " + t("Zajęte", "Occupied") : "")}
            onFocus={() => setCell(index)} onPointerEnter={() => setCell(index)} onClick={() => setCell(index)}>
            {!!color && <span className="block-tile" data-block-color={color} />}
            {preview && occupied && figure && <span className="block-target" data-block-color={figureColor(figure)}
              data-placement={preview.valid ? "valid" : "blocked"}
              data-collision={preview.collisions.has(index) || undefined} />}
          </button>;
        })}
      </div>
      <div className="game-pieces block-tray">
        {pieces?.map((piece, index) => piece && <button key={index} type="button"
          aria-pressed={selected === index} aria-label={t("Figura", "Piece") + " " + (index + 1)}
          onClick={() => setSelected(selected === index ? null : index)}>
          <FigurePreview piece={piece} color={figureColor(piece)} />
        </button>)}
      </div>
      <p>{t("Legalne ustawienia","Legal placements")}: {count}</p>
      {figure && <p role="status">{preview?.outside ? t("Poza planszą", "Outside the board") :
        preview?.collisions.size ? t("Pola są zajęte.", "Cells are occupied.") :
        preview ? t("Figura się mieści.", "The piece fits.") : t("Wskaż pole na planszy.", "Choose a cell.")}</p>}
    </>}
  </section>;
}
