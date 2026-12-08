"use client";

import { useMemo, useRef, useState, type KeyboardEvent } from "react";

import { cn } from "@/lib/utils";
import { safeUrl } from "@/lib/visuals/spreadsheet";
import {
  type CellStyle,
  type ComputedWorkbook,
  type WorkbookCell,
  cellAlign,
  cellInput,
  cellName,
  columnName,
  formatResult,
  sheetWidths,
} from "@/lib/visuals/workbook";

/** Excel's look for each cell style: the same as the .xlsx gets. */
export const CELL_LOOK: Record<CellStyle, string> = {
  title: "text-[15px] font-bold",
  note: "italic text-[#595959]",
  header: "bg-[#1F4E78] font-bold text-white",
  input: "text-[#0000FF]",
  total: "font-bold shadow-[inset_0_1px_0_#000]",
  bold: "font-bold",
};

export const SHEET_FONT = "Calibri, Carlito, 'Segoe UI', Arial, sans-serif";

const CHAR_PX = 7.5;
const ROW_HEADER_PX = 44;
// Empty rows and columns past the data, so the paper fills the view as in Excel.
const EXTRA = { rows: 12, minRows: 60, columns: 3, minColumns: 26 };

interface Shown {
  text: string;
  cell: WorkbookCell | null;
  align: "left" | "right" | "center";
  /** Merged: how many rows and columns it covers. */
  span?: { rows: number; cols: number };
  /** Hidden under a merged cell. */
  covered?: boolean;
  /** Text that runs over the empty cells to its right, as in Excel. */
  overflow?: boolean;
}

/**
 * A workbook as a spreadsheet app shows it: a formula bar with the selected
 * cell's formula, column letters and row numbers, the sheet as white paper,
 * and its sheets as tabs at the bottom. Click a cell or use the arrow keys.
 */
