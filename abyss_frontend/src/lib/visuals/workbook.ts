/**
 * Spreadsheet artifacts: a workbook as made in Excel -- cells with formulas,
 * number formats and styles, across sheets -- worked out in the browser,
 * shown in an Excel-like grid (components/shared/artifacts/workbook-grid.tsx)
 * and saved as a real .xlsx whose formulas stay live.
 *
 * The content is JSON:
 *   {"filename"?, "sheets": [{"name", "cells": [[cell, ...], ...], "widths"?: [chars],
 *     "freeze"?: rows, "merges"?: ["A1:D1"]}]}
 * A cell is null, text, a number, true/false, or
 *   {"v"?: value, "f"?: "=SUM(B5:B9)", "fmt"?: "INR" | "USD" | ... | "number" | "integer" |
 *    "percent" | "date" | "text", "decimals"?: n, "style"?: "title" | "note" | "header" |
 *    "input" | "total" | "bold"}
 * Text is always text: only "f" is a formula. A percent is a fraction (0.25 = 25%);
 * a date is "YYYY-MM-DD". The older column-and-rows workbooks
 * ({"sheets": [{"name", "columns", "rows"}]}) read as the same model.
 */
import { z } from "zod";

import { spreadsheetSchema } from "./schemas";
import { type Sheet, asDate, asNumber, columnWidths, currencySymbol, excelSheetNames, MAX_ROWS, MAX_SHEETS } from "./spreadsheet";
import { workbookFunctions } from "./workbook-functions";

export const CELL_STYLES = ["title", "note", "header", "input", "total", "bold"] as const;
export type CellStyle = (typeof CELL_STYLES)[number];
export type Scalar = string | number | boolean | null;
export interface CellError {
  error: string;
}
export type CellResult = Scalar | CellError;

export interface WorkbookCell {
  v: Scalar;
  /** The formula, without its "=". */
  f?: string;
  fmt?: string;
  decimals?: number;
  style?: CellStyle;
}
/** Merged cells: the top-left one (0-based) and how many rows and columns. */
export interface Merge {
  row: number;
  col: number;
  rows: number;
  cols: number;
}
export interface WorkbookSheet {
  name: string;
  cells: (WorkbookCell | null)[][];
  /** The widest row's cell count. */
  columns: number;
  /** Column widths in characters (Excel's unit). */
  widths: number[];
  /** Rows kept in view when scrolling. */
  freeze: number;
  merges: Merge[];
}
export interface Workbook {
  filename?: string;
  sheets: WorkbookSheet[];
}
/** A workbook with every cell worked out: values[sheet][row][col]. */
export interface ComputedWorkbook extends Workbook {
  values: CellResult[][][];
}

// --- A1 references -----------------------------------------------------------

/** 0 -> A, 25 -> Z, 26 -> AA. */
export function columnName(index: number): string {
  let name = "";
  for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) name = String.fromCharCode(65 + ((n - 1) % 26)) + name;
  return name;
}

export const cellName = (row: number, col: number) => `${columnName(col)}${row + 1}`;

function parseCellName(ref: string): { row: number; col: number } | null {
  const m = /^\$?([A-Z]{1,3})\$?(\d{1,7})$/i.exec(ref.trim());
  if (!m || +m[2] < 1) return null;
  let col = 0;
  for (const ch of m[1].toUpperCase()) col = col * 26 + ch.charCodeAt(0) - 64;
  return { row: +m[2] - 1, col: col - 1 };
}

function parseMerge(range: string): Merge | null {
  const [a, b = a] = range.split(":");
  const start = parseCellName(a);
  const end = parseCellName(b);
  if (!start || !end) return null;
  const row = Math.min(start.row, end.row);
  const col = Math.min(start.col, end.col);
  return { row, col, rows: Math.abs(end.row - start.row) + 1, cols: Math.abs(end.col - start.col) + 1 };
}

// --- Dates as Excel keeps them (days since 1899-12-30) -------------------------

