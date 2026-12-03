# DEPLOY-SMA — shiori (SMA tester-env deployment)

Upstream: https://github.com/go-shiori/shiori, baseline tag **v1.8.0**
(commit `da56f82faac5bf350fc4175e5ff50726cb10d956`, branch `tester-env-baseline`).

## Quick start

```bash
./tester-env reset && ./tester-env deploy && ./tester-env seed && ./tester-env verify
```

- `reset` — remove container + data volume (image kept); clean slate.
- `deploy` — build image from source, start container.
- `seed` — deterministic fixture data (requires an **empty** database: reset first).
- `verify` — login smoke + full seeded-state assertions (98 ok-assertions).
- `stop` / `start` / `status` / `logs` — lifecycle helpers; `help` for the full list.

## Build & runtime

- Build command (also what `./tester-env deploy` runs):
  `docker build -f Dockerfile.tester-env -t tester-env-shiori:dev .`
- Multi-stage `golang:1.23.6-alpine` builder, `CGO_ENABLED=0`, pure-Go
  `modernc.org/sqlite`, `-trimpath -buildvcs=false`. Not the upstream
  goreleaser-artifact image — this is a from-source build of v1.8.0.
- Image `tester-env-shiori:dev` (override via `IMAGE_TAG`; `scripts/rl-env`
  sets a content-addressed tag; `RUN_ID` only suffixes container/volume
  names, never the image name).
- Container `tester-env-shiori`, host port **8130 → 8080**, UI is the v1 UI.
- Data: SQLite + archive in `SHIORI_DIR=/shiori/data`, volume
  `shiori-data`. `SHIORI_HTTP_SECRET_KEY` is fixed in the image so sessions
  survive container restarts.
- Credentials: on an **empty** database the owner account **shiori / gopher**
  is auto-created deterministically by the app itself.
- Rebuild cost: cold build ~59 s, incremental ~18–20 s (dependency layer
  cached; small source mutations stay cheap).

## Reset path

`./tester-env reset` removes container `tester-env-shiori` and volume
`shiori-data`; the image is kept so a following `deploy` only pays the
incremental build (or none). Seeding refuses to run on a non-empty DB, so the
canonical loop is always reset → deploy → seed → verify.

## Seed data (tester-env-seed-data.json, posted via legacy /api/bookmarks)

Atlas Labs engineering team research library: **15 bookmarks**, **7 tags**
(go=4, database=3, k8s=3, performance=4, design=2, reading-list=2, hiring=1),
13 private / 2 public. Edge cases included: 150-char title, zero-tag entry,
empty-excerpt entry. Fixture URLs use the reserved `.invalid` TLD so the
server-side page download always fails fast — no network fetch, titles and
excerpts come from the fixture. Stable assertions for scenarios:

- Search `zero-copy goroutine handoff` matches exactly 1 bookmark.
- Tag filter `go` returns 4 bookmarks.
- Full-DB digest (tester-env-dbdigest.py): reset+seed run twice produced
  byte-identical verify output (98 ok-assertions) and row-identical SQLite
  tables.

## Evidence (acceptance gates)

- **Source build PASS**: image `tester-env-shiori:dev` from
  Dockerfile.tester-env as described above; cold build ~59 s, incremental
  ~18–20 s.
- **Browser smoke PASS** (vision browser-checker): login page renders,
  shiori/gopher login works, bookmark created through the UI ("Smoke Test
  Bookmark", https://example.com/smoke), visible in list, search filter works.
- **Seed PASS** (seed-engineer): deterministic reset+seed as above,
  byte-identical verify across two runs; seed refuses on non-empty DB.
- **Browser seed verification PASS** (vision browser-checker): populated
  list (no smoke bookmark), tag filter `go` = 4 bookmarks, search
  `zero-copy goroutine handoff` = 1 bookmark.
