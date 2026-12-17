# nebo_alert

> **Status: pre-alpha.** Works: a local gazetteer of Ukrainian
> settlements, and `watch` — live tracking of the nearest threats with
> a terminal beep. Phone pushes and ballistic signals are not there
> yet — see [SPEC.md](SPEC.md).

`nebo_alert` is meant to be a personal early warning for fast air
threats — jet-powered Shaheds, cruise and ballistic missiles — near one
location. Sirens sound most of the time; the goal is a loud push only
when a threat is actually heading your way, so you get behind two walls
first and read the details after.

It is one more pair of eyes, **not a replacement for the official air
raid alert**. If it stays silent, that does not mean the sky is clear:
the data source may be down, the network may be gone, or a threat may
not have been reported.

## What works now

A local gazetteer built from OpenStreetMap: every settlement of Ukraine
with its region, district and community, searchable by any part of its
current or old name.

```
$ pipenv run nebo_alert locate красний лиман
Ukraine
├── Донецька область
│   ├── Краматорський район › Лиманська міська громада
│   │   └── Лиман town (alias: красний лиман)  48.98013 37.81680
│   └── Покровський район › Мирноградська міська громада
│       └── Красний Лиман village  48.34062 37.23578
└── Луганська область › Алчевський район › Зимогір'ївська міська громада
    └── Красний Лиман village  48.72661 38.96762
```

## Requirements

- Linux, Python 3.10+, [pipenv](https://pipenv.pypa.io/).
- ~1 GB of free disk space and some patience for the first `init`: it
  downloads the OSM map of Ukraine (~850 MB).

## Install

```sh
git clone https://github.com/g3ar/nebo_alert.git
cd nebo_alert
pipenv install
pipenv run nebo_alert init
```

`pipenv install` creates `.venv` inside the project and installs the
exact versions from `Pipfile.lock`. The project's `.env` tells pipenv
to keep the environment there instead of a global directory, so
nothing has to be set in your shell. API tokens go in `.secrets`,
which is never committed.

`init` downloads the map into the project directory, builds
`nebo_alert.db` there and deletes the map. A broken download resumes where it stopped — just run
`init` again. To rebuild the database later, delete `nebo_alert.db` and
run `init` again.

## Commands

Run them as `pipenv run nebo_alert COMMAND`, or open `pipenv shell` once
and use `./nebo_alert.py COMMAND`.

| Command | What it does |
|---|---|
| `nebo_alert init [--keep-map]` | Build the database if it is missing. `--keep-map` keeps the map, so the next init skips the download. |
| `nebo_alert locate [NAME[, filter, ...]]` | Settlements whose name contains `NAME`, as a tree with coordinates. Filters narrow by region, district or community name. |
| `nebo_alert distance NAME1 NAME2` | Straight-line distance in km. Quote names with spaces. |
| `nebo_alert watch [NAME[, filter, ...]]` | Pick home (the settlement to watch for), then poll the threat sources (neptun.in.ua, mapa.ua) every 30 s and show the nearest threats, redrawn live, until Ctrl+C. A threat that will reach you within 5 min turns red and the terminal beeps (once per threat, at most once per 5 min). |
| `nebo_alert heatmap [--minutes 5] [--top 10]` | Poll the threat sources for 5 min, then show the 10 cities with the most threats coming their way and around them. |

In a terminal, when the tree does not fit the screen (or `locate` is
run without a name), an interactive search opens: type to narrow the
tree, arrows to walk it (→ opens, ← closes), Enter to pick, Esc to
quit. `distance` and `watch` open it for a name that is ambiguous.
Piped output is always printed in full.

## Data

Settlement data © [OpenStreetMap](https://www.openstreetmap.org/copyright)
contributors, available under the Open Database License, downloaded from
[Geofabrik](https://download.geofabrik.de/).

Threat data from [NEPTUN](https://neptun.in.ua/) and
[mapa.ua](https://mapa.ua/): volunteer projects that aggregate public
monitoring channels; positions are approximate.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) (how) and
[AGENTS.md](AGENTS.md) (technical rules).

## License

GNU General Public License v3.0 — see [LICENSE](LICENSE).
Authors — see [AUTHORS.md](AUTHORS.md).