const EPOCH = Date.UTC(1899, 11, 30);
const DAY = 86_400_000;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dateSerial = (date: Date) => (date.getTime() - EPOCH) / DAY;
const formatDate = (serial: number) => {
  const date = new Date(EPOCH + Math.round(serial * DAY));
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()}`;
};

// --- Reading the JSON ----------------------------------------------------------

const scalar = z.union([z.string(), z.number(), z.boolean(), z.null()]);
const rawCell = z.union([
  scalar,
  z.object({
    v: scalar.optional(),
    f: z.string().optional(),
    fmt: z.string().optional(),
    decimals: z.number().int().min(0).max(10).optional(),
    style: z.string().optional(),
  }),
]);
const rawWorkbook = z.object({
  filename: z.string().optional(),
  sheets: z
    .array(
      z.object({
        name: z.string().optional(),
        cells: z.array(z.array(rawCell.optional()).nullable()).max(MAX_ROWS),
        widths: z.array(z.number().nullable()).optional(),
        freeze: z.number().int().min(0).optional(),
        merges: z.array(z.string()).optional(),
      }),
    )
    .min(1)
    .max(MAX_SHEETS),
});

function toCell(raw: z.infer<typeof rawCell> | undefined): WorkbookCell | null {
  if (raw === undefined || raw === null || raw === "") return null;
  if (typeof raw !== "object") return { v: raw };
  const style = (CELL_STYLES as readonly string[]).includes(raw.style ?? "") ? (raw.style as CellStyle) : undefined;
  const f = raw.f?.trim().replace(/^=/, "").trim() || undefined;
  let v = raw.v ?? null;
  if (raw.fmt === "date" && typeof v === "string") {
    const date = asDate(v);
    if (date) v = dateSerial(date);
  }
  if (v === "") v = null;
  if (v === null && !f && !style) return null;
  return { v, f, fmt: raw.fmt || undefined, decimals: raw.decimals, style };
}

/** Bounds of a column sized to its values, in characters. */
const AUTO_WIDTH = { min: 8, max: 50 };

/** An older column-and-rows sheet as cells: a header row, then its rows typed by column. */
function fromTable(sheet: Sheet): WorkbookSheet {
  const header: WorkbookCell[] = sheet.columns.map((c) => ({ v: c.label, style: "header" }));
  const rows = sheet.rows.map((row) =>
    sheet.columns.map((column, i): WorkbookCell | null => {
      const value = row[i] ?? null;
      if (value === null || value === "") return null;
      if (typeof value === "boolean") return { v: value };
      const n = asNumber(value);
      const whole = n !== null && Number.isInteger(n);
      switch (column.type) {
        case "number":
          return n === null ? { v: String(value) } : { v: n, fmt: "number", decimals: whole ? 0 : 2 };
        case "integer":
          return n === null ? { v: String(value) } : { v: Math.round(n), fmt: "integer" };
        case "currency":
          return n === null ? { v: String(value) } : { v: n, fmt: column.currency?.toUpperCase() || "number", decimals: 2 };
        case "percent":
          return n === null ? { v: String(value) } : { v: n / 100, fmt: "percent", decimals: whole ? 0 : 2 };
        case "date": {
          const date = asDate(value);
          return date ? { v: dateSerial(date), fmt: "date" } : { v: String(value) };
        }
        default:
          return { v: String(value) };
      }
    }),
  );
  return { name: sheet.name, cells: [header, ...rows], columns: sheet.columns.length, widths: columnWidths(sheet), freeze: 1, merges: [] };
}

/**
 * A spreadsheet artifact's workbook (either form); null when its JSON can't
 * be read. Sheet names are made Excel-safe, merges that overlap are dropped.
 */
export function readWorkbook(content: string): Workbook | null {
  let json: unknown;
  try {
    json = JSON.parse(content);
  } catch {
    return null;
  }
  if (!json || typeof json !== "object" || Array.isArray(json)) return null;
  const sheets = (json as { sheets?: unknown }).sheets;
  const cellsForm = Array.isArray(sheets) && sheets.some((s) => s && typeof s === "object" && "cells" in s);
  if (!cellsForm) {
    const legacy = spreadsheetSchema.safeParse({ ...json, format: "spreadsheet", title: "" });
    return legacy.success ? { filename: legacy.data.filename, sheets: legacy.data.sheets.map(fromTable) } : null;
  }
  const parsed = rawWorkbook.safeParse(json);
  if (!parsed.success) return null;
  const names = excelSheetNames(parsed.data.sheets.map((s, i) => s.name ?? `Sheet ${i + 1}`));
  return {
    filename: parsed.data.filename,
    sheets: parsed.data.sheets.map((raw, index) => {
      const cells = raw.cells.map((row) => (row ?? []).map(toCell));
      const columns = Math.max(1, ...cells.map((row) => row.length));
      const merges: Merge[] = [];
      for (const merge of (raw.merges ?? []).map(parseMerge)) {
        const overlaps = (m: Merge) =>
          merge && merge.row < m.row + m.rows && m.row < merge.row + merge.rows && merge.col < m.col + m.cols && m.col < merge.col + merge.cols;
        if (merge && merge.rows * merge.cols > 1 && !merges.some(overlaps)) merges.push(merge);
      }
      return {
        name: names[index],
        cells,
        columns,
        widths: Array.from({ length: columns }, (_, c) => raw.widths?.[c] ?? 0),
        freeze: Math.min(raw.freeze ?? 0, cells.length),
        merges,
      };
    }),
  };
}

// --- Showing values ------------------------------------------------------------

const grouped = (n: number, decimals: number) =>
  n.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });

/** Excel's General format: whole numbers as they are, others to 10 significant digits. */
const general = (n: number) => (Number.isInteger(n) && Math.abs(n) < 1e15 ? String(n) : String(Number(n.toPrecision(10))));

export const isError = (value: CellResult): value is CellError => typeof value === "object" && value !== null;

/** A worked-out value as the cell shows it, in its number format. */
export function formatResult(value: CellResult, cell: WorkbookCell | null): string {
  if (value === null || value === "") return "";
  if (isError(value)) return value.error;
  if (typeof value === "boolean") return value ? "TRUE" : "FALSE";
  if (typeof value === "string") return value;
  if (!Number.isFinite(value)) return "#NUM!";
  const decimals = cell?.decimals;
  switch (cell?.fmt) {
    case undefined:
    case "text":
      return general(value);
    case "percent":
      return `${grouped(value * 100, decimals ?? 1)}%`;
    case "integer":
      return grouped(value, 0);
    case "number":
      return grouped(value, decimals ?? 2);
    case "date":
      return formatDate(value);
    default: {
      // A currency code: its symbol, no decimals unless asked for.
      const digits = grouped(Math.abs(value), decimals ?? 0);
      const negative = value < 0 && /[1-9]/.test(digits);
      return `${negative ? "-" : ""}${currencySymbol(cell?.fmt)}${digits}`;
    }
  }
}

/** What the formula bar shows for a cell: its formula, else the value as typed. */
export function cellInput(cell: WorkbookCell | null): string {
  if (!cell) return "";
  if (cell.f) return `=${cell.f}`;
  const { v } = cell;
  if (v === null) return "";
  if (typeof v === "boolean") return v ? "TRUE" : "FALSE";
  if (typeof v === "number") {
    if (cell.fmt === "percent") return `${general(v * 100)}%`;
    if (cell.fmt === "date") return formatDate(v);
    return general(v);
  }
  return v;
}

/** Numbers sit right, text left, true/false and errors in the middle -- as in Excel. */
export function cellAlign(value: CellResult, cell: WorkbookCell | null): "left" | "right" | "center" {
  if (cell?.style === "header") return "center";
  if (typeof value === "number") return "right";
  if (typeof value === "boolean" || isError(value)) return "center";
  return "left";
}

/** Column widths: as given, else from the longest value shown. */
export function sheetWidths(book: ComputedWorkbook, s: number): number[] {
  const sheet = book.sheets[s];
  return sheet.widths.map((given, c) => {
    if (given > 0) return Math.min(Math.max(given, 2), 100);
    let longest = 0;
    sheet.cells.forEach((row, r) => {
      const cell = row[c] ?? null;
      // A title or note runs over the columns beside it, so it doesn't widen its own.
      if (cell && cell.style !== "title" && cell.style !== "note") longest = Math.max(longest, formatResult(book.values[s][r][c], cell).length);
    });
    return Math.min(Math.max(longest + 2, AUTO_WIDTH.min), AUTO_WIDTH.max);
  });
}

// --- Working out the formulas --------------------------------------------------

/**
 * Every formula's value, each after the cells it reads (circular ones are
 * #CIRC!). The formula engine loads only when a workbook has formulas.
 */
export async function computeWorkbook(book: Workbook): Promise<ComputedWorkbook> {
  const values: CellResult[][][] = book.sheets.map((sheet) =>
    sheet.cells.map((row) => Array.from({ length: sheet.columns }, (_, c) => row[c]?.v ?? null)),
  );
  const formulas: { s: number; row: number; col: number; f: string }[] = [];
  book.sheets.forEach((sheet, s) =>
    sheet.cells.forEach((cells, row) => cells.forEach((cell, col) => cell?.f && formulas.push({ s, row, col, f: cell.f }))),
  );
  if (!formulas.length) return { ...book, values };

  const { default: FormulaParser } = await import("fast-formula-parser");
  const { DepParser, FormulaError } = FormulaParser;
  const sheetIndex = new Map(book.sheets.map((sheet, s) => [sheet.name.toLowerCase(), s]));
  const indexOf = (name: string | undefined, fallback: number) => (name === undefined ? fallback : sheetIndex.get(name.toLowerCase()));

  // Which formulas each formula reads, through its cells and ranges.
  const at = new Map(formulas.map((cell, i) => [`${cell.s}:${cell.row}:${cell.col}`, i]));
  const deps: number[][] = formulas.map(() => []);
  const broken = new Map<number, string>();
  const depParser = new DepParser();
  formulas.forEach((cell, i) => {
    let refs;
    try {
      refs = depParser.parse(cell.f, { sheet: book.sheets[cell.s].name, row: cell.row + 1, col: cell.col + 1 });
    } catch {
      broken.set(i, "#ERROR!");
      return;
    }
    for (const ref of refs) {
      const s = indexOf(ref.sheet, cell.s);
      if (s === undefined) {
        broken.set(i, "#REF!");
        continue;
      }
      if ("row" in ref) {
        const j = at.get(`${s}:${ref.row - 1}:${ref.col - 1}`);
        if (j !== undefined) deps[i].push(j);
      } else {
        formulas.forEach((other, j) => {
          if (other.s === s && other.row + 1 >= ref.from.row && other.row + 1 <= ref.to.row && other.col + 1 >= ref.from.col && other.col + 1 <= ref.to.col)
            deps[i].push(j);
        });
      }
    }
  });

  // Order them so each comes after what it reads; a loop marks its formulas circular.
  const state = new Uint8Array(formulas.length); // 0 unseen, 1 on the path, 2 done
  const order: number[] = [];
  const circular = new Set<number>();
  for (let start = 0; start < formulas.length; start++) {
    if (state[start]) continue;
    const path: [number, number][] = [[start, 0]];
    state[start] = 1;
    while (path.length) {
      const top = path[path.length - 1];
      const [node, next] = top;
      if (next < deps[node].length) {
        top[1]++;
        const dep = deps[node][next];
        if (state[dep] === 0) {
          state[dep] = 1;
          path.push([dep, 0]);
        } else if (state[dep] === 1) {
          for (let k = path.findIndex(([n]) => n === dep); k < path.length; k++) circular.add(path[k][0]);
        }
      } else {
        state[node] = 2;
        order.push(node);
        path.pop();
      }
    }
  }

  const read = (s: number, row: number, col: number): unknown => {
    const value = values[s][row]?.[col] ?? null;
    return isError(value) ? new FormulaError(value.error) : value;
  };
  const parser = new FormulaParser({
    functions: workbookFunctions(FormulaError),
    onCell: ({ sheet, row, col }) => {
      const s = sheetIndex.get(sheet.toLowerCase());
      if (s === undefined) throw FormulaError.REF;
      return read(s, row - 1, col - 1);
    },
    onRange: ({ sheet, from, to }) => {
      const s = sheetIndex.get(sheet.toLowerCase());
      if (s === undefined) throw FormulaError.REF;
      // Whole columns or rows (A:A) stop at the sheet's last cell.
      const lastRow = Math.min(to.row, values[s].length);
      const lastCol = Math.min(to.col, book.sheets[s].columns);
      const rows: unknown[][] = [];
      for (let r = from.row; r <= Math.max(lastRow, from.row); r++) {
        const line: unknown[] = [];
        for (let c = from.col; c <= Math.max(lastCol, from.col); c++) line.push(read(s, r - 1, c - 1));
        rows.push(line);
      }
      return rows;
    },
  });
  for (const i of order) {
    const { s, row, col, f } = formulas[i];
    let result: CellResult;
    if (circular.has(i)) result = { error: "#CIRC!" };
    else if (broken.has(i)) result = { error: broken.get(i)! };
    else {
      try {
        result = toResult(parser.parse(f, { sheet: book.sheets[s].name, row: row + 1, col: col + 1 }), FormulaError);
      } catch (error) {
        const message = String((error as { details?: { message?: string } })?.details?.message ?? (error as Error)?.message ?? "");
        result = { error: /not implemented/i.test(message) ? "#NAME?" : error instanceof FormulaError && error.error !== "#ERROR!" ? error.error : "#ERROR!" };
      }
    }
    values[s][row][col] = result;
  }
  return { ...book, values };
}

function toResult(raw: unknown, FormulaError: typeof import("fast-formula-parser").FormulaError): CellResult {
  let value = raw;
  while (Array.isArray(value)) value = value[0];
  if (value instanceof FormulaError) return { error: value.error };
  if (value === undefined || value === null) return 0;
  if (typeof value === "number") return Number.isFinite(value) ? value : { error: "#NUM!" };
  if (typeof value === "string" || typeof value === "boolean") return value;
  return { error: "#VALUE!" };
}

// --- The .xlsx file --------------------------------------------------------------

/** Each style as Excel cell formatting: the look of a model built by hand. */
const XLSX_STYLES: Record<CellStyle, Record<string, unknown>> = {
  title: { fontWeight: "bold", fontSize: 14 },
  note: { fontStyle: "italic", textColor: "#595959" },
  header: { fontWeight: "bold", textColor: "#FFFFFF", backgroundColor: "#1F4E78", align: "center", alignVertical: "center" },
  input: { textColor: "#0000FF" },
  total: { fontWeight: "bold", topBorderStyle: "thin", topBorderColor: "#000000" },
  bold: { fontWeight: "bold" },
};

const decimalsPart = (n: number) => (n > 0 ? `.${"0".repeat(n)}` : "");

/** A cell's Excel number format; undefined for General. */
export function excelFormat(cell: WorkbookCell): string | undefined {
  const d = cell.decimals;
  switch (cell.fmt) {
    case undefined:
      return undefined;
    case "text":
      return "@";
    case "percent":
      return `0${decimalsPart(d ?? 1)}%`;
    case "integer":
      return "#,##0";
    case "number":
      return `#,##0${decimalsPart(d ?? 2)}`;
    case "date":
      return "d mmm yyyy";
    default: {
      const symbol = currencySymbol(cell.fmt).replace(/"/g, "");
      return `"${symbol}"#,##0${decimalsPart(d ?? 0)}`;
    }
  }
}

