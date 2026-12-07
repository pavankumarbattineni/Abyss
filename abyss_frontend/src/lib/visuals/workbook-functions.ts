/**
 * Excel functions the formula engine (fast-formula-parser) leaves out but
 * workbooks use all the time: MAX/MIN, the *IFS family, MATCH/XLOOKUP, the
 * loan functions and a few more. Each follows Excel: ranges skip text and
 * blanks, an error in the data is the result, criteria read like ">=100",
 * "<>Done" or "Rent*".
 */
import type { FormulaError as FormulaErrorType, FunctionArg } from "fast-formula-parser";

type Errors = typeof FormulaErrorType;

/** Every value an argument holds, a range's rows read row by row. */
const valuesOf = (arg: FunctionArg | undefined): unknown[] =>
  !arg || arg.omitted ? [] : Array.isArray(arg.value) ? (arg.value as unknown[][]).flat() : [arg.value];

const scalarOf = (arg: FunctionArg | undefined): unknown => valuesOf(arg)[0] ?? null;

/** A criterion as a test: ">=100", "<>Done", "Rent*" (wildcards), "" (blank), or a plain value. */
export function criterion(raw: unknown): (value: unknown) => boolean {
  if (typeof raw === "number" || typeof raw === "boolean") return (value) => value === raw;
  const [, op = "=", rest = ""] = /^(<=|>=|<>|<|>|=)?([\s\S]*)$/.exec(String(raw ?? "")) ?? [];
  const n = rest.trim() !== "" && !Number.isNaN(Number(rest)) ? Number(rest) : null;
  const compare = (a: number | string, b: number | string) => (a < b ? -1 : a > b ? 1 : 0);
  const holds = (c: number) =>
    ({ "=": c === 0, "<>": c !== 0, "<": c < 0, "<=": c <= 0, ">": c > 0, ">=": c >= 0 })[op as "="];
  if (n !== null) return (value) => (typeof value === "number" ? holds(compare(value, n)) : op === "<>");
  const blank = (value: unknown) => value === null || value === undefined || value === "";
  if (rest === "" && (op === "=" || op === "<>")) return (value) => (op === "=" ? blank(value) : !blank(value));
  if (op === "=" || op === "<>") {
    const pattern = new RegExp(
      `^${rest.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/~\*/g, "\u0000").replace(/~\?/g, "\u0001").replace(/\*/g, "[\\s\\S]*").replace(/\?/g, "[\\s\\S]").replace(/\u0000/g, "\\*").replace(/\u0001/g, "\\?")}$`,
      "i",
    );
    return (value) => !blank(value) && typeof value !== "number" && pattern.test(String(value)) === (op === "=");
  }
  const text = rest.toLowerCase();
  return (value) => typeof value === "string" && holds(compare(value.toLowerCase(), text));
}

