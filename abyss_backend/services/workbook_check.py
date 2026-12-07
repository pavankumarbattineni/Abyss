"""The check of a spreadsheet artifact written as cells -- values, formulas,
number formats and styles, as in Excel (the viewer works the formulas out in
the browser and saves a real .xlsx; abyss_frontend/src/lib/visuals/workbook.ts).
Says exactly what is wrong, so the agent fixes it before the user sees a
#NAME? or a broken file: sheet names, cells, formats, merges, and every
formula's syntax, functions, sheets and circular references."""

import re

from constants import (
    SPREADSHEET_FORMULA_MAX_CHARS,
    SPREADSHEET_MAX_COLUMNS,
    SPREADSHEET_MAX_ROWS,
)
from services.artifact_service import ArtifactError

CELL_STYLES = ("title", "note", "header", "input", "total", "bold")
CELL_FORMATS = ("text", "number", "integer", "percent", "date")
_CELL_KEYS = ("v", "f", "fmt", "decimals", "style")
_CURRENCY = re.compile(r"[A-Z]{3}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_BAD_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")

# The functions the viewer can work out: the formula engine's own and those
# added beside it (workbook-functions.ts). Others would show #NAME? there.
FORMULA_FUNCTIONS = frozenset(
    """
    ABS ACOS ACOSH ACOT ACOTH ADDRESS AND ARABIC AREAS ASC ASIN ASINH ATAN ATAN2 ATANH AVEDEV AVERAGE
    AVERAGEA AVERAGEIF AVERAGEIFS BAHTTEXT BASE BESSELI BESSELJ BESSELK BESSELY BETA.DIST BETA.INV BIN2DEC
    BIN2HEX BIN2OCT BINOM.DIST BINOM.DIST.RANGE BINOM.INV BITAND BITLSHIFT BITOR BITRSHIFT BITXOR CEILING
    CEILING.MATH CEILING.PRECISE CHAR CHISQ.DIST CHISQ.DIST.RT CHISQ.INV CHISQ.INV.RT CHISQ.TEST CHOOSE CLEAN
    CODE COLUMN COLUMNS COMBIN COMBINA COMPLEX CONCAT CONCATENATE CONFIDENCE.NORM CONFIDENCE.T CORREL COS COSH
    COT COTH COUNT COUNTA COUNTBLANK COUNTIF COUNTIFS COVARIANCE.P COVARIANCE.S CSC CSCH DATE DATEDIF DATEVALUE
    DAY DAYS DAYS360 DBCS DEC2BIN DEC2HEX DEC2OCT DECIMAL DEGREES DELTA DEVSQ DOLLAR EDATE EOMONTH ERF ERFC
    ERROR.TYPE EVEN EXACT EXP EXPON.DIST F.DIST F.DIST.RT F.INV F.INV.RT F.TEST FACT FACTDOUBLE FALSE FIND
    FINDB FISHER FISHERINV FIXED FLOOR FLOOR.MATH FLOOR.PRECISE FORECAST FORECAST.LINEAR FREQUENCY FV GAMMA
    GAMMA.DIST GAMMA.INV GAMMALN GAMMALN.PRECISE GAUSS GCD GEOMEAN GESTEP GROWTH HARMEAN HEX2BIN HEX2DEC
    HEX2OCT HLOOKUP HOUR HYPGEOM.DIST IF IFERROR IFNA IFS IMABS IMAGINARY IMARGUMENT IMCONJUGATE IMCOS IMCOSH
    IMCOT IMCSC IMCSCH IMDIV IMEXP IMLN IMLOG10 IMLOG2 IMPOWER IMPRODUCT IMREAL IMSEC IMSECH IMSIN IMSINH
    IMSQRT IMSUB IMSUM IMTAN INDEX INT INTERCEPT ISBLANK ISERR ISERROR ISEVEN ISLOGICAL ISNA ISNONTEXT
    ISNUMBER ISO.CEILING ISOWEEKNUM ISREF ISTEXT KURT LARGE LCM LEFT LEFTB LEN LENB LN LOG LOG10 LOGNORM.DIST
    LOGNORM.INV LOWER MATCH MAX MAXIFS MDETERM MEDIAN MID MIDB MIN MINIFS MINUTE MMULT MOD MONTH MROUND
    MULTINOMIAL MUNIT N NA NEGBINOM.DIST NETWORKDAYS NETWORKDAYS.INTL NORM.DIST NORM.INV NORM.S.DIST
    NORM.S.INV NOT NOW NPV NUMBERVALUE OCT2BIN OCT2DEC OCT2HEX ODD OR PHI PI PMT POISSON.DIST POWER PRODUCT
    PROPER PV QUOTIENT RADIANS RAND RANDBETWEEN RANK RANK.EQ REPLACE REPLACEB REPT RIGHT RIGHTB ROMAN ROUND
    ROUNDDOWN ROUNDUP ROW ROWS SEARCH SEARCHB SEC SECH SECOND SERIESSUM SIGN SIN SINH SMALL SQRT SQRTPI
    STANDARDIZE STDEV STDEV.P STDEV.S SUBSTITUTE SUM SUMIF SUMIFS SUMPRODUCT SUMSQ SUMX2MY2 SUMX2PY2 SUMXMY2
    SWITCH T T.DIST T.DIST.2T T.DIST.RT T.INV T.INV.2T TAN TANH TEXT TEXTJOIN TIME TIMEVALUE TODAY TRANSPOSE
    TRIM TRUE TRUNC TYPE UNICHAR UNICODE VAR VAR.P VAR.S VLOOKUP WEEKDAY WEEKNUM WEIBULL.DIST WORKDAY
    WORKDAY.INTL XLOOKUP XOR YEAR YEARFRAC
    """.split()
)