export function WorkbookGrid({ book }: { book: ComputedWorkbook }) {
  const [sheetIndex, setSheetIndex] = useState(0);
  const [selected, setSelected] = useState({ row: 0, col: 0 });
  const gridRef = useRef<HTMLDivElement>(null);
  const s = Math.min(sheetIndex, book.sheets.length - 1);
  const sheet = book.sheets[s];
  const layout = useSheetLayout(book, s);
  const rowCount = Math.max(sheet.cells.length + EXTRA.rows, EXTRA.minRows);
  const colCount = Math.max(sheet.columns + EXTRA.columns, EXTRA.minColumns);
  const selectedCell = sheet.cells[selected.row]?.[selected.col] ?? null;

  const select = (row: number, col: number) => {
    const next = { row: Math.max(0, Math.min(rowCount - 1, row)), col: Math.max(0, Math.min(colCount - 1, col)) };
    setSelected(next);
    requestAnimationFrame(() =>
      gridRef.current?.querySelector(`[data-cell="${next.row}:${next.col}"]`)?.scrollIntoView({ block: "nearest", inline: "nearest" }),
    );
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const moves: Record<string, [number, number]> = {
      ArrowUp: [-1, 0],
      ArrowDown: [1, 0],
      ArrowLeft: [0, -1],
      ArrowRight: [0, 1],
      Enter: [event.shiftKey ? -1 : 1, 0],
      Tab: [0, event.shiftKey ? -1 : 1],
    };
    const move = moves[event.key];
    if (!move) return;
    event.preventDefault();
    select(selected.row + move[0], selected.col + move[1]);
  };
  const openSheet = (index: number) => {
    setSheetIndex(index);
    setSelected({ row: 0, col: 0 });
    gridRef.current?.scrollTo({ top: 0, left: 0 });
  };

  return (
    <div className="flex h-full min-h-0 flex-col font-sans">
      {/* The formula bar: the cell's name, then its formula or the value as typed. */}
      <div className="flex shrink-0 items-stretch border-b border-border text-[13px]">
        <output aria-label="Selected cell" className="flex w-20 shrink-0 items-center border-r border-border px-2.5 font-medium text-foreground tabular-nums">
          {cellName(selected.row, selected.col)}
        </output>
        <span className="flex shrink-0 items-center border-r border-border px-2.5 font-serif text-sm text-muted-foreground italic" aria-hidden="true">
          fx
        </span>
        <output aria-label="Formula" className="min-w-0 flex-1 truncate px-2.5 py-1.5 font-mono text-[12.5px] text-foreground">
          {cellInput(selectedCell)}
        </output>
      </div>

      {/* The sheet: white paper in either theme, as the file looks in Excel. */}
      <div
        ref={gridRef}
        tabIndex={0}
        role="grid"
        aria-label={`${sheet.name} sheet`}
        aria-rowcount={rowCount}
        aria-colcount={colCount}
        onKeyDown={onKeyDown}
        className="min-h-0 flex-1 overflow-auto bg-white text-[13px] text-[#1f1f1f] [color-scheme:light] focus-visible:outline-none"
        style={{ fontFamily: SHEET_FONT }}
      >
        <SheetTable layout={layout} rowCount={rowCount} colCount={colCount} selected={selected} onSelect={select} />
      </div>

      {/* Its sheets, as tabs along the bottom. */}
      <div role="tablist" aria-label="Sheets" className="flex shrink-0 items-end gap-0.5 overflow-x-auto border-t border-border bg-muted/30 px-2 pt-1">
        {book.sheets.map((tab, index) => (
          <button
            key={tab.name}
            type="button"
            role="tab"
            aria-selected={index === s}
            onClick={() => openSheet(index)}
            className={cn(
              "shrink-0 rounded-t-md border border-b-0 px-3.5 py-1.5 text-[13px] whitespace-nowrap transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
              index === s
                ? "border-border bg-background font-medium text-[#217346] shadow-[inset_0_-2px_0_#217346] dark:text-[#5fbf8a] dark:shadow-[inset_0_-2px_0_#5fbf8a]"
                : "border-transparent text-muted-foreground hover:bg-surface-hover hover:text-foreground",
            )}
          >
            {tab.name}
          </button>
        ))}
      </div>
    </div>
  );
}

export type SheetLayout = ReturnType<typeof useSheetLayout>;

/** Each cell of a sheet as shown -- text, alignment, merges, overflow -- and its columns' widths in pixels. */
export function useSheetLayout(book: ComputedWorkbook, s: number) {
  return useMemo(() => {
    const sheet = book.sheets[s];
    const widths = sheetWidths(book, s);
    const grid: Shown[][] = Array.from({ length: sheet.cells.length }, (_, r) =>
      Array.from({ length: sheet.columns }, (_, c) => {
        const cell = sheet.cells[r][c] ?? null;
        const value = book.values[s][r][c];
        return { text: formatResult(value, cell), cell, align: cellAlign(value, cell) };
      }),
    );
    for (const m of sheet.merges) {
      for (let r = m.row; r < m.row + m.rows; r++)
        for (let c = m.col; c < m.col + m.cols; c++) if (grid[r]?.[c] && (r !== m.row || c !== m.col)) grid[r][c].covered = true;
      if (grid[m.row]?.[m.col]) grid[m.row][m.col].span = { rows: m.rows, cols: m.cols };
    }
    // Left-aligned text with nothing to its right spills over, like Excel (a merged one, past its last column).
    for (const row of grid)
      row.forEach((shown, c) => {
        const next = row[c + (shown.span?.cols ?? 1)];
        shown.overflow =
          !!shown.text && shown.align === "left" && (shown.span?.rows ?? 1) === 1 && (!next || (!next.text && !next.covered && !next.cell?.style));
      });
    const widthOf = (c: number) => Math.round((widths[c] ?? 8.43) * CHAR_PX + 10);
    return { grid, widthOf };
  }, [book, s]);
}