// Functions newer than Excel 2007 are stored as _xlfn.NAME in the file
// (Excel shows the plain name): every dotted name but ERROR.TYPE, and these.
const NEWER_FUNCTIONS = new Set(
  "ACOT ACOTH ARABIC BASE BITAND BITLSHIFT BITOR BITRSHIFT BITXOR COMBINA CONCAT COT COTH CSC CSCH DAYS DECIMAL GAMMA GAUSS IFNA IFS IMCOSH IMCOT IMCSC IMCSCH IMSEC IMSECH IMSINH IMTAN ISOWEEKNUM MAXIFS MINIFS NUMBERVALUE PHI SEC SECH SWITCH TEXTJOIN UNICHAR UNICODE XLOOKUP XOR".split(" "),
);

/** A formula as the file stores it: newer functions prefixed, text in quotes left alone. */
export function fileFormula(formula: string): string {
  return formula
    .split(/("(?:[^"]|"")*")/)
    .map((part, i) =>
      i % 2
        ? part
        : part.replace(/(?<![\w.])([A-Za-z][A-Za-z0-9.]*)(?=\s*\()/g, (name: string) => {
            const upper = name.toUpperCase();
            return (upper.includes(".") && upper !== "ERROR.TYPE") || NEWER_FUNCTIONS.has(upper) ? `_xlfn.${upper}` : name;
          }),
    )
    .join("");
}

const escapeXml = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/**
 * The workbook as an .xlsx: formulas stay formulas (with the values worked
 * out here stored beside them, for apps that don't recalculate) and Excel
 * recalculates on opening. The writers load only when a file is asked for.
 */
export async function workbookXlsx(book: ComputedWorkbook): Promise<Blob> {
  const [{ default: writeXlsxFile }, { unzipSync, zipSync, strToU8, strFromU8 }] = await Promise.all([
    import("write-excel-file/browser"),
    import("fflate"),
  ]);
  const sheets = book.sheets.map((sheet, s) => {
    const covered = new Set<string>();
    const spans = new Map<string, Merge>();
    for (const m of sheet.merges) {
      spans.set(`${m.row}:${m.col}`, m);
      for (let r = m.row; r < m.row + m.rows; r++)
        for (let c = m.col; c < m.col + m.cols; c++) if (r !== m.row || c !== m.col) covered.add(`${r}:${c}`);
    }
    const rowCount = Math.max(sheet.cells.length, ...sheet.merges.map((m) => m.row + m.rows));
    const data = Array.from({ length: rowCount }, (_, r) =>
      Array.from({ length: sheet.columns }, (_, c) => {
        if (covered.has(`${r}:${c}`)) return null;
        const cell = sheet.cells[r]?.[c] ?? null;
        const merge = spans.get(`${r}:${c}`);
        const look: Record<string, unknown> = {
          ...(cell?.style ? XLSX_STYLES[cell.style] : {}),
          ...(merge ? { columnSpan: merge.cols, rowSpan: merge.rows } : {}),
        };
        const format = cell && excelFormat(cell);
        if (format) look.format = format;
        if (cell?.f) return { type: "Formula", value: `=${cell.f}`, ...look };
        const v = cell?.v ?? null;
        if (v === null) return Object.keys(look).length ? { type: String, value: "", ...look } : null;
        if (typeof v === "number") return { type: Number, value: v, ...look };
        if (typeof v === "boolean") return { type: Boolean, value: v, ...look };
        return { type: String, value: v, ...look };
      }),
    );
    return {
      sheet: sheet.name,
      data,
      columns: sheetWidths(book, s).map((width) => ({ width })),
      ...(sheet.freeze ? { stickyRowsCount: sheet.freeze } : {}),
    };
  });
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const blob: Blob = await writeXlsxFile(sheets as any).toBlob();

  // Store each formula's value beside it, and ask Excel to recalculate on opening.
  const files = unzipSync(new Uint8Array(await blob.arrayBuffer()));
  book.sheets.forEach((_, s) => {
    const path = `xl/worksheets/sheet${s + 1}.xml`;
    if (!files[path]) return;
    const xml = strFromU8(files[path]).replace(/<c r="([A-Z]+)(\d+)"([^>]*)><f>([\s\S]*?)<\/f><\/c>/g, (whole, letters: string, row: string, attrs: string, formula: string) => {
      const ref = parseCellName(`${letters}${row}`);
      const value = ref ? book.values[s][ref.row]?.[ref.col] : undefined;
      const f = fileFormula(formula.replace(/^=/, ""));
      if (value === undefined || value === null) return `<c r="${letters}${row}"${attrs}><f>${f}</f></c>`;
      if (isError(value)) return `<c r="${letters}${row}"${attrs} t="e"><f>${f}</f><v>${escapeXml(value.error)}</v></c>`;
      if (typeof value === "number") return `<c r="${letters}${row}"${attrs}><f>${f}</f><v>${value}</v></c>`;
      if (typeof value === "boolean") return `<c r="${letters}${row}"${attrs} t="b"><f>${f}</f><v>${value ? 1 : 0}</v></c>`;
      return `<c r="${letters}${row}"${attrs} t="str"><f>${f}</f><v>${escapeXml(value)}</v></c>`;
    });
    files[path] = strToU8(xml);
  });
  if (files["xl/workbook.xml"]) {
    const xml = strFromU8(files["xl/workbook.xml"]).replace(/<calcPr\b[^>]*?\/>|<calcPr\b[^>]*>\s*<\/calcPr>/, '<calcPr fullCalcOnLoad="1"/>');
    files["xl/workbook.xml"] = strToU8(xml);
  }
  return new Blob([zipSync(files)], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
}