CELLS_SHAPE = (
    'A spreadsheet is JSON: {"filename"?, "sheets": [{"name", "cells": [[cell, ...], ...], "widths"?, '
    '"freeze"?, "merges"?}]}; a cell is null, text, a number, true/false or {"v"?, "f"?, "fmt"?, '
    '"decimals"?, "style"?}.'
)

_STRING = re.compile(r'"(?:[^"]|"")*"')
_FUNCTION = re.compile(r"(?<![\w.$])((?:_xlfn\.)?[A-Za-z_][A-Za-z0-9_.]*)\s*\(")
_SHEET = r"(?:'((?:[^']|'')+)'|([A-Za-z_][\w.]*))!"
_CELL_REF = re.compile(
    rf"(?<![\w.$'])(?:{_SHEET})?\$?([A-Za-z]{{1,3}})\$?(\d+)(?::\$?([A-Za-z]{{1,3}})\$?(\d+))?(?![\w(!])"
)
_COLUMN_RANGE = re.compile(rf"(?<![\w.$'])(?:{_SHEET})?\$?([A-Za-z]{{1,3}}):\$?([A-Za-z]{{1,3}})(?![\w(!])")
_NAME = re.compile(r"(?<![\w.])[A-Za-z_][\w.]*")
_ERROR_LITERAL = re.compile(r"#(?:NULL!|DIV/0!|VALUE!|REF!|NAME\?|NUM!|N/A)")
_A1 = re.compile(r"\$?([A-Za-z]{1,3})\$?(\d+)")


def _column(letters: str) -> int:
    """A -> 0, Z -> 25, AA -> 26."""
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n - 1


def cell_name(row: int, col: int) -> str:
    letters, n = "", col + 1
    while n:
        n, rest = divmod(n - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row + 1}"


def _sheet_name(names: list[str], index: int) -> str:
    name = names[index]
    return f"'{name}'" if re.search(r"[^\w.]", name) or name[:1].isdigit() else name


