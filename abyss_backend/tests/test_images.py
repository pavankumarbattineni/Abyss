"""search_images: Wikimedia Commons results -> the `image` visual's fields."""
import asyncio
import json
import re

import httpx

import utils.http_client as shared_http
import pytest

from abyss_agents import images
from abyss_agents.images import _clean_url, parse_results, search_images



@pytest.fixture(autouse=True)
def _fresh_cache():
    images._cache.clear()
    yield
    images._cache.clear()

PAYLOAD = {
    "query": {
        "pages": [
            {
                "index": 2,
                "title": "File:Schema mitochondrion basic.svg",
                "imageinfo": [{
                    "mime": "image/svg+xml",
                    "thumburl": "https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1a/x.svg/960px-x.svg.png?utm_source=commons",
                    "thumbwidth": 800, "thumbheight": 527,
                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Schema_mitochondrion_basic.svg",
                    "extmetadata": {
                        "Artist": {"value": '<a href="//commons.wikimedia.org/wiki/User:X">Kelvin &amp; Co</a>'},
                        "LicenseShortName": {"value": "CC BY-SA 4.0"},
                        "ImageDescription": {"value": "<p>Basic   diagram</p>"},
                    },
                }],
            },
            {
                "index": 1,
                "title": "File:Mitochondria TEM.jpg",
                "imageinfo": [{
                    "mime": "image/jpeg",
                    "url": "https://upload.wikimedia.org/wikipedia/commons/0/0c/M.jpg",
                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:M.jpg",
                    "extmetadata": {},
                }],
            },
            {"index": 3, "title": "File:Talk.ogg", "imageinfo": [{"mime": "audio/ogg", "url": "https://upload.wikimedia.org/a.ogg"}]},
            {"index": 4, "title": "File:Evil.png", "imageinfo": [{"mime": "image/png", "url": "https://evil.example.com/a.png"}]},
        ]
    }
}


def test_results_are_ordered_cleaned_and_credited():
    results = parse_results(PAYLOAD)
    assert [r["title"] for r in results] == ["Mitochondria TEM", "Schema mitochondrion basic"]
    first, second = results
    assert first["src"] == "https://upload.wikimedia.org/wikipedia/commons/0/0c/M.jpg"
    assert first["author"] == "Unknown author" and first["license"] == "See file page"
    assert second["src"].startswith("https://thumb.wikimedia.org/") and "utm_" not in second["src"]
    assert second["author"] == "Kelvin & Co" and second["license"] == "CC BY-SA 4.0"
    assert second["description"] == "Basic diagram" and second["width"] == 800


def test_only_wikimedia_https_hosts_pass():
    assert _clean_url("http://upload.wikimedia.org/a.png") is None
    assert _clean_url("https://upload.wikimedia.org.evil.com/a.png") is None
    assert _clean_url("https://commons.wikimedia.org/a.png") is None
    assert _clean_url("https://upload.wikimedia.org/a.png?x=1#f") == "https://upload.wikimedia.org/a.png"


def _run(monkeypatch, handler, **args):
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(shared_http, "_client", shared_http.new_client(transport))
    args.setdefault("queries", [{"query": "mitochondrion", "sources": ["commons"]}])
    return asyncio.run(search_images.ainvoke(args))


def test_tool_sends_only_the_keywords_and_returns_json(monkeypatch):
    seen = {}

    def handler(request):
        seen["params"] = dict(request.url.params)
        seen["agent"] = request.headers["user-agent"]
        return httpx.Response(200, json=PAYLOAD)

    out = json.loads(_run(monkeypatch, handler, limit=50))
    assert len(out) == 2
    assert seen["params"]["gsrsearch"].startswith("mitochondrion ")
    assert seen["params"]["gsrlimit"] == "20"  # 2 x the search depth (12), capped at 20, then filtered
    assert "@" not in seen["agent"]


def test_tool_failures_and_empty_results_are_plain_messages(monkeypatch):
    assert "unavailable" in _run(monkeypatch, lambda r: httpx.Response(503))
    assert "No images found" in _run(monkeypatch, lambda r: httpx.Response(200, json={}))
    assert "keywords" in asyncio.run(search_images.ainvoke({"queries": ["   "]}))


