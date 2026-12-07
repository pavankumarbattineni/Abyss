/** The parts of fast-formula-parser (no types of its own) the workbook evaluator uses. */
declare module "fast-formula-parser" {
  export interface CellRef {
    sheet: string;
    row: number;
    col: number;
  }
  export interface RangeRef {
    sheet: string;
    from: { row: number; col: number };
    to: { row: number; col: number };
  }
  /** An argument as a function receives it: a value, or a range's rows. */
  export interface FunctionArg {
    value: unknown;
    isArray?: boolean;
    omitted?: boolean;
  }
  export class FormulaError extends Error {
    constructor(error: string, msg?: string, details?: unknown);
    readonly error: string;
    static readonly DIV0: FormulaError;
    static readonly NA: FormulaError;
    static readonly NAME: FormulaError;
    static readonly NUM: FormulaError;
    static readonly REF: FormulaError;
    static readonly VALUE: FormulaError;
  }
  export class DepParser {
    constructor(config?: object);
    parse(formula: string, position: CellRef): (CellRef | RangeRef)[];
  }
  export default class FormulaParser {
    constructor(config: {
      functions?: Record<string, (...args: FunctionArg[]) => unknown>;
      onCell?: (ref: CellRef) => unknown;
      onRange?: (ref: RangeRef) => unknown[][];
    });
    parse(formula: string, position: CellRef, allowReturnArray?: boolean): unknown;
    static DepParser: typeof DepParser;
    static FormulaError: typeof FormulaError;
  }
}
