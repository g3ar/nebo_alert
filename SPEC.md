# nebo_alert — Specification

Source of truth for design decisions. Discussion happens in any
language; this file, the code and all docs are in English.

## Goal

A personal early-warning tool for fast air threats near one point (a
home).
Scenario: a push "INCOMING" arrives → get behind two walls → only then
figure out what it was and where it went.

The tool does not replace the official air-raid alert. Its job is to cut
the noise of near-constant sirens and signal only when a target is
actually heading your way. It is one more pair of eyes, not the final
word: silence from it does not mean the sky is clear.

## What counts as a threat

| Class | Reaction | Why |
|---|---|---|
| Jet-powered Shahed | alert | fast; by ear you hear it too late |
| Cruise missile | alert, and again if it turns towards you | flies long, manoeuvres |
| Ballistic missile | alert on any signal for the city | trajectory can't be tracked, seconds count |
| Piston Shahed ("moped") | ignore | heard by ear well in advance |
| Guided aerial bomb (KAB) | undecided; decide once we see the data | |

## Watch point

The point to protect is given on every run, not stored: the database
is rebuilt with `rm` + `init`, and a setting kept in it would be lost.

- `nebo_alert watch [NAME[, filter, ...]]` — the same name and filter
  syntax as `locate`.
- An unambiguous name starts watching right away.
- In a terminal, a missing name, or one with no or several matches,
  opens the same interactive search as `locate`; the picked settlement
  is printed with its full path, then watching starts.
- Without a terminal (a service, a pipe) the name must match exactly
  one settlement; otherwise the candidate tree is printed and the
  command exits with code 1, as `distance` does.

## Input

The tool needs **points in time**: target type, place (coordinates or a
settlement name), time, heading if known.

Candidate sources (surveyed 2026-12-17):

| Source | What it gives | Status |
|---|---|---|
| NEPTUN (neptun.in.ua) | targets with coordinates, heading, time, a track id, confidence; a separate ballistic field. Built from ~89 public Telegram channels; positions for 20 regions (not Zakarpattia, Ivano-Frankivsk, Khmelnytskyi, Chernivtsi) | no key; REST `/api/v1/threats`, at most once per 5 s; a visible link to NEPTUN next to its data. Main candidate |
| mapa.ua | targets typed jet/piston drone, cruise, ballistic, bomb; coordinates, heading, speed, trail; `/nearby?lat=&lon=` | no key, unrestricted for personal use; positions earlier didn't match the description. Second candidate |
| alerts.in.ua API | alerts down to community level, red and yellow levels, threat type per alert (drones, cruise, ballistic, guided bombs …), source text; heading only inside the text, no coordinates | free token on request, 8–10 requests per minute. For ballistic signals and cross-checks |
| Fliuher (KB "Tekhnari", part of ePPO) | probably the best density and freshness | no public API found; write to the developers |
| Ukraine Alarm (official) | the map shows target types, incl. jet Shahed | targets only after a Diia login, and its rules forbid collecting target data, automated or not. Not used |

NEPTUN and mapa.ua read the same public channels: they are not
independent, and both call their coordinates approximate. Neither was
seen to tell a jet Shahed from a piston one so far (NEPTUN gave plain
"shahed"); whether the jet/piston split in "What counts as a threat"
can work depends on that.

Not used:
- military data and networks — no access, and that is how it should be;
- war-monitor — the feed is deliberately encrypted; we won't break it;
- parsing dozens of chats ourselves — the problem is timeliness and
  reliability, not the amount of work;
- a microphone — duplicates the user's ears.

## Processing