def test_several_queries_run_together_and_come_back_grouped(monkeypatch):
    seen = []

    def handler(request):
        q = dict(request.url.params)["gsrsearch"]
        seen.append(q)
        return httpx.Response(200, json=PAYLOAD if q.startswith("mitochondrion") else {})

    out = json.loads(_run(monkeypatch, handler, queries=[{"query": q, "sources": ["commons"]} for q in ("mitochondrion", "kidney", "mitochondrion", "")]))
    assert list(out) == ["mitochondrion", "kidney"] and len(seen) == 2  # no repeats, no blanks
    assert len(out["mitochondrion"]) == 2 and "no images found" in out["kidney"]


def test_a_repeated_search_is_served_from_the_cache(monkeypatch):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=PAYLOAD)

    _run(monkeypatch, handler)
    _run(monkeypatch, handler)
    assert len(calls) == 1


def test_the_user_agent_follows_wikimedias_policy():
    # name/version (contact) library -- the contact is the app's public repository.
    assert re.match(r"^\S+/\S+ \(https://\S+\) python-httpx$", images.USER_AGENT)


def test_only_results_about_the_subject_are_kept_best_first():
    from abyss_agents.images import relevant

    results = [
        {"title": "Sunset over a lake", "description": "Generic landscape"},
        {"title": "Daniel Radcliffe 2009", "description": "Actor at a premiere"},
        {"title": "Daniel Radcliffe as Harry Potter", "description": "Harry Potter film promotion"},
        {"title": "Movie set photo", "description": "A film set"},
    ]
    kept = relevant("Daniel Radcliffe Harry Potter movie", results, 5)
    assert [r["title"] for r in kept] == ["Daniel Radcliffe as Harry Potter", "Daniel Radcliffe 2009"]
    # Generic words alone ("movie set photo") never make an image relevant.
    assert relevant("movie set photo", results, 5) == results[:5]  # nothing distinctive to check: unfiltered


def test_sharp_photographs_come_before_soft_maps_logos_and_old_scans():
    from abyss_agents.images import quality, relevant

    def r(title, w, h, **more):
        return {"title": title, "width": min(w, 800), "height": h, "full_width": w, "full_height": h, **more}

    results = [
        r("Kyoto location map", 2400, 2000),
        r("Kyoto temple at dusk", 640, 480),
        r("Kyoto 1890 street", 1800, 1200),
        r("Kyoto Kinkaku-ji in autumn", 4000, 2667),
        r("Kyoto city logo", 1600, 1600),
    ]
    order = [x["title"] for x in relevant("Kyoto", results, 5)]
    assert order[0] == "Kyoto Kinkaku-ji in autumn"  # sharp photograph first
    assert order[-2:] == ["Kyoto location map", "Kyoto city logo"]  # drawings last, still kept
    # Asked for, a map is no worse than a photograph; a search about the past keeps its old photos up.
    assert quality("Kyoto map", results[0]) > quality("Kyoto", results[0])
    assert quality("old Kyoto history", results[2]) > quality("Kyoto", results[2])
    # A strip is cramped in any card; an unknown size counts as neither.
    assert quality("x", r("Panorama", 6000, 1000)) < quality("x", r("Frame", 6000, 4000))
    assert quality("x", {"title": "no size"}) == 0


def test_resized_copies_of_one_picture_appear_once():
    from abyss_agents.images import pick

    def web(name):
        return {"src": f"abyss-image:{name}", "title": "Taj Mahal at sunrise", "key": f"https://site.example.com/img/{name}"}

    copies = [web("taj-mahal-sunrise.jpg"), web("taj-mahal-sunrise-1024x768.jpg"), web("taj-mahal-sunrise-scaled.jpg"),
              web("taj-mahal-sunrise_thumb.jpg"), web("taj-mahal-gardens.jpg")]
    assert [x["key"].rsplit("/", 1)[-1] for x in pick("Taj Mahal", [copies], 10)] == [
        "taj-mahal-sunrise.jpg", "taj-mahal-gardens.jpg",
    ]


def test_the_model_gets_only_what_it_copies():
    from abyss_agents.images import for_model

    full = {"src": "s", "page": "p", "title": "t", "description": "a long description", "author": "", "license": "L",
            "width": 800, "height": 600}
    assert for_model(full) == {"src": "s", "page": "p", "title": "t", "author": "", "license": "L"}