def check_cells_workbook(sheets: list) -> None:
    names = _check_sheet_names(sheets)
    lookup = {name.lower(): i for i, name in enumerate(names)}
    sizes: list[tuple[int, int]] = []
    formulas: dict[tuple[int, int, int], str] = {}
    for s, sheet in enumerate(sheets):
        where = f'Sheet "{names[s]}"'
        rows = sheet.get("cells")
        if not isinstance(rows, list):
            raise ArtifactError(f'{where} has no "cells": a list of rows, each a list of cells. {CELLS_SHAPE}')
        if len(rows) > SPREADSHEET_MAX_ROWS:
            raise ArtifactError(f"{where} has {len(rows)} rows; at most {SPREADSHEET_MAX_ROWS} per sheet (use more sheets).")
        width = 0
        for r, row in enumerate(rows):
            if row is None:
                continue
            if not isinstance(row, list):
                raise ArtifactError(f"{where}, row {r + 1}: a row is a list of cells (or [] when empty).")
            if len(row) > SPREADSHEET_MAX_COLUMNS:
                raise ArtifactError(f"{where}, row {r + 1} has {len(row)} cells; at most {SPREADSHEET_MAX_COLUMNS}.")
            width = max(width, len(row))
            for c, cell in enumerate(row):
                if formula := _check_cell(f"{where}, {cell_name(r, c)}", cell):
                    formulas[(s, r, c)] = formula
        sizes.append((len(rows), width))
        _check_layout(where, sheet, len(rows), width)
    references = {key: _check_formula(f'{_sheet_name(names, key[0])}!{cell_name(*key[1:])}', f, key[0], lookup, names) for key, f in formulas.items()}
    _check_circular(references, formulas, sizes, names)


