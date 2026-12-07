"""The native visual formats' data: names, summaries and specs (pure, no LangChain).

The model writes a small JSON spec in a ```visual block and the frontend draws
it (abyss_frontend/src/components/visuals, validated by src/lib/visuals/schemas.ts
-- keep both in sync with the specs here). Used by the parent prompt (the
catalog) and by abyss_agents/visual_formats.py (the tool and middleware).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

#: The fence the frontend renders natively.
VISUAL_LANGUAGE = "visual"

_ICONS = (
    "brain, database, server, cloud, code, chart, shield, lock, users, user, book, "
    "lightbulb, target, rocket, settings, search, globe, zap, layers, cpu, file, "
    "message, clock, money, check, alert, heart, star, flag, tool, leaf, home"
)


@dataclass(frozen=True)
class VisualFormat:
    name: str
    summary: str
    spec: str


_FORMATS: tuple[VisualFormat, ...] = (
    VisualFormat(
        "flowchart",
        "a process with steps, decisions and branches",
        '{"format":"flowchart","title","direction":"TB|LR"?,'
        '"nodes":[{"id","label","kind":"start|end|process|decision|io|subprocess","detail"?}],'
        '"edges":[{"from","to","label"?}]}\n'
        "- 4-20 nodes: exactly one start, at least one end. Every decision has 2+ outgoing "
        'edges, each labelled ("Yes"/"No" or the condition). Loops are allowed.\n'
        '- "direction" TB (default) for long processes, LR for short wide ones.',
    ),
    VisualFormat(
        "diagram",
        "how concepts, parts or systems relate",
        '{"format":"diagram","title","nodes":[{"id","label","detail"?,"group"?,"icon"?}],'
        '"edges":[{"from","to","label"?,"dashed"?:true}],"groups"?:[{"id","label"}]}\n'
        "- 3-20 nodes. Label edges with the relationship (\"uses\", \"feeds\"). "
        'Use "groups" to cluster related nodes; dashed edges for optional or indirect links.',
    ),
    VisualFormat(
        "blueprint",
        "the technical structure of a system or product",
        '{"format":"blueprint","title","components":[{"id","label","role"?,"detail"?,'
        '"inputs"?:[...],"outputs"?:[...],"group"?}],"links":[{"from","to","label"?}],'
        '"groups"?:[{"id","label"}],"legend"?:[{"label","text"}],"notes"?:[...]}\n'
        "- 4-14 components, each with its role and its main inputs/outputs (2-4 words "
        'each). Links carry what flows ("tokens", "HTTP"). Notes: key constraints or '
        "specifications.",
    ),
    VisualFormat(
        "tree",
        "a hierarchy: a topic and its branches",
        '{"format":"tree","title","root":{"label","detail"?,"children"?:[{...same shape}]}}\n'
        "- Up to 4 levels and about 40 nodes. Siblings are parallel ideas of the same "
        "kind; order them logically.",
    ),
    VisualFormat(
        "timeline",
        "events in time order",
        '{"format":"timeline","title","events":[{"date","title","detail"?,'
        '"milestone"?:true,"era"?}]}\n'
        '- 3-20 events in chronological order; "date" as written for people ("1956", '
        '"Mar 2023"). "era" groups consecutive events under one heading; mark turning '
        'points as "milestone".',
    ),
    VisualFormat(
        "roadmap",
        "a path of stages, milestones and projects",
        '{"format":"roadmap","title","stages":[{"label","duration"?,"summary"?,'
        '"items":[{"id"?,"title","detail"?,"kind":"topic|milestone|project",'
        '"requires"?:[item ids]}]}]}\n'
        "- 3-6 stages in order (e.g. beginner to expert), 3-8 items each. End each stage "
        'with a milestone or project; "requires" names prerequisite item ids.',
    ),
    VisualFormat(
        "cycle",
        "a repeating loop of stages",
        '{"format":"cycle","title","center"?,"stages":[{"label","detail"?,"icon"?}]}\n'
        '- 3-8 stages in order; the last leads back to the first. "center" names the loop.',
    ),
    VisualFormat(
        "layers",
        "a stack of layers, each built on the one below",
        '{"format":"layers","title","layers":[{"label","role"?,"items"?:[...],"tech"?:[...]}],'
        '"flows"?:[{"from","to","label"}]}\n'
        '- 3-7 layers, top (closest to the user or output) first. "flows" connect layer '
        'labels and say what passes between them.',
    ),
    VisualFormat(
        "iceberg",
        "what is visible vs what lies beneath",
        '{"format":"iceberg","title","levels":[{"label","items":[{"label","detail"?}]}]}\n'
        "- 3-5 levels: the first is above the water (what most people see), each next one "
        "deeper and less known. 2-5 items per level.",
    ),
    VisualFormat(
        "decision-matrix",
        "options scored against weighted criteria",
        '{"format":"decision-matrix","title","criteria":[{"name","weight":1-5}],'
        '"options":[{"name","summary"?,"scores":[1-10 per criterion, same order],'
        '"pros"?:[...],"cons"?:[...]}],"recommendation"?}\n'
        "- 2-6 options, 3-8 criteria. Scores must follow from facts you state or were "
        "given; the totals are computed for you. \"recommendation\": one sentence.",
    ),
    VisualFormat(
        "canvas",
        "a one-page overview split into named sections",
        '{"format":"canvas","title","center":{"label","detail"?},'
        '"sections":[{"label","icon"?,"items":[...]}]}\n'
        "- 4-9 sections around the central idea (e.g. goals, components, challenges, "
        "outcomes), 2-5 short items each.",
    ),
    VisualFormat(
        "infographic",
        "key facts, numbers and takeaways at a glance",
        '{"format":"infographic","title","subtitle"?,"stats"?:[{"value","label"}],'
        '"sections":[{"title","icon"?,"text"?,"points"?:[...],'
        '"chart"?:{"type":"bar|pie","data":[{"label","value"}]}}],"takeaways"?:[...]}\n'
        "- 3-6 sections; 2-4 stats. Numbers only from the user, tools or well-established "
        "facts -- otherwise leave stats and charts out.",
    ),
    VisualFormat(
        "handwritten",
        "study notes on a notebook page",
        '{"format":"handwritten","title","sections":[{"heading","notes"?:[...],'
        '"definitions"?:[{"term","meaning"}],"highlights"?:[...],"formula"?}],'
        '"summary"?:[...]}\n'
        "- 3-6 sections in plain language. Highlights are the must-remember points; "
        "summary is 2-4 recap lines.",
    ),
    VisualFormat(
        "sketchnotes",
        "visual notes: a central idea with clusters around it",
        '{"format":"sketchnotes","title","center","clusters":[{"title","icon"?,'
        '"points":[...]}]}\n'
        "- 4-8 clusters, 2-4 points each, at most 8 words per point.",
    ),
    VisualFormat(
        "exploded-view",
        "an object pulled apart into its parts",
        '{"format":"exploded-view","title","object","parts":[{"name","detail"?,'
        '"shape":"cover|panel|board|box|cylinder|disc|ring|screen"}]}\n'
        '- 3-10 parts in assembly order, outermost first. "shape" is the closest simple '
        "form; detail says what the part does.",
    ),
    VisualFormat(
        "plot",
        "graphs of functions, curves and data on axes",
        '{"format":"plot","title","x"?:[min,max],"y"?:[min,max],"xLabel"?,"yLabel"?,'
        '"xLog"?,"yLog"?,"equal"?,"params"?:[PARAM],'
        '"functions"?:[{"y":"formula in x","label"?,"x"?:[min,max],"dashed"?}],'
        '"parametric"?:[{"x":"formula in t","y":"formula in t","t":[min,max],"label"?}],'
        '"polar"?:[{"r":"formula in t","t":[min,max],"label"?}],'
        '"areas"?:[{"y","y2"?,"x":[a,b],"label"?}],'
        '"data"?:[{"label"?,"points":[[x,y],...],"line"?}],'
        '"points"?:[{"at":[x,y],"label"?,"open"?}],"segments"?:[{"from":[x,y],"to":[x,y],'
        '"label"?,"dashed"?,"arrow"?}],"vlines"?:[{"x","label"?}],"hlines"?:[{"y","label"?}],'
        '"notes"?:[{"at":[x,y],"text"}]}\n'
        "- FORMULAS. Up to 8 functions; mark roots, extrema, intercepts and asymptotes "
        '(points, vlines, hlines). "areas" shade integrals or regions between curves. '
        '"data" plots measured points. Set x (and y if it helps) to the interesting window.\n'
        "- PARAMS make it interactive: a slider per parameter (e.g. a, k, omega in "
        '"a*sin(k*x)"); "animate":true adds a play button.',
    ),
    VisualFormat(
        "geometry",
        "geometric figures, vectors, free-body diagrams, transformations",
        '{"format":"geometry","title","x"?:[min,max],"y"?:[min,max],"grid"?,"axes"?,'
        '"params"?:[PARAM],"points"?:[{"id","at":[x,y],"label"?,"hidden"?}],'
        '"segments"?:[{"from":P,"to":P,"label"?,"dashed"?}],'
        '"vectors"?:[{"from":P,"to"?:P,"d"?:[dx,dy],"label"?}],'
        '"circles"?:[{"center":P,"r","label"?}],"polygons"?:[{"points":[P,...],"label"?,"shade"?:true}],'
        '"angles"?:[{"vertex":P,"from":P,"to":P,"label"?,"right"?:true}],'
        '"boxes"?:[{"at":[x,y],"w","h","angle"?,"label"?}],"notes"?:[{"at":[x,y],"text"}],'
        '"functions"?:[{"y":"formula in x","x"?:[min,max],"label"?,"dashed"?}],'
        '"parametric"?:[{"x":"formula in t","y":"formula in t","t":[min,max],"label"?}],'
        '"transform"?:{"matrix":[[a,b],[c,d]],"label"?}}\n'
        "- Curves (a cable, a trajectory, an arc) go in functions or parametric.\n"
        "- P is a point id or [x,y]; coordinates may be FORMULAS over params. Units are "
        "equal on both axes. Label sides with their lengths. Mark every angle with "
        '"angles" (an arc at its vertex, labelled) -- never with notes.\n'
        '- Forces: a box for the body (on a surface: centre h/2 above it along the '
        'normal, "angle" = the slope) and "vectors" from its centre (label "mg", "N", '
        '"F"). "transform" adds a before/after toggle (linear maps).',
    ),
    VisualFormat(
        "vector-field",
        "a 2D vector field: flows, forces, slope fields",
        '{"format":"vector-field","title","fx":"formula in x,y","fy":"formula in x,y",'
        '"x"?:[min,max],"y"?:[min,max],"density"?:6-24,"params"?:[PARAM],'
        '"markers"?:[{"at":[x,y],"label"?,"sign"?:"+|-"}],"xLabel"?,"yLabel"?}\n'
        "- FORMULAS. Arrows show direction, colour the strength. Slope field of y'=f(x,y): "
        '"fx":"1","fy":"f". Markers for charges, sources, sinks or equilibria.',
    ),
    VisualFormat(
        "number-line",
        "values, inequalities and intervals on a number line",
        '{"format":"number-line","title","min","max","step"?,'
        '"points"?:[{"at","label"?,"open"?}],"intervals"?:[{"from":number|"-inf",'
        '"to":number|"inf","fromOpen"?,"toOpen"?,"label"?}]}\n'
        '- Open circles for strict bounds ("<", ">"), filled for "<=" and ">=". One '
        "interval per part of a solution set.",
    ),
    VisualFormat(
        "venn",
        "overlapping sets",
        '{"format":"venn","title","sets":[{"id","label"}],"regions"?:[{"in":[set ids],'
        '"label"?,"value"?}],"universe"?}\n'
        '- 2-3 sets. A region is the sets it lies in (and no others): ["a","b"] = the '
        'overlap only; [] = outside all sets. "value" for counts or probabilities.',
    ),
    VisualFormat(
        "molecule",
        "chemical structures drawn from SMILES",
        '{"format":"molecule","title","molecules":[{"smiles","name"?,"caption"?}]}\n'
        "- 1-6 molecules, each a valid SMILES string (e.g. ethanol CCO, benzene "
        "c1ccccc1). Use several to show a reaction's reactants and products or isomers.",
    ),
    VisualFormat(
        "periodic-table",
        "the periodic table: elements, groups, trends",
        '{"format":"periodic-table","title","highlight"?:[symbols],"values"?:{"symbol":number},'
        '"valueLabel"?,"focus"?:"symbol","configuration"?,"legend"?}\n'
        '- "highlight" a set of elements (and say what they share in "legend"); "values" '
        "shades a trend (electronegativity, radius) for the elements given; \"focus\" one "
        'element with its electron "configuration".',
    ),
    VisualFormat(
        "energy-levels",
        "orbital box diagrams and energy level diagrams",
        '{"format":"energy-levels","title","orbitals"?:[{"label":"1s","boxes":1-7,'
        '"electrons"}],"levels"?:[{"id","label","energy"}],'
        '"transitions"?:[{"from":id,"to":id,"label"?}],"energyLabel"?}\n'
        '- "orbitals" for electron configurations, lowest energy first (boxes: s 1, p 3, '
        'd 5, f 7; filled by Hund\'s rule). "levels" with real energies for spectra and '
        "transitions (absorption/emission).",
    ),
    VisualFormat(
        "circuit",
        "an electric circuit schematic",
        '{"format":"circuit","title","loop":[PART | {"parallel":[[PART,...],[PART,...]]}]}\n'
        'PART = {"kind":"battery|cell|ac|resistor|capacitor|inductor|lamp|switch|'
        'switch-closed|diode|led|ammeter|voltmeter|fuse|motor|wire","label"?,"value"?}\n'
        "- The loop's parts in order, source first. A parallel group holds 2-4 branches "
        '(each a list of parts in series). Values with units ("10 Ω", "9 V").',
    ),
    VisualFormat(
        "steps",
        "a step-by-step derivation, proof, solution or algorithm trace",
        '{"format":"steps","title","steps":[{"title"?,"text"?,"math"?,"array"?:[values],'
        '"highlight"?:[indices],"pointers"?:{"name":index}}]}\n'
        '- 3-20 steps, one idea each. "math": one LaTeX equation (no $); "text" may hold '
        "inline $...$ math. Algorithm traces: the array's state each step, the cells "
        'being compared or swapped in "highlight", and "pointers" like {"i":0,"j":3}.',
    ),
    VisualFormat(
        "image",
        "real photos, illustrations, posters or stills found by search_images",
        '{"format":"image","title"?,"src","page","alt","caption"?,"author","license"} or, '
        'for 2-30 images, {"format":"image","title"?,"layout"?:"row|hero|gallery|list","images":'
        '[{"src","page","alt","caption"?,"name"?,"text"?,"author","license"}]}\n'
        "- Only from the search_images tool: copy src, page, author, license (and source) "
        "exactly as it returned them; show only images whose title shows they are of the "
        "subject. Never invent or guess an image URL. Put each image in the "
        "section it illustrates -- except several items with one picture each, which "
        'share one "list" block.\n'
        "- Layout follows the count: 2-3 sit side by side, 4-8 scroll in a row, 9+ make a "
        'gallery. Set "layout" only to change that: "hero" (one large picture and two '
        'beside it, the rest behind "+N") to open with one subject\'s look; "gallery" when '
        'the pictures are the answer (the user asked for images); "list" when each '
        'picture is a different item described in a line -- give each its "name" and '
        '"text" (then no separate list of those items in the prose).',
    ),
    VisualFormat(
        "spreadsheet",
        "data to download as an Excel workbook (tabs) or CSV, previewed in the chat",
        '{"format":"spreadsheet","title","filename"?,"sheets":[{"name","columns":'
        '[{"label","type":"text|number|integer|currency|percent|date|url"?,"currency"?:"INR|USD|..."}],'
        '"rows":[[cells in column order]]}]}\n'
        "- Only when the user asks for CSV, or the answer is a real dataset to sort, filter or "
        "reuse (about 10+ rows, or many columns). An Excel workbook or spreadsheet file the user "
        "asked for is a spreadsheet artifact (write_artifact) instead. Small tables stay "
        "Markdown tables (they can already be downloaded).\n"
        "- One request, one block: related tables are its sheets (tabs) -- e.g. one per "
        "location, or a Summary plus details -- never several spreadsheet blocks for one "
        "request.\n"
        "- Each row is an array in column order, as long as the columns. Numbers as plain "
        "numbers (1200000, 12.5: no units, commas or symbols); percent as the number (12.5 = "
        "12.5%); dates as YYYY-MM-DD; links as full URLs; null when empty.\n"
        "- At most 500 rows per sheet and 10 sheets; sheet names short (31 characters max). "
        "Every row comes from tools, the user or well-established knowledge -- never invented.\n"
        "- In the text, say in a sentence or two what the workbook holds; don't repeat its rows.",
    ),
)

#: Shared notes the specs refer to by name (appended to the specs that use them).
_SHARED = {
    "PARAM": (
        'PARAM = {"name","label"?,"min","max","value"?,"step"?,"animate"?:true}: a '
        "slider; formulas use it by name."
    ),
    "FORMULAS": (
        "FORMULAS are plain text, not LaTeX: + - * / ^, sin cos tan asin acos atan "
        "sinh cosh tanh sqrt abs exp ln log10 log2 floor min max, pi e, and implicit "
        'multiplication ("2x", "3sin(x)").'
    ),
}

FORMATS: dict[str, VisualFormat] = {f.name: f for f in _FORMATS}

_COMMON = (
    "Put the JSON below in a ```" + VISUAL_LANGUAGE + " block where it helps the "
    "answer; add another visual when it shows something different (valid JSON: "
    "double quotes, no comments). Fields "
    "marked ? are optional. Labels at most ~6 words, details at most ~20. Facts follow "
    "the usual rules: only from tools, the user or well-established knowledge. "
    f"Icons, where allowed, are one of: {_ICONS}."
)


# Guides for blocks that aren't visual formats, fetched the same way, so the
# parent prompt says only when to use them (abyss_agents/prompts.py _VISUALS).
# Not formats: never a /command, never a visual block's "format".
GUIDES: dict[str, str] = {
    "abyss-ui": (
        "The ```abyss-ui block: JSON {\"version\":1,\"components\":[...]}. Every component "
        'needs a "type": metric_cards {"items":[{"label","value","format"?}]}; table '
        '{"columns","rows"}; bar_chart / line_chart / area_chart '
        '{"x":[...],"series":[{"name","data"}]}; scatter_chart '
        '{"series":[{"name","points":[[x,y],...]}],"xLabel"?,"yLabel"?,"trend"?:true}; '
        'histogram {"values":[...],"bins"?}; box_plot {"groups":[{"name","values"}]}; '
        'pie_chart {"items":[{"label","value"}]}; progress {"items":[{"label","value","max"}]}; '
        'timeline {"items":[{"date","title","detail"?}]}; comparison '
        '{"items":[{"title","points"}]}; callout {"tone":"info|warning|success","text"}; '
        'calculator {"inputs":[{"id","label","default","min"?,"max"?,'
        '"options"?:[{"label","value"}]}],"outputs":[{"id"?,"label","formula"}]}. Any '
        'component may have a "title"; "format" is number, currency (with '
        '"currency":"USD") or percent. Formulas may use numbers, input and earlier '
        "output ids, + - * / ^ ( ), comparisons, if(cond, a, b), min, max, round, abs, "
        "sqrt and pow."
    ),
    "live-preview": (
        "A live preview: ONE runnable file -- an ```html page (inline CSS/JS) or a "
        "```jsx React component with `export default` (Tailwind works). Libraries, "
        "served offline: three (+ addons), gsap (+ plugins), chart.js, d3, lucide, AOS, "
        "anime.js, Lenis, Swiper; in jsx also react, framer-motion, lucide-react. Use "
        "these (CDN URLs or imports work), nothing else external: no network, remote "
        "fonts or images. Shown in a ~700px chat column: responsive, no fixed pixel "
        "widths. Leave the page background transparent (it sits on the chat, in light "
        "or dark theme) and set colours for both with prefers-color-scheme. Multi-page: "
        "#/page links or location.hash, never location = URL."
    ),
}
# How to build an artifact well (abyss_agents/artifacts.py): one guide for every
# agent, fetched before writing or changing one, with the live-preview rules
# pages and components run under.
GUIDES["artifact"] = (
    "Building an artifact. For artifacts this guide comes before your role's own "
    "style preferences; what the user asked for comes first of all.\n"
    "- Plan first: who it is for, what it must let them do, its sections or "
    "screens. Build all of it -- working, not a mockup or placeholder.\n"
    "- Pages and components: define colours, spacing and radii once as CSS "
    "variables (or one Tailwind palette) with light and dark values, and use only "
    "those; a clear type hierarchy (one or two families, a few sizes, contrasting "
    "weights); one consistent spacing scale. Every button, link, tab, toggle and "
    "form does what it says; realistic content (never lorem ipsum unless asked); "
    "empty, loading and error states where they can happen. Responsive from 375px "
    "phones to wide desktops, no horizontal scrolling; semantic HTML, visible "
    "focus, 4.5:1 text contrast, labelled controls, prefers-reduced-motion "
    "respected. Draw icons and illustrations with inline SVG. What a page keeps "
    "in localStorage is saved for its user between visits and kept through your "
    "later versions (up to 1 MB): use it for what they enter or choose (lists, "
    "settings, progress), with a sensible start when it's empty and a way to "
    "reset; sessionStorage lasts one visit.\n"
    "- Documents: a title, then headings that state each section's point; short "
    "paragraphs, lists for steps, tables to compare; facts only from the "
    "conversation and tools.\n"
    "- Spreadsheets (an Excel workbook, saved as a real .xlsx whose formulas "
    "stay live): the content is JSON "
    '{"filename"?,"sheets":[{"name","cells":[[cell,...],...],"widths"?:[characters],'
    '"freeze"?:rows,"merges"?:["A1:D1"]}]}: rows top to bottom, cells A, B, C... '
    "left to right, [] for an empty row. A cell is null, text, a number, "
    'true/false or {"v"?:value,"f"?:"=SUM(B5:B11)","fmt"?,"decimals"?,"style"?}; '
    "fmt is a currency code (INR, USD...), number, integer, percent (a fraction: "
    "0.25 shows 25%) or date (YYYY-MM-DD); style is title, note, header, input, "
    "total or bold. Lay a sheet out as a model built by hand: a title row, a "
    "note row saying how to use it, a header row, the rows, a total row. Every "
    "figure worked out from others (totals, shares, averages, differences, "
    "links to other sheets as 'Sheet name'!B5) is a formula, never a typed "
    "result, so it recalculates when the user changes the figures they enter, "
    "which are numbers styled input. Text is always text; only f is a formula. "
    "Common Excel functions work (SUM, AVERAGE, MIN, MAX, ROUND, IF, IFERROR, "
    "COUNTIFS, SUMIFS, VLOOKUP, INDEX/MATCH, XLOOKUP, PMT, DATE, TEXT and "
    "more); not names, tables, {arrays} or other files. At most 10 sheets, 50 "
    "columns and 500 rows a sheet; related tables are sheets of one workbook. "
    "Figures come from tools, the user or well-established knowledge; where "
    "the user will enter their own, fill in realistic sample figures and say "
    "in the note row that they are samples to replace. Write it whole (never "
    "append), indented, one row per line, so later edits change only their rows.\n"
    "- Check it as you write it, so it is right when saved: valid syntax and "
    "closed tags, every function and variable defined before use, ids and "
    "selectors that match, no imports or files beyond those allowed below. "
    "Don't read it back afterwards to check it: it is in your own message.\n"
    "- Write code as a person would read it: indented, one statement, rule or "
    "element per line, never minified or crammed onto a few long lines.\n"
    "- Later changes: edit_artifact with exact replacements of only what must "
    "change, keeping the existing design; replace it whole only for a redesign. "
    "A long page: write its first part, then add the rest with mode append.\n"
    "- Several files, for a large page or component (a small one stays one "
    "file): write its entry first (index.html for a page, App.jsx for a "
    "component; path left out), then each other file with write_artifact mode "
    "replace and its path; read and edit a file by its path. A page links its "
    'files: <link rel="stylesheet" href="styles.css">, <script src="app.js">, '
    '<img src="logo.svg"> (its scripts share globals; no imports between '
    'them). A component imports them: import Header from "./components/Header", '
    'import "./styles.css", import plans from "./plans.json".\n\n'
    + GUIDES["live-preview"]
)
_GUIDE_ALIASES = {"html": "live-preview", "jsx": "live-preview"}


def spec_for(name: str) -> str | None:
    key = name.strip().lstrip("/").lower()
    if guide := GUIDES.get(_GUIDE_ALIASES.get(key, key)):
        return guide
    fmt = FORMATS.get(key)
    if not fmt:
        return None
    shared = "".join(f"\n{text}" for key, text in _SHARED.items() if key in fmt.spec)
    return f"Visual format `{fmt.name}`. {_COMMON}\n{fmt.spec}{shared}"


def catalog() -> str:
    """The one-line list for the parent prompt."""
    return ", ".join(f.name for f in _FORMATS)


# One or more `/<format>` commands at the start of a message, e.g.
# "/timeline /flowchart How did X evolve?". Capped so the specs added to the
# prompt stay a reasonable size.
MAX_REQUESTED_FORMATS = 3
_COMMAND = re.compile(r"\s*/([a-z][a-z-]*)\b")


def requested_formats(text: str) -> list[str]:
    """The formats a message asks for with leading `/<format>` commands, in
    order: known formats only, no repeats, at most MAX_REQUESTED_FORMATS.
    Reading stops at the first word that isn't a known command."""
    text = text or ""
    found: list[str] = []
    pos = 0
    while (match := _COMMAND.match(text, pos)) and match.group(1) in FORMATS:
        if match.group(1) not in found:
            found.append(match.group(1))
        pos = match.end()
    return found[:MAX_REQUESTED_FORMATS]


def requested_format(text: str) -> str | None:
    """The first format a message asks for with a leading `/<format>`, if any."""
    formats = requested_formats(text)
    return formats[0] if formats else None
