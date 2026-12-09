"""The parse check of pages and components (services/code_check.py): what
doesn't parse is named by file, line and column, with the code around it."""
from services.code_check import code_problems

PAGE = "<!doctype html>\n<html><body>\n<h1>Hi</h1>\n<script>\nconst a = 1;\nconsole.log(`${a}`);\n</script>\n</body></html>"


def test_valid_code_and_other_types_have_no_problems():
    assert code_problems("html", PAGE) == []
    assert code_problems("react", "export default function App() {\n  return <div className='a'>{1 + 1}</div>;\n}") == []
    # Modern syntax: optional chaining, ?? , classes with private fields, async, regex with flags.
    modern = "<script type='module'>\nclass A { #x = 1; get x() { return this.#x ?? 0 } }\nconst r = /a\\/b/gi;\n" \
        "await Promise.resolve(new A()?.x);\n</script>"
    assert code_problems("html", modern) == []
    # Documents and workbooks aren't code.
    assert code_problems("markdown", "```js\nconst = ;\n```") == []
    assert code_problems("spreadsheet", "{") == []


def test_an_unclosed_template_is_named_with_the_line_before_it():
    """The thread that went wrong: a function's template literal left open
    (`...</div>}` without its closing backtick). Where the parser stops can
    be after the cause, so the problem shows the line before it too and says
    what usually causes that."""
    page = (
        "<script>\n"
        "function a(){return `<p>${1}</p>`}\n"
        "function b(){return `<div>${2}</div>}\n"  # the closing ` is missing
        "function c(){let x=1;return `${x}<span>${x?'y':'n'}</span>`}\n"
        "</script>"
    )
    [problem] = code_problems("html", page)
    assert problem.startswith("index.html line 3, column 21:")  # the template left open
    assert "template literal (`)" in problem
    assert "2| function a(){return `<p>${1}</p>`}" in problem and "3| function b(){return `<div>${2}</div>}" in problem


def test_a_missing_bracket_is_named():
    [problem] = code_problems("html", "<script>\nfunction f() {\n  if (x) {\n    go();\n}\n</script>")
    assert problem.startswith("index.html line ") and "missing" in problem


def test_only_scripts_that_run_are_checked():
    skipped = (
        "<script type='importmap'>{\"imports\": {}}</script>\n"
        "<script type='application/json'>{not: json}</script>\n"
        "<script type='text/template'><div>{{ x }</div></script>\n"
        "<script type='x-shader/x-fragment'>void main() { gl_FragColor = vec4(1); }</script>\n"
        "<script src='app.js'></script>\n"
        "<!-- <script>this is ( commented out</script> -->\n"
    )
    assert code_problems("html", skipped) == []
    # JSX in a Babel script is JavaScript the page runs.
    assert code_problems("html", "<script type='text/babel'>\nconst A = () => <b>x</b>;\n</script>") == []
    [problem] = code_problems("html", "<SCRIPT TYPE=\"text/javascript\">\nlet = ;\n</SCRIPT>")
    assert problem.startswith("index.html line 2, column ")


def test_columns_count_characters_not_bytes():
    # Non-ASCII text before the error on its line: the column is in characters
    # (the "=" of "let = ;"), as the agent reads it -- in UTF-8 bytes it would be 36.
    [problem] = code_problems("html", "<script>\nconst s = 'héllo wörld ✓'; let = ;\n</script>")
    assert problem.startswith("index.html line 2, column 32:")


def test_each_file_of_a_page_or_component_is_checked():
    files = {
        "app.js": "function ok() { return 1 }\nfunction broken( {\n",
        "styles.css": "body { color: red",  # not parsed: CSS isn't checked
        "logo.svg": "<svg",
    }
    [problem] = code_problems("html", "<script src='app.js'></script>", files)
    assert problem.startswith("app.js line 2, column ")
    component = {
        "components/Header.tsx": "type P = { title: string };\nexport default function Header({ title }: P) "
        "{ return <h1>{title}</h1> }",
        "util.ts": "export const n: number = ;",
        "plans.json": '{"a": 1,}',
    }
    problems = code_problems("react", "import Header from './components/Header';\nexport default () => <Header/>;",
                             component)
    assert [p.split(" line ")[0] for p in problems] == ["plans.json", "util.ts"]
    assert "isn't valid JSON" in problems[0]


def test_a_long_minified_line_shows_only_the_part_around_the_error():
    line = "var a=1;" * 2000 + "var = ;" + "var b=2;" * 2000
    [problem] = code_problems("html", f"<script>\n{line}\n</script>")
    assert problem.startswith("index.html line 2, column 16001:")  # where "var = ;" starts
    assert "[columns " in problem and "of 32,007]" in problem and len(problem) < 1200