def _check_sheet_names(sheets: list) -> list[str]:
    names: list[str] = []
    for s, sheet in enumerate(sheets, 1):
        name = sheet.get("name") if isinstance(sheet, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise ArtifactError(f'Sheet {s}: give it a "name". {CELLS_SHAPE}')
        if len(name) > 31 or _BAD_SHEET_CHARS.search(name) or name.startswith("'") or name.endswith("'"):
            raise ArtifactError(
                f'Sheet {s}: "{name}" can\'t be an Excel sheet name (at most 31 characters, none of [ ] : * ? / \\, '
                "not starting or ending with ')."
            )
        if name.lower() in (n.lower() for n in names):
            raise ArtifactError(f'Two sheets are named "{name}"; each needs its own name.')
        names.append(name)
    return names


def _check_cell(where: str, cell) -> str | None:
    """Checks one cell; returns its formula (without "="), if it has one."""
    if cell is None or isinstance(cell, (bool, int, float)):
        return None
    if isinstance(cell, str):
        if cell.startswith("=") and len(cell) > 1:
            raise ArtifactError(f'{where}: text is always text; write a formula as {{"f": "{cell}"}}.')
        return None
    if not isinstance(cell, dict):
        raise ArtifactError(f"{where}: a cell is null, text, a number, true/false or an object with {', '.join(_CELL_KEYS)}.")
    if unknown := [k for k in cell if k not in _CELL_KEYS]:
        raise ArtifactError(f"{where}: {unknown[0]!r} isn't a cell key; a cell has {', '.join(_CELL_KEYS)}.")
    value = cell.get("v")
    if value is not None and not isinstance(value, (str, bool, int, float)):
        raise ArtifactError(f'{where}: "v" is text, a number, true/false or null.')
    fmt = cell.get("fmt")
    if fmt is not None and (not isinstance(fmt, str) or (fmt not in CELL_FORMATS and not _CURRENCY.fullmatch(fmt))):
        raise ArtifactError(f'{where}: "fmt" {fmt!r} isn\'t one of {", ".join(CELL_FORMATS)} or a currency code (INR, USD...).')
    if fmt == "date" and isinstance(value, str) and not _DATE.fullmatch(value):
        raise ArtifactError(f'{where}: a date is "YYYY-MM-DD".')
    decimals = cell.get("decimals")
    if decimals is not None and (isinstance(decimals, bool) or not isinstance(decimals, int) or not 0 <= decimals <= 10):
        raise ArtifactError(f'{where}: "decimals" is a whole number from 0 to 10.')
    style = cell.get("style")
    if style is not None and style not in CELL_STYLES:
        raise ArtifactError(f'{where}: "style" {style!r} isn\'t one of {", ".join(CELL_STYLES)}.')
    formula = cell.get("f")
    if formula is None:
        if isinstance(value, str) and value.startswith("=") and len(value) > 1:
            raise ArtifactError(f'{where}: text is always text; put a formula in "f".')
        return None
    if not isinstance(formula, str) or not formula.strip().lstrip("=").strip():
        raise ArtifactError(f'{where}: "f" is a formula like "=SUM(B2:B9)".')
    if len(formula) > SPREADSHEET_FORMULA_MAX_CHARS:
        raise ArtifactError(f"{where}: the formula is {len(formula):,} characters; at most {SPREADSHEET_FORMULA_MAX_CHARS:,}.")
    return formula.strip().lstrip("=").strip()


def _check_layout(where: str, sheet: dict, rows: int, columns: int) -> None:
    widths = sheet.get("widths")
    if widths is not None:
        if not isinstance(widths, list) or len(widths) > SPREADSHEET_MAX_COLUMNS:
            raise ArtifactError(f'{where}: "widths" is a list of column widths in characters, at most {SPREADSHEET_MAX_COLUMNS}.')
        for width in widths:
            if width is not None and (isinstance(width, bool) or not isinstance(width, (int, float)) or not 2 <= width <= 100):
                raise ArtifactError(f'{where}: a column width is from 2 to 100 characters (or null for automatic).')
    freeze = sheet.get("freeze")
    if freeze is not None and (isinstance(freeze, bool) or not isinstance(freeze, int) or not 0 <= freeze <= rows):
        raise ArtifactError(f'{where}: "freeze" is how many top rows stay in view, from 0 to its {rows} rows.')
    merges = sheet.get("merges")
    if merges is None:
        return
    if not isinstance(merges, list):
        raise ArtifactError(f'{where}: "merges" is a list of ranges like "A1:D1".')
    taken: list[tuple[int, int, int, int]] = []
    for merge in merges:
        parts = merge.split(":") if isinstance(merge, str) else []
        ends = [_A1.fullmatch(p.strip()) for p in parts]
        if len(parts) != 2 or not all(ends):
            raise ArtifactError(f'{where}: merge {merge!r} isn\'t a range like "A1:D1".')
        (c1, r1), (c2, r2) = ((_column(m.group(1)), int(m.group(2)) - 1) for m in ends)
        box = (min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2))
        if box[0] < 0 or box[2] >= SPREADSHEET_MAX_ROWS or box[3] >= SPREADSHEET_MAX_COLUMNS or box[:2] == box[2:]:
            raise ArtifactError(f"{where}: merge {merge!r} must cover two or more cells of the sheet.")
        if any(box[0] <= t[2] and t[0] <= box[2] and box[1] <= t[3] and t[1] <= box[3] for t in taken):
            raise ArtifactError(f"{where}: merge {merge!r} overlaps another merge.")
        taken.append(box)


