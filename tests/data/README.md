# Test data

`sample.osm.pbf` (~30 KB) is a piece of the real OSM map of Ukraine
(Geofabrik extract of 2026-12-16), so that `tests/test_gazetteer.py`
can run the whole `nebo_alert init` without the 850 MB download.

What it holds:

- boundary relations: Ternopil region, its Kremenets district with all
  8 communities, the Ternopil district (where the region's centre is;
  no communities), Crimea and the Simferopol district, whose centre
  has no admin code — the case `osm.py` rescues;
- of each relation only its tags and its `admin_centre` member: the
  reader needs nothing else, and the full member lists (thousands of
  border ways) would make the file megabytes;
- settlement nodes (`place=*`): those of the Kremenets district, those
  without an admin code inside its bounding box, and the centres the
  relations name; tags as in OSM, no editor metadata.

To cut it again from a fresh map, read the map with pyosmium
(`osmium.FileProcessor`): keep the relations above by their `katotth`
code (region `UA61…`, districts `UA6102…`, `UA6104…`, Crimea `UA01…`,
Simferopol district `UA0116…`) with only their `admin_centre` members,
then the nodes listed above, and write them with `osmium.SimpleWriter`.
The tests check counts (5 towns in 8 communities; villages are
left out by the reader): if a fresh
map changes them, update the numbers.