/** The width of a sheet's table: its row numbers and columns. */
export const sheetTableWidth = (layout: SheetLayout, colCount: number) =>
  ROW_HEADER_PX + Array.from({ length: colCount }, (_, c) => layout.widthOf(c)).reduce((a, b) => a + b, 0);

/**
 * A sheet as Excel draws it: grey column letters and row numbers, gridlines,
 * styled cells, the selected cell in green. The viewer's grid; without
 * onSelect, the still picture on a card (no links, nothing to focus).
 */
export function SheetTable({
  layout,
  rowCount,
  colCount,
  selected,
  onSelect,
}: {
  layout: SheetLayout;
  rowCount: number;
  colCount: number;
  selected: { row: number; col: number };
  onSelect?: (row: number, col: number) => void;
}) {
  const { grid, widthOf } = layout;
  const still = !onSelect;
  return (
    <table className="table-fixed border-separate border-spacing-0" style={{ width: sheetTableWidth(layout, colCount) }} aria-hidden={still || undefined}>
      <colgroup>
        <col style={{ width: ROW_HEADER_PX }} />
        {Array.from({ length: colCount }, (_, c) => (
          <col key={c} style={{ width: widthOf(c) }} />
        ))}
      </colgroup>
      <thead>
        <tr>
          <th className="sticky top-0 left-0 z-30 border-r border-b border-[#c8c8c8] bg-[#f3f3f3]" aria-hidden="true" />
          {Array.from({ length: colCount }, (_, c) => (
            <th
              key={c}
              scope="col"
              className={cn(
                "sticky top-0 z-20 h-6 border-r border-b border-[#d4d4d4] bg-[#f3f3f3] text-center text-xs font-normal text-[#555]",
                c === selected.col && "border-b-2 border-b-[#217346] bg-[#e1efe7] font-semibold text-[#217346]",
              )}
            >
              {columnName(c)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {Array.from({ length: rowCount }, (_, r) => (
          <tr key={r} className="h-[22px]">
            <th
              scope="row"
              className={cn(
                "sticky left-0 z-10 border-r border-b border-[#d4d4d4] bg-[#f3f3f3] px-1 text-center text-xs font-normal text-[#555] tabular-nums",
                r === selected.row && "border-r-2 border-r-[#217346] bg-[#e1efe7] font-semibold text-[#217346]",
              )}
            >
              {r + 1}
            </th>
            {Array.from({ length: colCount }, (_, c) => {
              const shown = grid[r]?.[c];
              if (shown?.covered) return null;
              const isSelected = r === selected.row && c === selected.col;
              return (
                <td
                  key={c}
                  data-cell={still ? undefined : `${r}:${c}`}
                  role={still ? undefined : "gridcell"}
                  aria-selected={still ? undefined : isSelected}
                  rowSpan={shown?.span?.rows}
                  colSpan={shown?.span?.cols}
                  onMouseDown={onSelect && (() => onSelect(r, c))}
                  className={cn(
                    "relative border-r border-b border-[#e1e1e1] px-1.5 whitespace-nowrap",
                    shown?.overflow ? "overflow-visible" : "overflow-hidden text-ellipsis",
                    shown?.align === "right" && "text-right tabular-nums",
                    shown?.align === "center" && "text-center",
                    shown?.cell?.style && CELL_LOOK[shown.cell.style],
                    isSelected && "outline-2 -outline-offset-1 outline-[#217346] outline-solid",
                  )}
                >
                  <CellText text={shown?.text ?? ""} overflow={!!shown?.overflow} still={still} />
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** A cell's text; a web address is a link, as Excel makes it (plain text in a still picture). */
function CellText({ text, overflow, still }: { text: string; overflow: boolean; still: boolean }) {
  const url = still ? null : safeUrl(text);
  if (url)
    return (
      <a href={url} target="_blank" rel="noopener noreferrer" className={cn("text-[#0563C1] underline", overflow && "relative z-[1]")}>
        {text}
      </a>
    );
  return overflow ? <span className="relative z-[1]">{text}</span> : text;
}