export function workbookFunctions(FormulaError: Errors): Record<string, (...args: FunctionArg[]) => unknown> {
  /** An argument as one number (a range: its first cell); left out or blank: fallback. */
  const numberOf = (arg: FunctionArg | undefined, fallback = 0): number => {
    const value = scalarOf(arg);
    if (value instanceof FormulaError) throw value;
    if (value === null || value === "") return fallback;
    const n = Number(value);
    if (Number.isNaN(n)) throw FormulaError.VALUE;
    return n;
  };
  const most = (list: number[], largest: boolean) => (list.length ? (largest ? Math.max(...list) : Math.min(...list)) : 0);
  /** The numbers among the arguments; the first error in them is thrown (Excel returns it). */
  const numbers = (args: FunctionArg[]) => {
    const out: number[] = [];
    for (const arg of args) {
      for (const value of valuesOf(arg)) {
        if (value instanceof FormulaError) throw value;
        if (typeof value === "number") out.push(value);
        else if (!arg.isArray && (typeof value === "boolean" || (typeof value === "string" && value.trim() !== "" && !Number.isNaN(Number(value)))))
          out.push(Number(value));
      }
    }
    return out;
  };
  /** The rows of `values` that meet every (range, criterion) pair: their positions. */
  const matching = (pairs: FunctionArg[], size: number) => {
    if (pairs.length % 2) throw FormulaError.VALUE;
    const tests: [unknown[], (value: unknown) => boolean][] = [];
    for (let i = 0; i < pairs.length; i += 2) {
      const range = valuesOf(pairs[i]);
      if (range.length !== size) throw FormulaError.VALUE;
      tests.push([range, criterion(scalarOf(pairs[i + 1]))]);
    }
    return Array.from({ length: size }, (_, i) => i).filter((i) => tests.every(([range, test]) => test(range[i])));
  };
  const picked = (target: FunctionArg, pairs: FunctionArg[]) => {
    const values = valuesOf(target);
    return matching(pairs, values.length)
      .map((i) => values[i])
      .filter((v): v is number => typeof v === "number");
  };
  const nonEmpty = <T,>(list: T[]) => {
    if (!list.length) throw FormulaError.DIV0;
    return list;
  };
  const variance = (list: number[], sample: boolean) => {
    if (list.length < (sample ? 2 : 1)) throw FormulaError.DIV0;
    const mean = list.reduce((a, b) => a + b, 0) / list.length;
    return list.reduce((a, b) => a + (b - mean) ** 2, 0) / (list.length - (sample ? 1 : 0));
  };
  const nth = (arg: FunctionArg, k: FunctionArg, largest: boolean) => {
    const list = numbers([arg]).sort((a, b) => (largest ? b - a : a - b));
    const n = numberOf(k);
    if (n < 1 || n > list.length) throw FormulaError.NUM;
    return list[Math.ceil(n) - 1];
  };
  const rank = (n: FunctionArg, ref: FunctionArg, order?: FunctionArg) => {
    const value = numberOf(n);
    const list = numbers([ref]);
    if (!list.includes(value)) throw FormulaError.NA;
    return 1 + list.filter((v) => (numberOf(order) ? v < value : v > value)).length;
  };
  const same = (a: unknown, b: unknown) =>
    typeof a === "string" && typeof b === "string" ? a.toLowerCase() === b.toLowerCase() : a === b;
  const growth = (rate: number, periods: number) => (1 + rate) ** periods;
  const median = (list: number[]) => {
    const sorted = nonEmpty(list).sort((a, b) => a - b);
    const mid = sorted.length >> 1;
    return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  };

  return {
    MAX: (...args) => most(numbers(args), true),
    MIN: (...args) => most(numbers(args), false),
    MEDIAN: (...args) => median(numbers(args)),
    LARGE: (arg, k) => nth(arg, k, true),
    SMALL: (arg, k) => nth(arg, k, false),
    COUNTA: (...args) => args.flatMap(valuesOf).filter((v) => v !== null && v !== undefined && v !== "").length,
    COUNTBLANK: (...args) => args.flatMap(valuesOf).filter((v) => v === null || v === undefined || v === "").length,
    COUNTIFS: (...pairs) => matching(pairs, valuesOf(pairs[0]).length).length,
    SUMIFS: (target, ...pairs) => picked(target, pairs).reduce((a, b) => a + b, 0),
    AVERAGEIFS: (target, ...pairs) => {
      const list = nonEmpty(picked(target, pairs));
      return list.reduce((a, b) => a + b, 0) / list.length;
    },
    MAXIFS: (target, ...pairs) => most(picked(target, pairs), true),
    MINIFS: (target, ...pairs) => most(picked(target, pairs), false),
    MATCH: (lookup, range, type) => {
      const value = scalarOf(lookup);
      const list = valuesOf(range);
      const kind = numberOf(type, 1);
      if (kind === 0) {
        const test = typeof value === "string" ? criterion(value) : (v: unknown) => same(v, value);
        const at = list.findIndex((v) => test(v));
        if (at < 0) throw FormulaError.NA;
        return at + 1;
      }
      // Sorted ascending (1): the last value <= lookup; descending (-1): the last value >= lookup.
      let at = -1;
      list.forEach((v, i) => {
        if (v === null || typeof v !== typeof value) return;
        if (kind > 0 ? (v as number) <= (value as number) : (v as number) >= (value as number)) at = i;
      });
      if (at < 0) throw FormulaError.NA;
      return at + 1;
    },
    XLOOKUP: (lookup, range, results, missing) => {
      const value = scalarOf(lookup);
      const at = valuesOf(range).findIndex((v) => same(v, value));
      if (at < 0) {
        if (missing && !missing.omitted) return scalarOf(missing);
        throw FormulaError.NA;
      }
      return valuesOf(results)[at] ?? null;
    },
    CHOOSE: (index, ...options) => {
      const i = Math.trunc(numberOf(index));
      if (i < 1 || i > options.length) throw FormulaError.VALUE;
      return scalarOf(options[i - 1]);
    },
    SUBSTITUTE: (text, from, to, instance) => {
      const source = String(scalarOf(text) ?? "");
      const old = String(scalarOf(from) ?? "");
      const replacement = String(scalarOf(to) ?? "");
      if (!old) return source;
      if (!instance || instance.omitted) return source.split(old).join(replacement);
      const n = Math.trunc(numberOf(instance));
      let at = -1;
      for (let i = 0; i < n; i++) {
        at = source.indexOf(old, at + 1);
        if (at < 0) return source;
      }
      return source.slice(0, at) + replacement + source.slice(at + old.length);
    },
    TEXTJOIN: (delimiter, ignoreEmpty, ...args) =>
      args
        .flatMap(valuesOf)
        .filter((v) => !(scalarOf(ignoreEmpty) && (v === null || v === "")))
        .map((v) => (v === null ? "" : typeof v === "boolean" ? (v ? "TRUE" : "FALSE") : String(v)))
        .join(String(scalarOf(delimiter) ?? "")),
    STDEV: (...args) => Math.sqrt(variance(numbers(args), true)),
    "STDEV.S": (...args) => Math.sqrt(variance(numbers(args), true)),
    "STDEV.P": (...args) => Math.sqrt(variance(numbers(args), false)),
    VAR: (...args) => variance(numbers(args), true),
    "VAR.S": (...args) => variance(numbers(args), true),
    "VAR.P": (...args) => variance(numbers(args), false),
    RANK: rank,
    "RANK.EQ": rank,
    // Loans and savings, Excel's sign convention: money paid out is negative.
    PMT: (rate, periods, present, future, due) => {
      const [r, n, pv, fv, type] = [numberOf(rate), numberOf(periods), numberOf(present), numberOf(future), numberOf(due)];
      if (!n) throw FormulaError.NUM;
      if (!r) return -(pv + fv) / n;
      return (-r * (fv + pv * growth(r, n))) / ((1 + r * type) * (growth(r, n) - 1));
    },
    FV: (rate, periods, payment, present, due) => {
      const [r, n, pmt, pv, type] = [numberOf(rate), numberOf(periods), numberOf(payment), numberOf(present), numberOf(due)];
      if (!r) return -(pv + pmt * n);
      return -(pv * growth(r, n) + (pmt * (1 + r * type) * (growth(r, n) - 1)) / r);
    },
    PV: (rate, periods, payment, future, due) => {
      const [r, n, pmt, fv, type] = [numberOf(rate), numberOf(periods), numberOf(payment), numberOf(future), numberOf(due)];
      if (!r) return -(fv + pmt * n);
      return -(fv + (pmt * (1 + r * type) * (growth(r, n) - 1)) / r) / growth(r, n);
    },
    NPV: (rate, ...flows) => {
      const r = numberOf(rate);
      return numbers(flows).reduce((sum, v, i) => sum + v / growth(r, i + 1), 0);
    },
  };
}
