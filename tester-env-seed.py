#!/usr/bin/env python3
"""Seed and verify helpers for the shiori tester-env.

Usage:
  tester-env-seed.py seed   <base_url>          # create fixture bookmarks via legacy /api/* routes
  tester-env-seed.py verify <base_url>          # assert seeded state (counts, titles, tags, search)

Reads the fixed fixture tester-env-seed-data.json next to this script.

Determinism notes (see docs/APP_DATA_POPULATION_GUIDE.md):
- URLs use the RFC 2606 reserved .invalid TLD, so the server-side page download
  in POST /api/bookmarks always fails fast (NXDOMAIN) instead of fetching live
  content. The POST is sent with async:false so the failed download is fully
  serialized before the response; the saved bookmark keeps exactly the explicit
  title/excerpt/tags (hasContent stays false, no archive/ebook).
- Titles, excerpts, tags, and public flags are fixed in the fixture.
- createdAt/modifiedAt are reset-time wall clock and are deliberately NOT
  asserted (only their presence is checked).
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
FIXTURE_PATH = os.path.join(SCRIPT_DIR, "tester-env-seed-data.json")

errors = []


def fail(msg):
    print("VERIFY FAIL: %s" % msg, file=sys.stderr)
    errors.append(msg)


def check(cond, msg):
    if cond:
        print("ok - %s" % msg)
    else:
        fail(msg)
    return cond


def request(method, url, token=None, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer %s" % token)
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode()
    return json.loads(body) if body else None


def load_fixture():
    with open(FIXTURE_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def login(base, creds):
    resp = request("POST", base + "/api/v1/auth/login", payload={
        "username": creds["username"],
        "password": creds["password"],
    })
    if not resp.get("ok"):
        raise RuntimeError("login failed: %s" % resp)
    return resp["message"]["token"]


def get_bookmarks(base, token, **params):
    if params:
        query = urllib.parse.urlencode(params)
        resp = request("GET", base + "/api/bookmarks?" + query, token=token)
    else:
        resp = request("GET", base + "/api/bookmarks", token=token)
    if not resp.get("ok"):
        raise RuntimeError("GET /api/bookmarks failed: %s" % resp)
    return resp["message"]["bookmarks"]


def tag_names(bookmark):
    return sorted(t["name"] for t in bookmark.get("tags", []))


def canonical_digest(bookmarks):
    """Stable digest of visible state, ignoring ids and wall-clock timestamps."""
    lines = []
    for b in sorted(bookmarks, key=lambda b: b["title"]):
        lines.append("%s\t%d\t%s\t%s\t%s" % (
            b["url"], b.get("public", 0), b["title"],
            b.get("excerpt", ""), ",".join(tag_names(b))))
    blob = "\n".join(lines).encode()
    return hashlib.sha256(blob).hexdigest(), len(lines)


def cmd_seed(base):
    fixture = load_fixture()
    creds = fixture["credentials"]
    token = login(base, creds)

    existing = get_bookmarks(base, token)
    if existing:
        print("ERROR: database is not empty (%d bookmark(s) already present)." % len(existing))
        print("Run './tester-env reset && ./tester-env deploy' for a clean slate, then re-run seed.")
        return 2

    for b in fixture["bookmarks"]:
        payload = {
            "url": b["url"],
            "title": b["title"],
            "excerpt": b["excerpt"],
            "tags": [{"name": t} for t in b["tags"]],
            "create_archive": False,
            "create_ebook": False,
            "public": b["public"],
            # async:false => the (always-failing) download is fully serialized
            # before the response; no background goroutine can mutate state later.
            "async": False,
        }
        created = request("POST", base + "/api/bookmarks", token=token, payload=payload)
        if not created.get("ok"):
            raise RuntimeError("create failed for %r: %s" % (b["title"], created))
        msg = created["message"]
        if msg["title"] != b["title"] or msg["excerpt"] != b["excerpt"]:
            raise RuntimeError("server normalized fields for %r" % b["title"])

    books = get_bookmarks(base, token)
    digest, count = canonical_digest(books)
    print("Seeded %d bookmarks (expected %d)" % (count, fixture["expected"]["bookmark_count"]))
    print("Tags: %s" % ", ".join(fixture["expected"]["tag_names"]))
    print("Canonical state digest: %s" % digest)
    if count != fixture["expected"]["bookmark_count"]:
        print("ERROR: count mismatch after seed", file=sys.stderr)
        return 1
    return 0


def cmd_verify(base):
    fixture = load_fixture()
    exp = fixture["expected"]
    creds = fixture["credentials"]
    token = login(base, creds)
    print("Login OK (%s)" % creds["username"])

    books = get_bookmarks(base, token)

    check(len(books) == exp["bookmark_count"],
          "bookmark count is %d (expected %d)" % (len(books), exp["bookmark_count"]))

    by_title = {b["title"]: b for b in books}
    fixture_titles = {b["title"]: b for b in fixture["bookmarks"]}
    check(set(by_title) == set(fixture_titles),
          "title set matches fixture exactly (%d titles)" % len(fixture_titles))

    for title, want in sorted(fixture_titles.items()):
        got = by_title.get(title)
        if got is None:
            continue
        check(got["url"] == want["url"], "url matches for %r" % title)
        check(got.get("excerpt", "") == want["excerpt"], "excerpt matches for %r" % title)
        check(tag_names(got) == sorted(want["tags"]), "tags match for %r" % title)
        check(got.get("public", 0) == want["public"], "public flag matches for %r" % title)
        check("createdAt" in got and got["createdAt"], "createdAt present for %r" % title)

    public_count = sum(1 for b in books if b.get("public", 0) == 1)
    check(public_count == exp["public_count"],
          "public bookmark count is %d (expected %d)" % (public_count, exp["public_count"]))

    resp = request("GET", base + "/api/tags", token=token)
    tags = resp["message"]
    tag_map = {t["name"]: t["bookmark_count"] for t in tags}
    check(sorted(tag_map) == sorted(exp["tag_names"]),
          "tag set is exactly %s" % ",".join(sorted(exp["tag_names"])))
    for name, want_count in sorted(exp["tag_counts"].items()):
        check(tag_map.get(name) == want_count,
              "tag %r has %d bookmarks (expected %d)" % (name, tag_map.get(name), want_count))

    # Search assertion: unique phrase in one title+excerpt.
    s = exp["search"]
    hits = get_bookmarks(base, token, keyword=s["keyword"])
    check(len(hits) == s["expected_matches"],
          "keyword %r matches %d bookmark(s) (expected %d)" % (
              s["keyword"], len(hits), s["expected_matches"]))
    if hits:
        check(hits[0]["title"] == s["expected_title"],
              "search hit is %r" % s["expected_title"])

    # Tag filter assertions (one per tag, count derived from fixture).
    for name in sorted(exp["tag_names"]):
        hits = get_bookmarks(base, token, tags=name)
        want = sum(1 for b in fixture["bookmarks"] if name in b["tags"])
        check(len(hits) == want,
              "tag filter %r returns %d bookmark(s) (expected %d)" % (name, len(hits), want))

    # Edge cases.
    e = exp["edge_cases"]
    no_tag = by_title.get(e["no_tags_title"])
    check(no_tag is not None and tag_names(no_tag) == [],
          "edge case: %r has no tags" % e["no_tags_title"])
    empty_exc = by_title.get(e["empty_excerpt_title"])
    check(empty_exc is not None and empty_exc.get("excerpt", "") == "",
          "edge case: %r has an empty excerpt" % e["empty_excerpt_title"])
    long_titles = [t for t in by_title if len(t) >= e["long_title_min_chars"]]
    check(len(long_titles) >= 1,
          "edge case: at least one title >= %d chars (longest: %d)" % (
              e["long_title_min_chars"],
              max((len(t) for t in by_title), default=0)))

    digest, count = canonical_digest(books)
    print("Canonical state digest: %s (%d bookmarks)" % (digest, count))

    if errors:
        print("VERIFY FAILED with %d error(s)" % len(errors), file=sys.stderr)
        return 1
    print("VERIFY PASSED: seeded state matches fixture deterministically")
    return 0


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("seed", "verify"):
        print("usage: %s seed|verify <base_url>" % sys.argv[0], file=sys.stderr)
        return 64
    base = sys.argv[2].rstrip("/")
    return cmd_seed(base) if sys.argv[1] == "seed" else cmd_verify(base)


if __name__ == "__main__":
    sys.exit(main())