1. Normalize points from the source: type, coordinates, time. Settlement
   names are geocoded locally with our own gazetteer (see "Gazetteer"),
   so we control where a point lands. A signal with no point of its own
   (e.g. "ballistic threat" for a region or community) is placed at the
   centre of that area, as its potential target; an area without a
   known centre gives no point. Every source has its own format, so
   only the normalized points are stored (table `points`, see "Live
   data"); the threat is computed from the database, not from the raw
   responses.
2. Join points into tracks per target. How exactly depends on what the
   source gives (a target id or only text).
3. Motion vector: regression over the points of the last N minutes, not
   over the last two points.
4. Pass distance from home and time to arrival.
5. Trigger: the target is approaching and will pass within ±20 km, or is
   already within 20 km, or a ballistic signal for the city.
6. Thresholds preferably in time ("less than N min to you") rather than
   in km; N differs for jets and cruise missiles.

## Output

1. **First** a loud push to the phone: short, no details ("INCOMING:
   jet, NE, ~2 min"). Must break through silent mode.
2. **Then** details: type, direction, pass distance, age of the data.
3. All-clear when the target turns away or disappears.
4. No spam: one alert per target; repeat only if its course turns
   towards you again.

## Polling

`watch` polls NEPTUN (`/api/v1/threats`) and mapa.ua
(`/api/v1/current`), each in its own thread, once per 30 s: a source
that is slow or down never holds up the other. A failure that outlives
the retries (or a response in an unexpected format) is printed, and
the source is tried again at the next round; watching never stops by
itself. For now a round prints a line when new points arrived;
computing the threat and alerting is the next stage.

Reading the sources (2026-12-17):
- NEPTUN: only `status` active. Its `trail` holds real observations
  with their own times: every trail point is stored, plus the current
  position (`updatedAt`, `heading`). `areaOnly` means no point, only a
  region named, and lat/lon are just the middle of the region: placed
  at the region's centre instead, or dropped if the region is unknown.
  Types: `uav` → drone, `missile` → cruise, `ballistic`, `kab` →
  bomb, `unknown`; `recon`, `fpv`, `mig31k` are not stored.
- mapa.ua: only `status` active; the response is the whole attack
  (~870 KB). Its `trail` is a model (equal steps along a straight
  line), not observations: only the current position is stored, at
  `last_seen`. Types: `drone_jet` → jet_drone, `drone_piston` →
  piston_drone, `missile_cruise` → cruise, `missile_ballistic` →
  ballistic, `bomb`; `drone_fpv` is not stored. Its "active" targets
  were seen from 27 minutes to 5 hours old, against seconds to minutes
  for NEPTUN.
- A type word we don't know is stored as `unknown`, with a warning
  printed once per run.

Sources are not reconciled while collecting: each keeps its own
target ids. Matching the same target across sources is done when
computing the threat, in memory, from the stored points, so the rule
can be tuned and recomputed without repairing stored data. Draft rule
(to be tuned on real data): tracks of two sources are one target if
their latest points are close in time (~2 min) and space
(max(uncertainty, 15 km)), their types agree (`drone` agrees with
both jet and piston) and, where both give a heading, it differs by
less than ~45°; pairs are one-to-one, nearest first. The merged target
takes the position from the source with real observations, the type
from the more specific one and the heading from whichever has it; the
number of sources is shown in the alert details. Both sources read the
same channels, so a second one fills gaps and refines the type rather
than confirming independently: a target seen by one source alerts too.

## Live data

While watching, the normalized points go to the same database as the
gazetteer, in their own table:

```sql
CREATE TABLE points (
    source      TEXT NOT NULL,     -- where the point came from
    target      TEXT NOT NULL,     -- the source's id of the target
    type        TEXT NOT NULL,     -- jet_drone, piston_drone, drone,
                                   -- cruise, ballistic, bomb, unknown
    observed_at INTEGER NOT NULL,  -- unix time the target was there
    received_at INTEGER NOT NULL,  -- unix time we got it: data age
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    heading     REAL               -- degrees; NULL if not given
);
```

- A track is the points of one `source` + `target`; no tracks table
  while the sources give a target id.
- `type` is our class, not the source's word; `drone` is a Shahed whose
  engine (jet or piston) the source doesn't say.
- Two times: when the target was there and when we learned it — the
  age of the data is shown and stale data doesn't trigger.
- A point already stored (same `source`, `target`, `observed_at`) is
  not written again: sources repeat their whole picture on every poll.
- History: a target's points are kept while it is being observed and
  for a day after its last point, then deleted together; it helps to
  analyse a threat afterwards. Rebuilding the gazetteer (`rm` + `init`)
  loses at most that day.
- Alert state lives in memory; after a restart the points of the last
  minutes are read back to restore the tracks and what was already
  alerted, without alerting again.

## Implementation

- Python 3.10+, third-party packages from PyPI are fine (Typer, Rich,
  Textual, requests, pyosmium).
- Environment and dependencies: pipenv. `Pipfile` lists what we need,
  `Pipfile.lock` pins exact versions with hashes; the environment lives
  in `.venv` in the repo root (`PIPENV_VENV_IN_PROJECT=1` in the
  committed `.env`), where VS Code finds it by itself. Secrets (API
  tokens) go in `.secrets`, which never leaves the local machine. No packaging (no pyproject.toml, no pipx):
  the tool runs from the clone.
- Entry point: `nebo_alert.py` in the repo root, started as
  `pipenv run nebo_alert ...` (a Pipfile script) or `./nebo_alert.py`
  inside `pipenv shell`. It only starts the command line; it doesn't
  manage the environment.
- Tests: pytest, one file `test_nebo_alert.py` in the repo root, run
  as `pipenv run test`. They use a tiny database written into a
  temporary directory, never the real one or the network.
- Storage: SQLite, one database for everything, a table per kind of
  data — the gazetteer and the live points (see "Live data").
- The database file and helper files live in the repo root.
- Code: the package `app/`, one module per concern; a concern made of
  several parts of the same kind gets its own sub-package:

  | Module | What it does |
  |---|---|
  | `cli.py` | the commands: argument handling and output only |
  | `gazetteer.py` | what `init` does: download, read, write, report |
  | `net.py` | network calls: retries 1 … 128 s, resumable download |
  | `osm.py` | reading the OSM extract: settlements and admin areas |
  | `db.py` | the database: location, schema, writing, name form |
  | `search.py` | finding settlements by part of a name |
  | `tree.py` | the result tree, fitting it to the screen |
  | `picker.py` | interactive search and choice in a terminal |
  | `geo.py` | distances on the Earth's surface |
  | `sources/` | threat sources, a module and a class each |
  | `sources/base.py` | `Source`: fetching, type classes, warnings |
  | `sources/neptun.py` | `Neptun`: NEPTUN `/api/v1/threats` |
  | `sources/mapa.py` | `Mapa`: mapa.ua `/api/v1/current` |
  | `watch.py` | polling the sources, storing and pruning points |

  New stages (tracking, alerts) get their own modules when they are
  built, not before.

## Gazetteer (first stage)

We start not with arrival maths but with a directory of settlements.
Without it there is no geocoding of names from official posts.

### Initialization

- Done once, on the first `nebo_alert init`, if the database file is
  missing.
- Refresh: delete the database file (`rm`) and run init again. No update
  mechanisms, source tracking or merging.
- Source: the full OSM map of Ukraine (Geofabrik extract, `.osm.pbf`,
  ~850 MB). No intermediate services: public Overpass servers proved
  unreliable (busy, down).
  - "latest" redirects to a dated file; the dated URL is pinned so a
    resumed download never mixes two versions;
  - the map is downloaded next to the database, read in one pass and
    deleted right away;
  - for debugging the parser: `init --keep-map` keeps the map; the next
    init reuses it without downloading (until Geofabrik publishes a new
    dated file). Geofabrik answers a range past the end of the file
    with the whole file, so "already downloaded" is decided by
    comparing sizes, not by HTTP 416;
  - settlements: nodes `place=city|town|village|hamlet`;
  - names: `name`, `old_name`, `alt_name` and their `:uk` variants
    (old names are searchable too); variants without a single Cyrillic
    letter are dropped — Latin `alt_name`s in OSM are random
    transliterations;
  - one admin code, one settlement: if OSM has a settlement mapped twice
    with the same code, the first one is kept;
  - region, district and community come from the admin code (КАТОТТГ,
    OSM tag `katotth`): characters 3–4 of the code are the region, 5–6
    the district, 7–9 the community. No polygons needed. Their names
    come from admin boundary relations with the same code:
    `admin_level` 4, 6 and 7;
  - area centres come from the `admin_centre` member of the same
    boundary relations: a signal for a whole region or community is
    placed there (see "Processing");
  - settlements without an admin code (~2 %) are skipped, except those
    a boundary names as its centre (Simferopol has no code in OSM):
    such a settlement goes into the deepest area it is the centre of
    and takes that boundary's code; a settlement is linked to the
    deepest level found (community → district → region).
- Occupied territories are included: targets often come "from the
  occupied territories".
- Communities are included: identical names often occur within one
  district, and only the community tells them apart.

What the full map gave on 2026-12-16 (for reference):
27 regions, 136 districts, 1469 communities; 29414 settlements, of
which 28576 linked to a community, 834 only to a district (Crimea — no
communities mapped there), 4 only to a region (Kyiv, Sevastopol — cities
with special status; Chornobyl, Prypiat — the exclusion zone belongs to
no district); 493 skipped without name or code, 3 duplicate codes;
1 kept without a code as an area centre (Сімферополь). Centres known
for 27/27 regions, 136/136 districts, 1466/1469 communities (none for
Довжанська сільська громада and Меджибізька селищна громада;
Розсошанська сільська громада names a node that is not a settlement).
Same name under the same parent: 129 groups, mostly a town and a village
of the same name in one community, or Crimean districts.

### Search and identical names

Tree: Ukraine → region → district → community → settlement.

1. Search is a substring match in any name, case-insensitive (query
   "лиман" → Лиман, Лиманка, Сухий Лиман, Надлиманське…). It is a
   full scan of `names`, ~33 k rows, milliseconds; no index needed.
   Matches by the official name rank above matches by an old name; old
   names are shown with a mark.
2. If only one settlement matches, it is returned without
   qualification.
3. Identical names are told apart by the tree, showing the **minimal**
   qualification — down to the level where the candidates first differ
   (names shortened here; the output shows them in full, as in the
   data):
   - Миколаївка (Херсонська) / Миколаївка (Кіровоградська) —
     different regions;
   - Миколаївка (Кіровогр. › Кропивницький р-н) / Миколаївка
     (Кіровогр. › Новоукраїнський р-н) — different districts;
   - Миколаївка (… › Соколівська гр.) / Миколаївка (… ›
     Олександрівська гр.) — different communities.
4. Once a branch is picked, narrow down the tree until one settlement
   is left.

For geocoding posts (no human in the loop):
- levels named in the message itself ("Кіровоградщина",
  "Кропивницький р-н", "… громада") narrow the branch;
- if the target is already tracked — the candidate nearest to the last
  point of the track;
- if still ambiguous — don't guess the point (what to do next is an
  open question).

### Database schema

Principle: as simple and lean as possible, fast on queries. This is a
script, not a library for the ages.

```sql
CREATE TABLE areas (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL,
    parent_id INTEGER,             -- NULL = region; district -> region;
                                   -- community -> district
    center_id INTEGER              -- settlement that is the area's
                                   -- centre; NULL if the map names none
);

CREATE TABLE settlements (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL,
    type      TEXT NOT NULL,       -- city, town, village, hamlet
    area_id   INTEGER NOT NULL,    -- deepest known level: community,
                                   -- district or region
    lat       REAL NOT NULL,
    lon       REAL NOT NULL
);

CREATE TABLE names (
    name          TEXT NOT NULL,   -- normalized: official, old, variants
    settlement_id INTEGER NOT NULL
);
```

- `areas` — a tree: regions, districts and communities in one table.
  The level follows from the depth along `parent_id`. The root (Ukraine)
  is not stored as a row. `center_id` may point outside the area: the
  centre of Київська область is Київ, a region of its own.
- `settlements.type` — the OSM `place` value. One community can hold a
  town and a village with the same name (Ананьїв, Козятин, Рокитне);
  without the type they can't be told apart. Shown in English, as in
  OSM.
- `names` — every name variant, normalized: lower case, one apostrophe
  character, hyphens as spaces, whitespace collapsed. The official name
  is here too. Search is one query.
- Deliberately not stored: a sources table, external ids, population,
  polygons, update dates.

### CLI

- `nebo_alert init [--keep-map]` — build the database if it is missing.
- `nebo_alert locate [NAME[, filter, ...]]` — matches as a tree: region
  › district › community › settlement, with coordinates.
- `nebo_alert distance NAME1 NAME2` — straight-line distance, km.

Rules:
- A multi-word name is typed without quotes (`locate красний лиман`).
  Filters follow after commas; each is a substring of a region,
  district or community name: `locate миколаївка, кіровогр, кропив`. In
  `distance` names with spaces go in quotes.
- Chains with a single option collapse into one line: "Кіровоградська
  область › Кропивницький район".
- In a terminal a tree that fits the window height is just printed.
  Otherwise, and when NAME is missing or matches nothing, an
  interactive search opens, in the spirit of mc: a search field on top
  ("name, filter, ..." as on the command line), the tree below,
  rebuilt on every keystroke.
  - The tree opens as deep as fits the window; deeper branches show a
    count: "Херсонська область (9)".
  - ↑↓ move, → opens a branch (or steps into it), ← closes it (or
    steps to its parent), Enter opens a branch or picks a settlement;
    Esc or Ctrl+C quits with code 1.
  - Typing in the tree goes to the search field; ↓ goes from the field
    to the tree and ↑ from the top of the tree back; Enter in the field
    picks the only match.
  - The picked settlement is printed with its full path.
- Without a terminal (pipe, file) the tree is printed in full, without
  collapsing or questions; `locate` then requires NAME.
- `distance` needs exactly one settlement per name: in a terminal a
  name with no or several matches opens the interactive search;
  without a terminal it prints the candidate tree and exits with
  code 1.
- `init` reports what it built, by level, naming the exceptions when
  there are few of them, e.g. "region only, no district: 4 Київ,
  Прип’ять, Севастополь, Чорнобиль". A line for unknown codes appears
  only if there are any.
- While asking the map server for the latest file `init` shows a
  spinner, so a slow server is visible.

## Non-functional requirements

- One request per 30 s to a source, no more: the sources themselves
  lag tens of seconds behind (channels → parser → API), so polling
  faster gains nothing.
- Every network call retries with pauses 1, 2, 4 … 128 s. If there is
  no progress after the 128 s pause — error. If an attempt moved
  anything forward (e.g. downloaded some bytes) — pauses restart from
  1 s. Long downloads resume from where they broke.
- Every alert shows the age of its data. Stale data doesn't trigger.
- Simplicity: minimum dependencies, no services or servers until they
  are needed.
- Code, comments, docs, interface and output in English, without
  transliteration (region/district/community, not oblast/raion/hromada).
  Cyrillic appears only as names from the data (settlements, regions,
  districts, communities): they stay in the original, unabbreviated, in
  the database, in the output and in examples in the docs. No Cyrillic
  literals in the code.
- Code quality: PEP-8, line length 79, pylint with the default config
  at 10/10 (targeted disables with a justification only).
- Tests are mandatory: geometry, regression, triggers, a run on
  recorded real data.

## Open questions

1. Which point source becomes the main one: record NEPTUN and mapa.ua
   (and alerts.in.ua once there is a token) over a few attacks and
   compare latency, density of points and whether jet Shaheds are told
   apart; still no answer from "Tekhnari".
2. Real latency and density of points in the chosen source. Whether
   extrapolation makes sense depends on it.
3. Where the tool runs: a laptop, PVE or a VPS. Power cuts must be
   taken into account.
4. How to push to the phone: ntfy, a Telegram bot or something else.
   The key requirement is breaking through silent mode.
5. What to do with guided aerial bombs (KAB).
6. An ambiguous point without context (the first point of a track,
   identical names in one branch): drop it, or treat it as a threat if
   any candidate is within ±20 km.
