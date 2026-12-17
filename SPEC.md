# nebo_alert — Specification

Source of truth for design decisions. Discussion happens in any
language; this file, the code and all docs are in English.

## Goal

A personal early-warning tool for fast air threats near one point (a
home).
Scenario: a push "INCOMING" arrives → get behind two walls → only then
figure out what it was and where it went.

The tool does not replace the official air-raid alert. Its job is to cut
the noise of near-constant sirens and signal only when a threat is
actually heading your way. It is one more pair of eyes, not the final
word: silence from it does not mean the sky is clear.

## Terms

The same words mean the same things in the code, the docs and the
output:

| Term | Means |
|---|---|
| threat | what flies: a drone, a missile, a guided bomb — one of our tracked objects (table `threats`) |
| target | where a threat flies, or may fly, on the ground: e.g. the area centre a signal without coordinates is placed at. Never the flying object |
| home | the settlement `watch` watches for; a threat reaching home is the one that matters |
| source | where threat data comes from (NEPTUN, mapa.ua) |
| observation | one report of a source: where a threat was at a moment |

## What counts as a threat

| Class | Reaction | Why |
|---|---|---|
| Jet-powered Shahed | alert | fast; by ear you hear it too late |
| Cruise missile | alert, and again if it turns towards you | flies long, manoeuvres |
| Ballistic missile | alert on any signal for the city | trajectory can't be tracked, seconds count |
| Piston Shahed ("moped") | ignore | heard by ear well in advance |
| Guided aerial bomb (KAB) | undecided; decide once we see the data | |

## Home

Home, the settlement to watch for, is given on every run, not stored:
the database is rebuilt with `rm` + `init`, and a setting kept in it
would be lost.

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

The tool needs **points in time**: threat type, place (coordinates or a
settlement name), time, heading if known.

Candidate sources (surveyed 2026-12-17):

| Source | What it gives | Status |
|---|---|---|
| NEPTUN (neptun.in.ua) | threats with coordinates, heading, time, a track id, confidence; a separate ballistic field. Built from ~89 public Telegram channels; positions for 20 regions (not Zakarpattia, Ivano-Frankivsk, Khmelnytskyi, Chernivtsi) | no key; REST `/api/v1/threats`, at most once per 5 s; a visible link to NEPTUN next to its data. Main candidate |
| mapa.ua | threats typed jet/piston drone, cruise, ballistic, bomb; coordinates, heading, speed, trail; `/nearby?lat=&lon=` | no key, unrestricted for personal use; positions earlier didn't match the description. Second candidate |
| alerts.in.ua API | alerts down to community level, red and yellow levels, threat type per alert (drones, cruise, ballistic, guided bombs …), source text; heading only inside the text, no coordinates | free token on request, 8–10 requests per minute. For ballistic signals and cross-checks |
| Fliuher (KB "Tekhnari", part of ePPO) | probably the best density and freshness | no public API found; write to the developers |
| Ukraine Alarm (official) | the map shows threat types, incl. jet Shahed | threats only after a Diia login, and its rules forbid collecting threat data, automated or not. Not used |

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

1. Normalize observations from the source: type, coordinates, time.
   Settlement names are geocoded locally with our own gazetteer (see
   "Gazetteer"), so we control where an observation lands. A signal
   with no coordinates of its own (e.g. "ballistic threat" for a region
   or community) is placed at the centre of that area, as its potential
   target; an area without a known centre gives no observation. Every
   source has its own format, so only the normalized observations are
   stored, after checking and matching (see "Checking and matching");
   what threatens home is computed from the database, not from the raw
   responses.