def _check_formula(where: str, formula: str, sheet: int, lookup: dict[str, int], names: list[str]):
    """Checks one formula; returns the (sheet, top, left, bottom, right) ranges it reads."""
    if formula.count('"') % 2:
        raise ArtifactError(f'{where}: =({formula}) has an unclosed "text" (write a quote inside text as "").')
    body = _ERROR_LITERAL.sub("0", _STRING.sub('""', formula))
    if "[" in body or "{" in body:
        raise ArtifactError(f"{where}: =({formula}) uses [ ] or {{ }}; only cells, ranges and functions are worked out here.")
    depth = 0
    for ch in body:
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth < 0:
            break
    if depth:
        raise ArtifactError(f"{where}: =({formula}) has unbalanced parentheses.")
    for match in _FUNCTION.finditer(body):
        name = match.group(1).upper().removeprefix("_XLFN.")
        if name not in FORMULA_FUNCTIONS:
            raise ArtifactError(
                f"{where}: {name}() isn't a function the viewer can work out. Use another, such as "
                "SUMIFS/COUNTIFS, INDEX with MATCH, XLOOKUP, SUMPRODUCT or IF."
            )
    body = _FUNCTION.sub("(", body)

    ranges: list[tuple[int, int, int, int, int]] = []

    def target(quoted: str | None, plain: str | None) -> int:
        if quoted is None and plain is None:
            return sheet
        name = (quoted or "").replace("''", "'") if quoted is not None else plain
        if name.lower() not in lookup:
            raise ArtifactError(
                f"{where}: =({formula}) refers to sheet {name!r}, which isn't one of {', '.join(names)}. "
                "Quote a name with spaces or dashes: 'Jan-Mar'!B2."
            )
        return lookup[name.lower()]

    def cells(match: re.Match) -> str:
        s = target(match.group(1), match.group(2))
        c1, r1 = _column(match.group(3)), int(match.group(4)) - 1
        c2, r2 = (_column(match.group(5)), int(match.group(6)) - 1) if match.group(5) else (c1, r1)
        if min(r1, r2) < 0:
            raise ArtifactError(f"{where}: =({formula}) refers to row 0; rows start at 1.")
        ranges.append((s, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)))
        return "0"

    def columns(match: re.Match) -> str:
        s = target(match.group(1), match.group(2))
        c1, c2 = _column(match.group(3)), _column(match.group(4))
        ranges.append((s, 0, min(c1, c2), SPREADSHEET_MAX_ROWS - 1, max(c1, c2)))
        return "0"

    body = _CELL_REF.sub(cells, body)
    body = _COLUMN_RANGE.sub(columns, body)
    for name in _NAME.findall(_STRING.sub("", body)):
        if name.upper() not in ("TRUE", "FALSE"):
            raise ArtifactError(
                f"{where}: =({formula}) uses {name!r}, which isn't a cell, a range or a function: refer to cells "
                "by address (B5, B5:B11, 'Other sheet'!B5)."
            )
    return ranges


def _check_circular(references: dict, formulas: dict, sizes: list[tuple[int, int]], names: list[str]) -> None:
    """No formula may depend on its own result, through any chain of others."""
    by_sheet: dict[int, list[tuple[int, int, int]]] = {}
    for key in formulas:
        by_sheet.setdefault(key[0], []).append(key)
    deps: dict[tuple, list[tuple]] = {}
    for key, ranges in references.items():
        found: list[tuple] = []
        for s, top, left, bottom, right in ranges:
            rows, cols = sizes[s]
            bottom, right = min(bottom, rows - 1), min(right, cols - 1)
            if bottom < top or right < left:
                continue
            if (bottom - top + 1) * (right - left + 1) <= len(by_sheet.get(s, ())):
                found += [(s, r, c) for r in range(top, bottom + 1) for c in range(left, right + 1) if (s, r, c) in formulas]
            else:
                found += [k for k in by_sheet.get(s, ()) if top <= k[1] <= bottom and left <= k[2] <= right]
        deps[key] = found

    state: dict[tuple, int] = {}  # 1 on the path, 2 done
    for start in formulas:
        if start in state:
            continue
        path = [(start, iter(deps[start]))]
        state[start] = 1
        while path:
            node, rest = path[-1]
            dep = next(rest, None)
            if dep is None:
                state[node] = 2
                path.pop()
            elif state.get(dep) == 1:
                chain = [k for k, _ in path[[k for k, _ in path].index(dep):]] + [dep]
                shown = " -> ".join(f"{_sheet_name(names, s)}!{cell_name(r, c)}" for s, r, c in chain)
                raise ArtifactError(f"A circular reference: {shown}. A formula can't depend on its own result.")
            elif dep not in state:
                state[dep] = 1
                path.append((dep, iter(deps[dep])))
