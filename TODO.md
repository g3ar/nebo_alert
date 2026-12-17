# TODO — ideas and features for later

Things we agreed to postpone. Not a plan, not a promise — a parking
lot. When an item is picked up, move the decision into `SPEC.md`
and remove it from here.

## Secrets
- [ ] Load `.secrets` into the environment at startup if the file
      exists (e.g. python-dotenv, not overriding variables already
      set): pipenv reads only `.env` by itself. Do it together with the
      first threat source that needs an API token.

## Gazetteer
- [ ] Alternative map source if Geofabrik stays slow (~1 MB/s per
      connection): geo2day.com has a full Ukraine extract, but its
      boundaries are its own cut and its maintainer is unknown —
      compare speed and contents (Crimea!) before switching.

## Watch
- [ ] Output of `watch` without a terminal (a systemd service, nohup,
      output to a file), where the live table can't redraw in place.
      Options: a line per event (a threat enters or leaves the radius,
      a source error, a rejected observation) — preferred, silent outside
      attacks; a snapshot of the nearest threats once a minute; nothing
      until there are alerts. Decide after the interactive mode works.
      The beep needs a way out there too (the terminal bell is gone).
- [ ] Ballistic signal: beep on any ballistic report for the home
      region or community, without waiting for a track (there is none
      to see).
- [ ] Radar beside the table on the live screen: home in the middle,
      rings at 50/100/300 km (zooming in when threats are close), each
      threat a dot with an arrow where it flies, coloured as its row,
      fading with the age of its news; drawn with Braille cells (2x4
      dots each), no new dependency; hidden in a narrow terminal.
- [ ] Strike history: where threats hit (their actual targets), kept
      in its own table of the same database. Worth it three ways: for
      the calculations (targets hit before say where the next threats
      are likely aimed, so the risk for home), for analysing attacks
      later, and as a record for a tribunal.
- [ ] Sources disagree on where one threat is: mapa.ua and NEPTUN put
      the same drone ~10 km apart at the same moment, and a line
      through both sources' points jumps, so the course flips between
      "to you" and "46 km off". Maybe measure the motion from one
      source (mapa.ua: it always gives a heading and its points move).
      Collect more data first.
- [ ] Group the units of one mapa.ua group (ids `<group>_u0`, `_u1`:
      two cruise missiles flying together) into one row, "cruise ×2"?