2. Join observations into our threats, across sources (see "Checking and
   matching").
3. Motion vector: regression over the observations of the last N
   minutes, not over the last two.
4. Two circles around home, on the line extended ahead: a threat is
   coming this way when its line passes within 100 km; it reaches
   home when it comes within 10 km, and the time to arrival counts to
   that (see "Live screen", "Beep").
5. Trigger: less than 5 min to arrival; a ballistic signal for the
   city is still to come (TODO.md).
6. Thresholds in time ("less than N min to you"), not in km: the speed
   of each type is already in the time.

## Output

1. **First** a loud push to the phone: short, no details ("INCOMING:
   jet, NE, ~2 min"). Must break through silent mode.
2. **Then** details: type, direction, pass distance, age of the data.
3. All-clear when the threat turns away or disappears.
4. No spam: one alert per threat; repeat only if its course turns
   towards you again.

## Polling

`watch` runs three kinds of threads:
- a poller per source — NEPTUN (`/api/v1/threats`) and mapa.ua
  (`/api/v1/current`) — once per 30 s: fetch, normalize, put the
  observations on a queue. A slow or dead source never holds up another; a
  failure that outlives the retries (or a response in an unexpected
  format) is shown and retried next round; watching never stops by
  itself;
- one writer: checks the observations, matches them to our threats and
  stores them (see "Checking and matching"). One writer, so two
  sources never match threats at the same moment;
- the main thread: the live screen (see "Live screen").

Reading the sources (2026-12-17):
- NEPTUN: only `status` active. Its `trail` holds real observations
  with their own times: every trail observation is taken, plus the
  current position (`updatedAt`, `heading`). `areaOnly` means no
  coordinates, only a
  region named, and lat/lon are just the middle of the region: placed
  at the region's centre instead, or dropped if the region is unknown.
  Types: `uav` → drone, `missile` → cruise, `ballistic`, `kab` →
  bomb, `unknown`; `recon`, `fpv`, `mig31k` are not taken.
- mapa.ua: only `status` active; the response is the whole attack
  (~870 KB). Its `trail` is a model (equal steps along a straight
  line), not observations: only the current position is taken, at
  `last_seen`. Types: `drone_jet` → jet_drone, `drone_piston` →
  piston_drone, `missile_cruise` → cruise, `missile_ballistic` →
  ballistic, `bomb`; `drone_fpv` is not taken. Its "active" threats
  were from 27 minutes to 5 hours old, against seconds to minutes for
  NEPTUN; in a live run all of them were rejected as too old.
- A type word we don't know becomes `unknown`, with a warning printed
  once per run.
- Each source is a class in `app/sources/` (`Source` and a subclass
  per source); the rest of the code doesn't know their formats.

## Checking and matching

Observations are checked and reconciled **before** they are written: the
database holds our threats, not the sources'. Starting values, to be
tuned on real data:

- An observation is rejected if it is outside lat 43–54, lon 21–42
  (Ukraine and the launch areas around it), older than 30 min, more
  than 1 min in the future, or farther from its threat's last
  observation than the class can fly in between (piston drones 250
  km/h, jet drones and drones of unknown engine 600, cruise missiles
  and bombs 1000, plus 15 km for rough positions;
  ballistic and unknown not checked). Rejections are counted per
  reason; an observation a source repeats is neither stored nor
  counted again.
- A newer observation at the very spot (position and heading) the
  same source gave last time is not stored either: it only moves the
  threat's `last_seen` on. NEPTUN re-dates one spot for minutes, up to
  hours, while it lists the threat (62 % of its rows in a night of
  attacks); stored, each repeat made an old position look fresh, and
  a standing threat set off again on its course from the same spot.
  A threat still reported counts as active for matching, moved or
  not.
- A source id seen before continues its threat. A new one joins the
  nearest active threat that another source reports within 2 min and
  15 km, of a compatible type (`unknown` fits anything, `drone` fits
  jet and piston drones) and, where both give a heading, within 45°.
  A threat takes one id per source, unless that source has been
  silent about it for 2 min (lost and found again). Otherwise it
  starts a new threat.
- The threat's type is the most specific one reported: `drone` from
  NEPTUN and `jet_drone` from mapa.ua make a `jet_drone`.
- Both sources read the same channels, so a second one fills gaps and
  refines the type rather than confirming independently: a threat
  seen by one source counts too.
- Duplicates within one source (NEPTUN sometimes reports one drone
  under two ids) are not merged yet.

## Live data

The checked observations go to the same database as the gazetteer, in
two tables:

```sql
CREATE TABLE threats (
    id        INTEGER PRIMARY KEY,
    type      TEXT NOT NULL,     -- the most specific class reported:
                                 -- jet_drone, piston_drone, drone,
                                 -- cruise, ballistic, bomb, unknown
    last_seen INTEGER NOT NULL   -- unix time a source last reported
                                 -- it, a repeated spot included
);
CREATE TABLE observations (
    threat_id   INTEGER NOT NULL,  -- our threat (threats.id)
    source      TEXT NOT NULL,     -- who reported this observation
    source_id   TEXT NOT NULL,     -- the source's id of the threat
    observed_at INTEGER NOT NULL,  -- unix time the threat was there
    received_at INTEGER NOT NULL,  -- unix time we got it: data age
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    heading     REAL               -- degrees; NULL if not given
);
```

- `type` is our class, not the source's word; `drone` is a Shahed whose
  engine (jet or piston) the source doesn't say.
- `source` and `source_id` let the next poll find the threat an
  observation belongs to, and let a wrong match be traced later; they
  are not shown.
- Two times: when the threat was there and when we learned it — the
  age of the data is shown and stale data doesn't trigger.
- History: a threat and its observations are kept while it is observed
  and for a day after its last observation, then deleted together; it
  helps to analyse a threat afterwards. Rebuilding the gazetteer (`rm`
  + `init`) loses at most that day.
- After a restart the writer reads back the threats of the last 30
  min, so observations keep going to the same threats. Beep state is
  not kept (see "Beep").

## Live screen

In a terminal `watch` takes the whole terminal (its alternate screen,
as `htop` does; Ctrl+C gives it back as it was) and shows the nearest
threats in one frame, rebuilt from the database every 5 s and fitted
to the terminal's size:

- top border: home (settlement, district) on the left, the clock on
  the right;
- headline, the one line to read at a glance: "✓ quiet — no threats
  within 300 km" (green), "N threats within 300 km, none coming", or
  "▲ N coming — first in 4m" (yellow; a red banner when the first is
  within 5 min, "first is here" when it is within 10 km), or just
  "▲ N coming" when none of them reaches home;
- a table of the threats within 300 km reported in the last 5 min
  (a repeated spot counts), nearest first, as many as fit, the rest
  as "… N more": distance, type, course, eta, speed and location,
  which takes the width left over. A threat unreported for longer is
  off the screen, not out of the database: sources drop it about as
  soon, and a row nobody updates only clutters. So is one whose
  latest position is older than 15 min (5 + the 10 min of the motion
  window), even if a source still repeats it: a spot that old says
  nothing of where it is now. No age column: watching the screen,
  nobody reads it; a threat unreported for 3 min is dimmed, and the
  eta already counts the age in. With no threats there is no table,
  only the headline in the middle;
- bottom border: the sources, each with a tick and how long ago it
  answered, its error in red, or "waiting". Counters (observations
  stored, rejected) are for debugging and stay off the screen;
- a settlement given by a name that matches it alone is not printed
  before the screen (the frame names it); without a terminal it is;
- coming: the threat's line, extended straight ahead, is still
  closing in on home and passes within 100 km of it. Wide on purpose:
  a Shahed passing 50 km off may turn, and whoever watches wants to
  see it long before it is overhead;
- reaching home: the line comes within 10 km of home (positions are
  rough to about that much); the eta, red rows and the beep count
  only that;
- course: where the threat flies and what that means for home, in one
  cell, an arrow pointing the way it flies (from the north: ↓) —
  "↙ to you" when it reaches home (so it always has an eta,
  but for a type with no typical speed), "← 70 km off" when it is
  coming but passes that far from home, "→ passing" when it passes
  farther, "↓ passed" when by its line it has gone by its closest
  point with no newer observation, "↑ away" when it is past that
  point, "holding" when it has stood near one place for 3 min, "?"
  while unknown. Where the
  threat is now is the location's job, so there is no separate
  "direction from home";
- speed: "~430 km/h" when measured; "≈500 km/h", the typical one of
  the type, when the threat has a heading but no measured speed (the
  eta counts with it); "-" when neither;
- eta: the time left until it comes within those 10 km, "now" when it
  is there; "~15m" until it passes closest when it only passes near
  (the course says how near: "← 23 km off"), for the picture only —
  no red row, no beep; "-" otherwise. It counts from the threat's latest
  observation minus that observation's age, so the sources' lag is
  already spent from it. The speed is the measured one, or with a
  heading alone the typical one of the type (drones 185 km/h, jet
  drones 500, cruise missiles 800, guided bombs 400; ballistic and
  unknown types get no eta). It is a rough figure anyway (a drone
  dives under the radars or circles, and nobody knows where it is
  exactly), so it has no age limit of its own: it goes with its row
  (5 min without a report) and is recounted with every new position.
  A repeated spot is no new position: it neither restarts the eta
  nor, kept for 3 min, leaves a course at all ("holding"). No eta once
  the threat has gone past by the line. A threat last placed within
  10 km of home is "now", wherever its line would take it meanwhile: sources
  place a threat "over" a town at its centre, and a cruise missile's
  line left the circle in under a minute, so "now" blinked on and off
  between observations. The eta is a
  theoretical figure from the latest data, a measure of the risk for
  home, not a forecast: it is computed from the first observation on
  and again with every new one, so it holds only while the threat
  keeps its course, and how far ahead it means anything depends on
  the threat (a drone 300 km off has an hour and a half to turn, a
  cruise missile minutes). There is no horizon and no confidence mark
  on it: it is read as approximate by definition;
- colour marks whole rows only, by one rule, the first that fits: red
  when the threat reaches home within 5 min; bright when it is coming,
  old news or not; dimmed when unreported for 3 min; plain
  otherwise. No single cell is coloured;
- location: the nearest town or city from the gazetteer with its district and region, the
  region alone where there is no district, and the bare name where
  the region is named as the city (Київ, Севастополь) — "Снігурівка, Баштанський
  район, Миколаївська область" when the threat is within 3 km of it,
  "6 km SW of Близнюки, Лозівський район, Харківська область"
  otherwise. Settlements are kept in memory on a 0.2° grid, so naming
  every threat on every redraw costs next to nothing;
- motion: a least-squares line through the threat's observations of
  the last 10 min, in km on a flat map around home; under 20 km/h it
  is the scatter of a threat placed at one settlement, so neither
  speed nor heading, and after 3 min it is "holding"; so is a threat
  a source keeps repeating on one spot for 3 min, whatever heading it
  repeats with it (a jet drone stood "flying at home" 116 km off for
  47 min). That is news,
  not a glitch to filter: Shaheds circle near a town before they
  strike, and channels keep posting "over X", which the sources put
  at X's centre each time. Observations spanning under 3 min have no
  speed: positions are rough (two sources put one Shahed ~10 km
  apart), and in 3 min a Shahed covers about that much, so a line
  through them is the scatter (a piston Shahed came out at ~500
  km/h over 54 s). Nor has a measured speed above the type's limit
  (the same as in "Checking and matching"), or below its slowest
  flight (piston drones and drones 100 km/h, jet drones 250, cruise
  missiles 400, bombs 150): a source that kept a Shahed on one spot
  for 7 min, then moved it 7 km, came out at 43 km/h. Then the heading a source
  gave still gives its course, at the typical speed of the type.

Without a terminal `watch` only collects (output: see TODO.md).

## Heatmap

`nebo_alert heatmap [--minutes 5] [--top 10]` shows where in the
country the threats are now, for when nothing flies over home and
one wants to see the script at work, or just the picture:

- it polls the sources for 5 min, with the same pollers and writer as
  `watch`, into the same database; in a terminal a status line shows
  the time left and the sources, as in the screen's bottom border,
  and under it the top so far, recounted every 5 s; it gives way to
  the final table at the end;
- then it gives each threat reported in the last 5 min (the same
  threats as the screen shows) to the one city
  nearest to its latest position, if that is within 300 km: a threat
  circling over a city counts for that city, not for every city
  within reach, so each threat counts once;
- it ranks the cities by the threats they got (ties: the city whose
  threats are nearer on average first) and prints the top 10: city
  with its district, threats;
- only places tagged city: a few dozen, each standing for the area
  around it. Cities with no threats are left out; none at all:
  "quiet".

## Beep

- The terminal beeps (its bell, `\a`) when a threat's eta first drops
  to 5 min, as its row turns red: once per threat.
- At most one beep per 5 min. A threat that comes within 5 min during
  that pause doesn't beep, not then and not later: its row is red, and
  a late beep would blur what a beep means.
- Who has beeped is kept in memory only. After a restart a threat
  already within 5 min beeps again: whoever just started watching
  needs to hear it.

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
- Tests: pytest, in `tests/`, a file per area, run as
  `pipenv run test`; `pipenv run cov` lists the lines they miss. They
  use a tiny database written into a temporary directory, never the
  real one or the network; `init` is tested on a 30 KB piece of the
  real map committed as `tests/data/sample.osm.pbf`.
- The live test (`pipenv run live`, ~6 min, skipped by `test`) is the
  one that uses the network and the real gazetteer (copied; threats go
  to the copy): it polls the sources for 3 min, picks the top city of
  the heatmap as home, watches it for 3 min more as `watch` does, and checks what
  must hold on any data — the sources answer in the format we read,
  few impossible jumps, threats and observations agree, speeds within each
  type's limit, the eta runs down with the clock between observations, the
  bell keeps its rules, every threat has a location. Nothing flying:
  skipped.
- Storage: SQLite, one database for everything, a table per kind of
  data — the gazetteer and the live observations (see "Live data").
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
  | `search.py` | finding settlements: by name, nearest to a point |
  | `tree.py` | the result tree, fitting it to the screen |
  | `picker.py` | interactive search and choice in a terminal |
  | `geo.py` | distances on the Earth's surface |
  | `sources/` | threat sources, a module and a class each |
  | `sources/base.py` | `Source`: fetching, type classes, warnings |
  | `sources/neptun.py` | `Neptun`: NEPTUN `/api/v1/threats` |
  | `sources/mapa.py` | `Mapa`: mapa.ua `/api/v1/current` |
  | `tracker.py` | checking observations, matching them to our threats |
  | `motion.py` | speed, heading, course, arrival: from observations |
  | `view.py` | the live screen of `watch`, when to beep |
  | `watch.py` | threads: pollers, the writer, the screen |
  | `heat.py` | the heatmap: cities ranked by threats around them |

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
  - settlements: nodes `place=city|town` only (a town is also a
    former urban-type settlement). The ~28 k villages and hamlets are
    left out: they were mostly noise — a threat placed by a village
    nobody knows says less than the nearest town — and home is watched
    in a town;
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
- Occupied territories are included: threats often come "from the
  occupied territories".
- Communities are included: identical names often occur within one
  district, and only the community tells them apart.

What the full map gave on 2026-12-16 (for reference), cities and
towns only: 27 regions, 136 districts, 1469 communities; 1291
settlements (47 cities, 1244 towns), of which 1228 linked to a
community, 59 only to a district (Crimea — no communities mapped
there), 4 only to a region (Kyiv, Sevastopol — cities with special
status; Chornobyl, Prypiat — the exclusion zone belongs to no
district); 17 skipped without name or code; 1 kept without a code as
an area centre (Сімферополь). Centres known for 27/27 regions,
136/136 districts, 844/1469 communities (the rest are centred in a
village). No two settlements share a name under the same parent.
With villages (29414 settlements) there were 129 such groups, mostly
a town and a village of the same name in one community.

### Search and identical names

Tree: Ukraine → region → district → community → settlement.

1. Search is a substring match in any name, case-insensitive (query
   "лиман" → Лиман, Лиманка, Лиманське, Лиманчук…). It is a
   full scan of `names`, ~1.6 k rows, milliseconds; no index needed.
   Matches by the official name rank above matches by an old name; old
   names are shown with a mark.
2. If only one settlement matches, it is returned without
   qualification.
3. Identical names are told apart by the tree, showing the **minimal**
   qualification — down to the level where the candidates first differ
   (names shortened here; the output shows them in full, as in the
   data; the examples are from when villages were in the gazetteer,
   the rule is the same for towns):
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
- if the threat is already tracked — the candidate nearest to the last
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
    type      TEXT NOT NULL,       -- city, town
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
- `settlements.type` — the OSM `place` value, city or town. Shown in
  English, as in OSM.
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

1. Which observation source becomes the main one: record NEPTUN and mapa.ua
   (and alerts.in.ua once there is a token) over a few attacks and
   compare latency, density of observations and whether jet Shaheds are told
   apart; still no answer from "Tekhnari".
2. Real latency and density of observations in the chosen source. Whether
   extrapolation makes sense depends on it.
3. Where the tool runs: a laptop, PVE or a VPS. Power cuts must be
   taken into account.
4. How to push to the phone: ntfy, a Telegram bot or something else.
   The key requirement is breaking through silent mode.
5. What to do with guided aerial bombs (KAB).
6. An ambiguous point without context (the first point of a track,
   identical names in one branch): drop it, or treat it as a threat if
   any candidate is within ±20 km.
