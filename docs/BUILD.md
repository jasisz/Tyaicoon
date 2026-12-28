# Build a district

[Home](../README.md) · [Research a city](RESEARCH.md) · [Scene format](SCENES.md) · [Package and deploy](DEPLOY.md)

Starting with a place name? Follow the [research guide](RESEARCH.md) first to choose a small extent, find a map and record its terms.

## 1. Put the area beside its source

Create a directory outside the checkout for your input. Save a small, uncompressed OpenStreetMap XML extract there as `district.osm`. Include the referenced nodes, ways and multipolygon members, even when they fall beyond the boundary. The district builder reads this XML locally. It does not import a PBF or fetch a missing street.

Save an `area.json` in that directory. The numbers below are an example window. Replace them with your extract's bounds and record its actual snapshot date.

```json
{
  "id": "my-district",
  "title": "My district",
  "bbox": [-2.001, 38.999, -1.999, 39.001],
  "osm_file": "district.osm",
  "source": {
    "name": "OpenStreetMap contributors",
    "url": "https://www.openstreetmap.org/copyright",
    "license": "ODbL 1.0",
    "date": "2026-01-01",
    "status": "Observed"
  },
  "traffic": true,
  "tile_size_m": 125
}
```

- Give each area a unique lowercase ID with letters, digits and hyphens. Builds with the same ID share an output directory.
- Coordinates are WGS84 decimal degrees in **west, south, east, north** order. Keep the window small and on one side of the antimeridian. Distances use a local approximation centred on the area.
- Paths in the profile resolve from the profile's directory. The `city` launcher resolves command-line paths from the repository root. Absolute paths work everywhere.
- `Observed` describes the origin of the map. A tagged height can still be estimated. For invented maps, use `Synthetic` and your own source details as in [Orchard Grove](../examples/orchard/area.json).

## 2. Compile and check

Run these commands from the repository root, substituting your actual path.

```sh
./city build /path/to/area.json --tiles --preview
./city verify my-district
./city verify my-district-tiles --against my-district
```

The first build writes both outputs under `generated/`. To use another directory, pass `--output /path/to/builds`. For subsequent commands, give the path to the specific scene directory. Use a dedicated output folder for each bundle. Re-exporting replaces its manifest and prunes superseded tile files.

### What changes when you edit a file?

The stages track configuration values, code, files and upstream results. Changing the tree positions invalidates the XML-dependent work. Changing a tower cap only affects stages that use the architecture catalogue. Compare the `hits`, `runs` and `stages` entries of `stages.json` after two builds. Timing data and the local cache path can vary. Compare the scene hash in `sources.json` for content identity.

A repeated `--tiles` build checks the contents of the existing render, properties and fact files before reusing them. Keep the output directory between runs. A changed model or terrain window can rebuild just the affected tiles. Large batches of changed tiles are compressed and written in parallel. Builds targeting the same district directory run one at a time.

Stage-cache entries written before entry ids covered the stored contents are not read: the first build of every district after that update runs cold once.

Compiled landmark models and settled overlaps survive engine edits. Each is keyed by its inputs, the runtime and the code within reach of its recipe: the recipe's module and everything that module imports, at any depth and inside functions too. An edit elsewhere in `harness/` keeps them, and checkouts that use one cache share them. Stages, tiles and facts still depend on the whole engine. To keep a recipe's reach short, take `Model` from [landmark_model.py](../harness/landmark_model.py), not from `architecture.py`. A recipe depends on the whole engine if a module within its reach imports anything beyond `collections`, `functools`, `itertools`, `math`, `numpy`, `re` and `shapely`, opens a file or uses `random`, or if the recipe comes from outside `harness/`.

If a file of the engine changes while a build runs, that build finishes with the code it has loaded: from then on it stores nothing, and it reads only models whose key was already known when the file changed. After a successful build the model, tile and fact receipts used longest ago are removed while all of them exceed 2 GB. Those the build has used always stay. `./city municipal stages prune --dry-run` shows what would go, and `--cap BYTES` sets another limit.

When models are missing and compiling them takes more than half a second, a few processes share the work: half of the processors, at most 4. `--model-workers N` sets another number, and 1 keeps all of it in the main process. The output is the same with any number. Each worker takes about 50 MB of memory plus the model it is at. Only recipes that do not depend on the whole engine (see above) go to a worker. If a worker dies or the engine is edited, the main process compiles the rest and says so. The code is in [model_workers.py](../harness/model_workers.py).

Use `--no-stage-cache` to recompute stages, models, tiles and facts without reading or updating build receipts. Use `--cache` or `CITY_CACHE` to select an external directory you own. The defaults are `~/Library/Application Support/Tyaicoon/sources` on macOS and `$XDG_DATA_HOME/tyaicoon/sources` on Linux, falling back to `~/.local/share/tyaicoon/sources`. Intermediate data lives under `.stages/`. Keep the cache local and separate from any files you publish.

### Smaller tiles

Every tile carries the whole outline of every ground parcel near it, and a terrain window over everything it owns, however far a street runs. The area option `trim_tiles` leaves out what the tile cannot show. It is off by default.

```json
"trim_tiles": true
```

A tile then has only the parcel vertices its own square and the 100 m around it need, and no terrain far from its square and its content. Nothing is moved or rounded: the fill inside that window is the same, every vertex stays in at least one tile, and `verify --against` joins the pieces and compares them with the scene as before. Large parcels, small tiles and long streets gain most. In 1.8 × 1.8 km of a city centre from OpenStreetMap the render files shrank by 9% of their gzip size at 500 m tiles and 24% at 125 m.

The build writes the same tile format with two additions, described in [the scene guide](SCENES.md#trimmed-tiles). A viewer older than the option cannot build the distant views of a trimmed bundle. Baked parents must be baked again. Implementation: [harness/tile_trim.py](../harness/tile_trim.py).

`"binary_tiles": true` goes further and writes the render file of each tile in a [binary format](TILE-FORMAT.md) instead of JSON, trimmed as above. It is off by default. Mesh coordinates are kept to 0.1 mm, ground parcels and trees to 1e-7 degrees (11 mm), everything else exactly, and the build compares every tile with the scene. It helps most where tiles hold hand-made models. Publish `.ctb` files under a content type your host compresses ([Serving](TILE-FORMAT.md#serving)). Only viewers at least as new as the option open such a bundle.

### Fewer files to publish

Static hosts limit the number of files of one site (Cloudflare Workers static assets: 20,000 per version), and every leaf is two files. A large area of small tiles is mostly woods, fields and water. The area option `tile_packs` joins the leaves without buildings or architecture into packs. It is off by default.

```json
"tile_packs": {"block": 4, "max_bytes": 2097152}
```

`block` caps a pack at that many tiles each way (4 × 4 here) and `max_bytes` at that many uncompressed bytes. These are the defaults, and `true` takes both. A block over the byte cap becomes several packs. A leaf larger than the cap, a leaf with no neighbour to join and every leaf with buildings stay single files. The render files and the properties files of the joined leaves go to separate packs, because a view needs only the first. The render packs of [binary tiles](TILE-FORMAT.md#packs) are binary too.

The viewer downloads and holds a whole pack even when it needs one of its leaves, so the cap is what a phone pays for that one leaf. Packs suit small tiles: at 125 m a pack of 2 MiB usually holds a whole block, at 500 m only a few leaves. Packs trade bytes for files. On a synthetic city at 500 m a phone downloaded 9 to 25% more tile bytes for whole views, so leave packs off there unless the file limit leaves no choice. At 125 m one whole view needed 9% fewer, but a flight across the city 41% more, because packs bring neighbours the camera never shows. To compare, copy a built bundle, run `python -m harness.tile_packs pack <copy>` on it (`unpack` reverses it), and give both preview URLs to `node game/scripts/check-tile-packs.mjs --bundles "off=<url>;on=<url>" --cam <view>`. It reports load time, bytes and peak memory on the phone profile.

Packing is the last step of a `--tiles` build, after the round trip has been verified. The build then checks every packed file against its name again. The next build unpacks first, so the tile receipts above still apply. Bundles built without packs load as before, with no rebuild. The viewer must be at least as new as the option. Format and readers: [harness/tile_packs.py](../harness/tile_packs.py) and [game/src/tile-pack.js](../game/src/tile-pack.js).

## 3. Add detail when you have evidence

### Terrain

Ground defaults to a flat synthetic surface at zero metres. Set `elevation_m` for another constant height, or supply `terrain_file` with a grid that matches the exact area bounds. The file takes this form.

```json
{
  "bbox": [-2.001, 38.999, -1.999, 39.001],
  "columns": 3,
  "rows": 2,
  "elevations": [8, 8, 9, 7, 7, 8],
  "source": "Illustrative slope",
  "datum": "Local metres"
}
```

Rows run north to south and samples within a row run west to east. All values must be finite. Record credits and terms for a real grid in the area's `sources` array. The SVG draws a flat diagram even when the JSON contains relief.

For local point clouds follow [the LiDAR workflow](FIELDWORK.md#2-measure-the-ground-and-roofs). Use `./city qa ID-tiles --against ID --require terrain` to check the resulting tile boundaries. Add `--max-ground-gap METRES` when you need an explicit limit on interpolated ground. A seam check can pass even if the source datum is unknown or a whole bank was interpolated.

### Trees and reviewed gaps

Start with mapped trees. For inventory records, install `requirements-city.txt` and use [match_inventory](../harness/tree_inventory.py) in a local adapter. Pass the mapped features, pairs of coordinates and attributes, a projection in metres and the local record ID field. Only reciprocal neighbours within 4 m with a 1 m margin on both sides are joined. Review ambiguous IDs and keep local species codes, dates and provider rules with the adapter.

To populate unobserved woodland, set `"woodland_fill": true` and `"woodland_origin": [longitude, latitude]` in the area profile, using the same numeric origin in adjacent districts. Start with resolved land cover that excludes roads and buildings. A stride of 1, 2 or 3 in `woodland_stride` thins the same synthetic 9 m grid. A component containing observations is left alone unless its cover ID appears in `sparse_woodlands`. Sparse fill keeps 9 m from observations and 2.5 m from edges.

Use `tree_clearance` for reviewed conflicts, for example `{"street-id":["tree-id"]}`. Only trunks that still intersect that ground street are withheld. Bridge and tunnel reviews require separate evidence. These optional passes exclude points inside building and water polygons. Inspect `metrics.vegetation` and the game, including both banks and neighbouring tiles. Keep observed locations in the inventory.

### Airfields

Add an `airfield` block to the area profile to paint the mapped `aeroway=runway|taxiway|apron` features into the ground raster. It adds no geometry or draw calls, and an area without the block builds exactly as before.

```json
"airfield": {"taxiway_width_m": 18, "apron_cover": "concrete", "markings": true,
             "displaced_thresholds_m": {"WAY ID": [300, 0]}}
```

With `markings` the harness derives ICAO Annex 14 paint from the mapped centre lines. Every item is `Derived`, and its `markingRule` property says which rule drew it:

- a dashed centre line, side stripes and threshold bars on each runway;
- the designator at each end, read from the runway `ref` (`09L/27R`). The number at an end is the one whose heading is nearer that end's landing direction, so the order of the ref and the drawing direction of the way do not matter. The 9 m characters come from a small built-in outline font and stand 12 m beyond the threshold bars, the letter nearer the threshold. A missing or single `ref`, or one more than 45 degrees off the way's bearing, paints none;
- on paved runways of at least 1,200 m, the aiming point and the distance-coded touchdown zone, sized by the tables `AIMING_POINT_TABLE` and `TDZ_PAIRS` in [airfield.py](../harness/airfield.py). The touchdown zone has a group of 3, 3, 2, 2, 1, 1 stripes per side at every 150 m (shorter runways use the first positions of a shorter sequence), each 22.5 x 1.8 m with 1.5 m between neighbours, and leaves out the position at the aiming point. Shorter paved runways get designators and bars only, where they fit (see below);
- a displaced threshold, from a way tagged `runway=displaced_threshold` that overlaps a runway end (or continues it), else from `displaced_thresholds_m`. The threshold bars, designator, aiming point and touchdown zone move with it, and the displaced stretch gets a transverse bar and arrows;
- on taxiways a yellow centre line and, at each `aeroway=holding_position` node within 400 m of a runway, pattern A hold bars: two solid lines on the side away from the runway and two dashed lines on its side. The 0.15 m lines of the standard are drawn 0.3 m wide, for the 0.625 m texel of the ground raster.

Junctions are drawn without a `markings` switch. At every junction of taxiways with each other and with a runway the inner corners get a paved fillet and small enclosed pockets of grass between branches are filled, all as one `airfield-fillets` parcel (`Estimated`, below the runway, apron and paint, never covering them). The default fillet radius is 0.75 times the width of the wider taxiway (17 m for 23 m): Annex 14 section 3.9 sets the wheel clearance on curves, not a radius, and fillets of 15 to 35 m are usual at code C and D airfields. A wedge under 20 or over 170 degrees gets none, a pocket over 1,000 m2 stays grass, and a branch shorter than twice the fillet shrinks it. The fillets are analytic corners, so two parallel taxiways that only run close are never bridged. A fillet is the same pavement as what it joins: of the asphalt and concrete parcels it touches, it takes the cover with the larger area (a corner beside a concrete apron is concrete, whatever the taxiway's own surface), so there is one parcel per cover (`airfield-fillets`, `airfield-fillets-concrete`); a high-speed exit keeps its taxiway's cover. A pocket is only a gap between pavements: an inner ring of a mapped apron (an island the map leaves unpaved) is never filled. A turn arc is not drawn where a third way already follows the curve within 2 m. Set `fillet_radius_m` (0 turns them off), `pocket_max_m2`, or `"fillets": false` to keep an area's old pavement.

With `markings`, where centre lines meet at more than 30 degrees and no branch is already a mapped curve (a bend of more than 10 degrees within 40 m), the yellow line gets a turn arc tangent to both lines (`airfield-taxiway-turn-arcs`, `Derived`). Its radius is `turn_radius_m` or 1.25 times the taxiway width, concentric with the default fillet, shortened to half the straight length of the shorter branch. At a runway the threshold is 10 degrees, and arcs lead on and off in both runway directions, tangent to the runway centre line; the straight taxiway line stops at the runway edge and wherever the arc replaces it up to the tangent point, and yellow is cut away wherever it would lie over white paint. Where the map draws the turn arcs itself nothing is added. Straight yellow lines elsewhere stay. The yellow centre line and its arcs are drawn 1.25 m wide (two texels of the 1.6 px/m raster of a merged city): a 0.6 m line swings between 30 and 80 percent coverage along a curve or a diagonal and breaks into dots. The runway centre dashes and side stripes keep the standard's 0.9 m. These widths are fixed and do not follow the size of the area. A scene built and played on its own, wider than 1,280 m, is rasterised more coarsely (min(1.6, 2048 / extent) px/m, `tileInfo` in game/src/tile-build.js), and its thin lines may bead; an area that is only ever built that way can set `airfield.raster_px_per_m` to its density, which makes the yellow line two texels and the white lines 1.44 texels wide. It does nothing when absent. Threshold bars, touchdown stripes and numerals keep the standard's sizes and are only as sharp as the raster. In the game, airfield pavement parcels are also stroked underneath the exact fills (`AIRFIELD_BLEED_PX`, at most 0.7 m wide on the ground, in `game/src/land-cover.js`), so the shared edges between same-cover parcels leave no faint seam.

What gets paint: only paved runways (surface absent, `asphalt`, `concrete` or `paved`); grass, dirt, gravel and similar get the surface and nothing else. A runway drawn as a closed way is an area and gets its surface only. Each marking is left out where it does not fit with clearance between the thresholds: the threshold bars need `2 x (6 + 30)` = 72 m, the two designations need their heights (the first bar at 6 m, 30 m of bars, 12 m gap, then 9 m of character, scaled with the width) plus the 12 m clearance to the centre line, about 126 m for a 30 m wide runway, and the aiming point and touchdown zone need 1,200 m. The headings of a runway's ends are read over the first and last 50 m, so a small jog at an end node does not turn the numerals. The threshold bars stand on a straight chord from the threshold in that same heading, and each stripe of the aiming point and touchdown zone on the chord of its own stretch of centre line, so a way that bends slightly gets the same paint on both sides of its centre line (the two sides are mirror images by construction, not offsets of the way, which can come back in parts). The centre dashes and the long side stripes follow the way itself, and every part of an offset that comes back in parts is drawn. `displaced_thresholds_m` must map way ids to two non-negative numbers, `[first end, last end]`; anything else stops the build with an error naming the key and the way.

Fillets and pockets apply to every area with an `airfield` block, also with `markings` false. Adding or upgrading the harness therefore changes existing airfield areas: they gain fillets, the right-hand side stripe is drawn (it was missing), the centre line starts after the designations (60 m from the end without them), the yellow line is 1.25 m, and runway paint follows the rules above.

Stand paint, with `markings` and unless `"stands": false`: apron taxilane (`aeroway=taxilane`, 15 m wide by default, `airfield.taxilane_width_m`) pavement and yellow centre line; for each `aeroway=parking_position` a yellow lead-in line from the taxi centre line to the stop position, a stop bar across it (4 m) and the stand number beside it. A mapped way gives the stop position (its end farther from the taxi lines, `Observed`), the heading (its last 8 m) and the lead-in line (its last 100 m); a node or a small area gives a position only: the heading is derived toward the nearest terminal face within 120 m, else away from the nearest taxi centre line within 200 m (`Derived`), the lead-in is the run back to that line (`Derived`, `Estimated` where no line is in reach: 30 m); a stand with neither takes a heading from its neighbours or a default and is never dropped (see Airfield objects, Stands); a stand mapped as a closed way is an area and gets its heading from its long axis. The number is the `ref` in capitals, at most five characters (`12`, `5A`, `101L`), in the stroke font of the runway designators extended to A to Z. It stands 7 m high, 4.4 m wide per character with a 1.25 m stroke (two texels of the 0.625 m ground texel; 5.5 m by 1 m was soft in the game at 40 m), on the right of the lead-in line a lane's half width and 2.5 m from the taxi line, else on the left, clipped to pavement and clear of every other stand's lead-in; a second try at 0.7 of the size, else it is left out and counted. Not painted yet: stopways and blast pads, service-road edge lines, curved lead-in lines. Check a 9 m numeral (about 14 texels high in a leaf) at the scale the player sees: it is crisp at the leaf raster density of 1.6 px/m, soft at 1 px/m and unreadable at 0.5 px/m or less, which the HLOD parents use only at the distances where it is a few pixels high anyway.

### Lights and PAPI

An area with an `airfield` block also gets the runway, taxiway and approach lights and the PAPI, unless `"lights": false`. The `airfield-lights` stage ([airfield_lights.py](../harness/airfield_lights.py)) writes one compact row per light (`airfield_lights` in the scene, see [SCENES.md](SCENES.md#district-features)); the game draws all of them as a single point layer after dusk. Nothing is added to the scene without the block, so `harbor` and `orchard` build with the same hashes.

Config keys, all inside `airfield`, checked at build time with one error naming the key: `lights` (true or false, or 1 or 0; false and 0 turn the stage off), `papi_deg` (glide path angle of rule-built and untagged units in degrees, 0.5 to 10, default 3.00), `papi_units` (2 or 4, default 4), `lit_min_length_m` (default 1,200). Every rule is a constant at the top of the module.

Sources, in this order. Mapped `aeroway=navigationaid` nodes and ways with `navigationaid=` `rwe`, `rwc`, `rwt`, `tdz`, `txe`, `txc`, `als` or `papi` are `Observed` for their position (a way is a row: lights are placed along it at the rule spacing of its kind). A mapped light belongs to the runway or taxiway whose pavement or edge strip it stands on (a runway's centre line within half its width plus 8 m, from 25 m before its start to 25 m after its end; approach lights within 40 m of the extended centre line beyond a threshold; PAPI within 60 m of the edge; taxiway lights within half the width plus 15 m); a light that stands on none is still drawn and counted in `notNearARunway`. Where a kind is mapped, its rule is off over the stretches within 2.5 spacings of a mapped light of that kind (per runway edge, runway, runway end or taxiway), and off altogether where such stretches cover 80 percent of the part of the way inside the area; mapped centre line lights (`txc`) do the same for the edge rule of their taxiway. A threshold row is one unit: three mapped threshold lights at an end replace it; mapped PAPI units replace the rule PAPI of that end. A rule light within 2 m of a mapped one of the same kind is dropped. Two lights of one kind within 1 m of each other are one fixture, whichever way they came (two mapped nodes on one lamp, a mapped light and a rule light): the layer is deduped once, where its rows are made, the better position status (`Observed` first) and the lowest id staying, and `dropped` counts them as `within 1 m of the same kind`. The scene, its tiles and its far set are therefore one list, and the tile export, which dedupes again for windows that overlap, finds nothing to remove in a single area's layer. The rules (`Estimated`) apply to a lit runway: `lit=yes`, else 1,200 m or longer (the runway is then `Synthetic` as to lighting). Like the paint, the rules light only a paved runway way of 100 m or more: grass and dirt, a closed way (an area) and a scrap of a way get no rule lights (the summary lists `noRules` with the reason), and a taxiway lit by rule must be paved; mapped lights are kept whatever the surface. Rule lights never stand on a building or on water of the scene, nor on the pavement of another runway (a crossing runway's edge and approach lights stop at the crossing); each skip is counted in `dropped` of the summary. Lights are clipped to the area, so every row has the tile of its square; the manifest's `airfield_lights.unplaced` counts any that do not (the game never reads the unplaced file).

| Light | Rule | Colour (seen from each direction along the runway) |
|---|---|---|
| Runway edge | every 60 m, both edges, 1 m outside the pavement | white; yellow over the last 600 m (the last third on a shorter runway); red toward the approach on a displaced stretch |
| Runway centre line | every 30 m, runways of 1,800 m or more | white; alternating red and white from 900 m to 300 m before the end, red in the last 300 m; none on a displaced stretch toward the approach |
| Touchdown zone | a barrette of three lights each side of the centre line every 60 m over the first 900 m of each landing direction (Annex 14 allows 30 or 60 m), not past the middle of the landing stretch; runways of 1,800 m or more (about 90 lights a direction) | white, landing direction only |
| Threshold and end | a row across each end, every 3 m | green toward the approach, red toward the runway; a displaced threshold has a green row at the threshold and a red row at the physical end |
| Taxiway edge | every 60 m on straights, 15 m on curves, for taxiways that join a lit runway | blue, from every side |
| Taxiway centre line | mapped only | green, from every side |
| Approach | on the extended centre line before each threshold of a lit runway: 420 m at 60 m with one bar at 300 m, or 900 m at 30 m with bars at 150 and 300 m from 1,800 m | white, from the approach side only |
| PAPI | four units, 15 m from the runway edge on the left of an approach, 9 m apart, at the aiming-point distance (300 m, 400 m from 2,400 m) from the threshold, on lit paved runways of 1,200 m or more | white above the unit's angle, red below it |

The four units of a 3.00 degree path switch at 3.50 (the unit nearest the runway), 3.17, 2.83 and 2.50 degrees. A pilot on the path sees two white and two red, above 3.50 four white, below 2.50 four red; at 3.3 degrees three white and one red, at 2.7 one white and three red. Mapped units form a row when they stand beside one end of one runway on one side of it, within 30 m of each other across the runway and 40 m of the first unit along it, so two rows on the two sides of an end stay two rows. Mappers usually put one `navigationaid=papi` node on an installation, not one per unit, so a mapped row of fewer than `papi_units` nodes (default 4; 2 for an APAPI) is an installation marker and is built out to the standard row: a single node is the centre of the row (a choice: the node marks the installation, not its first unit), nodes that span 18 m or more are the extent of the row (the units are spread evenly between the outer ones), nearer ones are one installation at their centroid. The row is perpendicular to the runway, 9 m apart, the inner unit no closer than 15 m to the runway edge (the row moves outward when it would be), the unit nearest the runway at the highest angle. Built units have `Derived` positions (from an `Observed` installation) and `Derived` angles unless tagged; the summary says `built` and from how many nodes. Four or more mapped nodes are used as mapped. `airfield.papi_units` (2 or 4) sets the size of the built rows and of the rule rows. A mapped row is ordered from the runway outward; its `papi:angle` (or `angle`) tag is read as the glide path angle (`Observed`), else `papi_deg` (`Derived`). The runway length rules allow 1 m of tolerance, so a runway mapped 1,799.9 m long counts as 1,800 m. A displaced threshold moves the threshold row, the approach lights, the touchdown zone and the PAPI to the displaced threshold.

Each row keeps a status (`Observed`, `Derived`, `Estimated`) and the build prints and records the counts per kind, per status and per source (`metrics.airfield_lights`, including what was dropped and which PAPI rows are mapped).

In the game ([airfield-lights.js](../game/src/airfield-lights.js)) the lights of all loaded leaf tiles are one `THREE.Points` object with one shader: one draw call whatever the airfield. The colour toward the camera comes from the side of the light's axis the camera is on; a PAPI unit is white when the camera's elevation angle from the unit is above its transition angle and red below it, over 0.05 degrees, and is seen only from the approach side within 10 degrees either side of the approach course. `lightLook` in the module is the same decision in JavaScript and is unit-tested. A light is drawn 2 to 2.4 pixels at least (PAPI 4) and at most 10 to 24 pixels, so a runway reads from a few kilometres and a taxiway junction does not blow out. Limits:

- The lights follow the clock's night factor, as street lights do: off by day (real runway lights are often on by day), full from dusk. The street-light switch in the interface does not turn them off.
- Far set: the lights an airfield keeps in the always-loaded part of the scene (`scene.json`, `airfield_lights.far`) so that they stay when the game shows its leaf tiles as parents: PAPI, thresholds and runway ends, approach lights, every runway edge light, every 2nd centre line and 3rd taxiway edge light, at most 600 rows (about 40 KB as JSON, 10 to 15 KB gzip) per airfield, thinned in steps above that (the build summary prints `airfield N far set: ... thinned to step S`). The touchdown zone and taxiway centre line stay with the leaf tiles. The game draws the far set at night whatever tiles are loaded, in the same draw call, and the leaf tiles add only the other rows: nothing is drawn twice and nothing changes when a leaf loads. When windows are joined, one far set per airfield is built from the joined rows after duplicates (one kind within 1 m, here between windows) are removed. See docs/SCENES.md.
- Per device: `airfieldLights` in `device-profile.js` caps the lights drawn (12,000 on `high`, 4,000 on `low`, 1,500 on `minimal`); a device that cannot draw all keeps the PAPI, then thresholds, runway edge, approach, taxiway, centre line and touchdown zone lights in that order, and thins the first tier that does not fit row by row: a row is one kind along one axis within a 20 m strip (each runway edge, each taxiway edge, each column of a touchdown barrette), every k-th light of each row stays and the last one too, so both sides of a runway thin alike and the gaps stay even. PAPI and threshold rows are never thinned. `?airfieldLights=N` overrides the cap (0 turns the layer off; at most 50,000). The cost is bounded by the loaded leaf tiles, not by the size of the city.
- Lights live in leaf tiles only: a parent (HLOD) tile and the base layer carry none, so a distant airfield shows no lights until its leaves load. Fog and haze are not applied to the points.
- Not modelled yet: the airport beacon, apron floodlights, stop bars, runway guard lights, PAPI for 2-unit APAPI rows built by rule (mapped rows of 2 are read), glare and bloom.

### Airfield network

An area with an `airfield` block also gets the taxi graph of its airfield, unless `"network": false`: the `airfield-network` stage ([airfield_network.py](../harness/airfield_network.py)) turns the mapped `aeroway=taxiway` and `taxilane` ways, the runway centre lines and the stand lead-in lines of the [airfield objects](#airfield-objects) into nodes and edges, reusing the paint stage's own turn arcs and lead-off arcs (`_junctions` and `_turn_arcs` in [airfield.py](../harness/airfield.py)) so that the graph lies on the yellow line. It writes `airfield_network` in the scene (the contract is [SCENES.md](SCENES.md#airfield-network)) and the report `metrics.airfield_network` (counts, `components`, `stands.unreachable` with the reason of each, `exits` per runway end, `holds` mapped and synthetic and why one was not made, `deadEnds`, `lengthM`, `arcs` matched against the paint, `cusps` (vertices of an edge shape that turn back by more than 120 degrees; 0 is the rule), `edgesSkipped` (duplicate edges, closed ways split or too short), `headingMismatch` (stands whose approach runs against their heading) and `exitsBacktrackOnly` (runway ends none of whose exits reach the apron without the runway)). The build prints one line per airfield and, with `--tiles`, its size in `scene.json`. A stand that no runway reaches (by the router's own rules, turn limit included) is a data problem and is shown, not hidden. The block is packed (columns, no lengths, no source strings; see SCENES.md) and the game converts it to world metres when it loads the network.

Config keys, inside `airfield`, checked at build time: `network` (true or false), `id` (the airfield id when the map has no ICAO code: letters, digits, `.`, `_`, `-`), `hold_distance_m` (10 to 200, the distance of a synthetic holding position from the runway centre line; default by runway length, ICAO Annex 14 Table 3-2: 75 m for 1,800 m or more, 60 m from 1,200 m, 40 m from 800 m, 30 m below), `synthetic_holds` (true or false). Holding positions are mapped when `aeroway=holding_position` is on the taxi line, and synthetic otherwise, for a taxiway that meets a runway at 45 degrees or more and runs at least the hold distance clear of the next junction; they are in the network only, the paint stage paints the mapped ones. The airfield id is the aerodrome's `icao` tag; with none, `local-<kind>-<osm id>` of the aerodrome, else of the lowest runway or taxi way, which is stable across windows. Debug view in the game: `?airfieldNetwork=1` (see [game/README.md](../game/README.md)).

### Airfield objects

An area with an `airfield` block also gets what stands on an airfield, unless `"objects": false`: the control tower, windsocks, jet bridges, floodlight masts, the perimeter fence and the ground vehicles parked at the stands. The `airfield-objects` stage ([airfield_objects.py](../harness/airfield_objects.py), with [airfield_features.py](../harness/airfield_features.py) for the roles of the mapped objects and [airfield_stands.py](../harness/airfield_stands.py) for the stands) writes one compact row per object (`airfield_objects` in the scene, see [SCENES.md](SCENES.md#district-features)); the game draws each tile's objects as one merged mesh. Nothing is added to the scene without the block, so `harbor` and `orchard` build with the same scene hash as before (`stages.json` lists one more stage). Aircraft are not placed.

Config keys, all inside `airfield`, checked at build time with one error naming the key: `objects` (true or false, or 1 or 0), `equipment_share` (0 to 1, default 0.6), `mast_height_m` (8 to 60, default 25), `mast_spacing_m` (20 to 400, default 60), `stand_class` (the size class of a stand with no evidence: B, C, D or E, default C), `taxiway_width_m`, `taxilane_width_m`, `runway_width_m`, `stand_number_height_m` (2 to 20 m, default 7.0: the one constant paints the number and is named in its provenance note) and `paint_border_m` (0 to 2 m, default 0.6, 0 turns the dark border off). Every number a tag or key supplies must be finite and in its range: a config value outside it is one build error naming `airfield.<key>`, a map tag outside it (a tower `height` of 4500, `building:levels=inf`) falls back to the rule, is `Estimated` and is counted in `dropped`. Every rule is a constant at the top of the module.

Statuses: `Observed` (a mapped position or shape), `Derived` (computed from observed values: a jet bridge's heading, a stand's heading from a node), `Estimated` (a default or a rule from other values: the height of a tower with no `height`), `Synthetic` (invented by a rule and on no map). A row has the status of its position and of its size parameters. Everything synthetic is seeded by a hash of the id of the stand or runway it belongs to, so the same input always gives the same rows, whatever the order of the features and whichever window an airfield falls in.

| Kind | Source | Rule |
|---|---|---|
| Control tower | `aeroway=tower` or `control_tower`, `building=control_tower`, `man_made=tower` with `tower:type=airport_control` | Height from `height` (`Observed`), else `building:levels` x 3.5 m (`Derived`), else 38 m for a longest runway of 2,400 m or more, 30 m from 1,500 m, 20 m below (`Estimated`). A tapered shaft (diameter 0.2 of the height, 4.5 to 9 m) and a glazed cab (0.3 of the height, 7.5 to 14 m) with a roof antenna; the cab is lit at night. Where the tower stands on a building of the scene, the building wins and no tower is drawn (the footprint has its own height evidence and the landmark and roof rules; the summary says so in `towers[].wins`). |
| Windsock | `aeroway=windsock` (`Observed`) | Else one `Synthetic` beside each runway of 300 m or more, level with the touchdown zone (300 m from its first end) and 80 m from the centre line (`WINDSOCK_SIDE_M`), on whichever side is clear: stepping out by 25 m up to 8 times until the spot is off every pavement and building (else counted as dropped); not where a mapped one is within 200 m. An 8 m pole and a 3.6 m orange and white sock, static, drooping 25 degrees. |
| Jet bridge | `aeroway=jet_bridge` ways of 6 to 60 m, or closed ways (areas) whose long axis is that long (`Observed`) | Never invented. The rotunda is the end nearer a terminal; a stand within 40 m of the cab end is a contact stand. A node has no direction and is counted in `dropped`. Jet bridges are never merged by distance (two may share a rotunda). |
| Floodlight mast | `man_made=mast` or `tower` with `tower:type=lighting`, or `highway=street_lamp` with `lamp_mount=high_mast`, within 60 m of an apron, taxiway or runway (`Observed`) | Else `Synthetic` along the edge of each apron of 8,000 m2 or more, 7 m inside it, every 60 m, only where the spot is 35 m or more from every taxi line, 75 m or more from a runway edge (`MAST_RUNWAY_CLEAR_M`) and not between a runway and a taxiway running within 20 degrees of it, 40 m or more from a mapped mast, outside every stand's place and not on a building or water. If more than 24 spots remain they are thinned evenly round the apron, not cut off where the walk ends. 25 m high with four to six lamp banks; the row's heading is the aim of its light pool (toward the nearest stand within 150 m, else into the apron). A mapped high mast is drawn here and removed from the street lighting of the area (within 4 m), so it is not drawn twice. |
| Perimeter fence | `barrier=fence` | Where an `aeroway=aerodrome` outline is mapped, the pieces of a fence whose midpoint is within 30 m of it; else those within 200 m of the airfield pavement. Pieces of 24 m are cut from the start of each way, so ids and positions depend on that way alone, not on the window. One merged panel per piece, not per post. A fence outside the aerodrome zone is not the airfield's (counted in `dropped`). |
| Ground equipment | none: `Synthetic` | See below. |

Stands. A stand is one place however often the map draws it: the node, a short lead-in way and the long outline of the same ref within 25 m are merged (`STAND_MERGE_M`), and a closed `parking_position` way of four or more points is an area: the position is its stop point (35 percent in from the head along the long axis), the heading its long axis turned away from the nearest taxi line, the class its width. Every stand gets a heading, never dropped, in this order (`byHeadingRule` in the summary): the mapped lead-in way (`Observed`); the area's long axis; toward the nearest terminal face; perpendicular to the nearest taxilane or taxiway centre line, nose away from it; the headings of the neighbours; the nearest taxi line at any distance; else north (`Estimated`). A derived lead-in (at most 60 m) is cut back when it would cross another stand's aircraft envelope.

Ground equipment. A deterministic 60 percent of the stands (`equipment_share`, chosen by hash of the stand id) are equipped; class A stands (light aircraft, under 15 m of span) get none. Vehicles park in the equipment area outside the aircraft envelope of the stand's size class, in the stand's frame (ahead of the nose wheel stop, left of the heading), at the first free candidate slot of a priority list: the real service positions (stairs at the forward left door, belt loader at the forward and then the aft right hold), then a row along the head of the stand (3 rows by 4 columns ahead of the nose: baggage train, GPU), then the strips beside the wingtips. A vehicle is dropped only when no slot is free, counted as `<kind> no free slot, mostly <reason>` with the reasons bucketed in `dropBuckets` (lead-in line or stand paint, taxiway or runway, aircraft envelope, building, other); where a jet bridge serves the stand there are no stairs. Keep-out: the aircraft envelope, every stand's lead-in line (1.5 m either side), the painted stand number and stop bar (0.8 m beyond), taxiway and runway pavement, buildings and water, other vehicles, and (where an apron is mapped) the apron. Per apron one fuel bowser (two over 60,000 m2) and an apron bus for a third of the remote stands, chosen by a hash of the stand ids over all the stands of the apron as mapped (not those of the window, so overlapping windows agree); per airfield a follow-me car beside the tower or at the apron entrance, a fire truck in front of each `emergency=fire_station` or `aeroway=fire_station` within 800 m of the pavement, a de-icing truck at each `aeroway=deicing_pad`. Wheel chocks and cones are skipped. The size class comes from `maxspan` or `wingspan` (`Observed`), else a mapped area's width less 6 m, else the spacing to the neighbouring stands' centre lines less a wingtip clearance of 30 percent of the span but at least 2 m (`Derived`; the distribution is `bySizeClass`), else `stand_class` (`Estimated`): A 12 m, B 24 m, C 35 m, D 48 m, E 62 m of span.

Stand paint (land cover, [airfield.py](../harness/airfield.py)): a yellow lead-in line from the taxi line to the stop position with a stop bar, and the stand number (the first `;` token if it is a plain designator such as `12`, `5A` or `101L`; anything else is counted and not painted) in the stroke font beside the line, 7.0 m high (11 texels of the 0.625 m ground texel). On concrete or another light pavement the yellow paint has a dark border (`marking_dark`, 0.6 m each side, cut from the concrete only, never on asphalt).

Scene format (columns `id, lon, lat, kind, heading, p1, p2, p3, status, paramStatus`; `p1` to `p3` mean height, diameter and cab width for a tower, pole height and sock length for a windsock, length for a jet bridge, height and lamp heads for a mast, piece length and height for a fence, the number of carts for a baggage train). Towers and masts are also the airfield's far set in the manifest (at most 64 rows per airfield, always loaded: a tower and 24 masts are about 1.7 KB as JSON on a real airport's data); every other row is in the tile it stands in. Rows are about 70 bytes: a real airport with 175 mapped stands gave 484 rows, 34 KB.

In the game ([airfield-objects.js](../game/src/airfield-objects.js), meshes in [airfield-object-shapes.js](../game/src/airfield-object-shapes.js)) the rows of a tile, and the far set as a tile of its own, are merged into one non-instanced solid buffer and one fence buffer (`mergeTile`): per vertex a position (3 floats, relative to the tile's mesh), a normal (3 signed bytes), a colour from the neutral palette (3 bytes; white, yellow, orange and lime high-visibility, steel; no operator branding), a glow (1 byte), a level (1 byte) and the centre of its object (3 floats): 32 bytes, 40 for a fence vertex. One material is shared by all tiles, and no JavaScript runs per object per frame: the level of detail and the distance cut-off are done in the vertex shader from the distance of each object's centre to the camera (the shadow pass is patched the same way and the far boxes cast nothing). A buffer is rebuilt only when the rows kept for its tile or the ground under them change. A ground vehicle is the full model to 300 m, a box of its footprint to 1,500 m (in the same buffer) and nothing beyond; the fence stops at 4 km and a windsock at 2.5 km; the tower, masts and jet bridges never. Objects stand at the terrain height in scene coordinates (a vehicle on the highest of its centre and ends; a fence piece starts on the ground at its first post and tilts along the slope, so it is not buried on a descent). At night the tower cab windows and the mast lamps glow by the clock's night factor, and masts light the ground: up to `airfieldMastPools` of them (chosen by a hash of the id, not by load order) hand a soft warm-white pool (3,200 K, centred 1.4 mast heights ahead of the mast along its aim, 1.9 heights wide up to 55 m, flat in the middle and soft at the edge, so that neighbouring pools overlap) to the street lighting of the tile they stand in. The engine has no per-land-cover night look, so on `minimal` (0 pools) the apron is lit like any other ground and no tint was added. A mast's lamp banks follow its `p2`. Triangle budget per part and per kind (checked by `game/tests/airfield-objects.test.js`):

| Kind | Parts | Budget |
|---|---|---|
| Control tower | shaft, cab | 170 |
| Windsock | pole, sock | 124 |
| Jet bridge | rotunda, tunnel, cab | 268 |
| Mast | pole, head (2 to 8 lamp banks, 28 + 12 each) | 156 (8 banks) |
| Fence piece | panel | 2 |
| Stairs 300, belt loader 220, GPU 160, bowser 300, bus 240, follow-me 170, de-icer 260, fire truck 280 | one part each | as listed |
| Baggage train | tug 190 and 3 carts of 220 | 850 |

Wheels are 0.78 of the body's nominal radius, dark grey and inset under the body; the bus and bowser have window bands and cab glazing. The far level of a vehicle is a 12 triangle box. Per device (`device-profile.js`): `airfieldObjects` caps the instances kept (3,000 on `high`, 1,200 on `low`, 400 on `minimal`; `?airfieldObjects=N` overrides, 0 turns the layer off, at most 20,000) and `airfieldMastPools` the masts that light the ground (24, 8, 0). A device that cannot draw all keeps the tower, then the masts, jet bridges, windsocks, fence, the vehicles of the apron and last the equipment of the stands, in that order, and thins the first tier that does not fit (the rows whose id hash is 0 modulo k, so a row's fate does not depend on the load order); the tower is never dropped. The cost is bounded by the loaded leaf tiles and the far set, not by the size of the city: one draw call per loaded tile that has objects, plus one for its fence. Measured on the fictional apron of six stands (headless Chrome, Metal, `?perf=1`): 11 draw calls and 6,800 triangles more than the same view with `?airfieldObjects=0` (11 calls, 2,528 triangles), on `high` and on `minimal`; the buffers of that view are 0.67 MB (about 0.11 MB per tile).

Limits:

- Objects live in leaf tiles and the far set: a parent (HLOD) tile and the base layer carry none, so at 3 km only the tower and the masts show.
- A mast that is not in a leaf tile has no ground pool, and masts of a parent tile have none either; the pool is a street lamp pool of an 18 m optical height, not a floodlight pattern. A synthetic mast is never placed within 75 m of a runway, so an apron whose only free edge faces a runway gets few.
- Vehicles do not tilt on slopes (they stand on the highest ground under them), a jet bridge tunnel has no support under it, the sock is static and aircraft are not placed.
- A stand mapped as a node on a taxi line (some GA clusters) gets a heading by rule and its aircraft envelope may overlap its neighbours'; vehicles keep clear of every envelope, but the layout there is only as good as the map.
- Draw calls grow with the number of loaded tiles that have objects, not with the number of objects.

### Buildings

The harness retains a whole building polygon when it intersects the window. It uses a supported `height` tag first, then `building:levels` times 3.2 m, then a size-based fallback. To supply a documented local height, put a `building_overrides` object in your area and key it by an ID from the scene. Each height needs `height_m`, `height_status`, `height_method` and a reference `url`. Include the source terms in `sources`.

For a procedural landmark, start with the [harbor tower](../examples/harbor/architecture.json). The target identifies a mapped feature. The recipe receives its footprint in metres, with the origin at its centroid. Dimensions, colours and anchors stay in the catalogue. The available recipes include tiered towers, domes, heritage blocks, measured volumes, construction sites, street hotels, retail stores and ribbon blocks.

For a simple rectangular hall, use [`gabled_hall`](../harness/gabled_hall.py). The ridge follows the long axis. Try this entry in a copy of Orchard Grove by saving the array as `hall.json` and setting `"architecture_file": "hall.json"` in `area.json`. The eave and ridge heights are measured above local ground. Choose a different recipe for a courtyard or an irregular plan.

```json
[
  {
    "target": "building-osm-way-109",
    "recipe": "gabled_hall",
    "params": {"eave_m": 7, "peak_m": 10, "wall": "#ddc59b", "roof": "#93583c"},
    "evidence": "Synthetic study of a school hall",
    "sources": [{"name": "Orchard Grove", "url": "urn:tyaicoon:example:orchard", "license": "GPL-3.0-or-later", "date": "2026-12-16", "status": "Synthetic"}]
  }
]
```

### Faces that flicker

Parts of a model that share a plane, or lie within a centimetre of each other, flicker when the camera moves. [`./city qa --run flicker`](QUALITY.md#flickering-faces) finds them. The area option `settle_overlaps` sinks the hidden face by 15 mm, or a little more where another face is in the way, under the one that covers it. It is off by default.

```json
"settle_overlaps": true
```

Of two faces a few millimetres apart the one in front stays. Of two in the same plane the smaller stays, as the detail laid on the larger. Nothing in view moves, and models without such faces keep their parts as they were. The sunk face is still there where the viewer leaves the smaller one out, in distant tiles and [detail tiers](GEOMETRY-AUDIT.md). A box with a hollow becomes a mesh, so files grow a little. Not settled are faces of one colour, pairs seen from both sides, round parts and lit boxes, which cover others but stay as they are, and one model against another. Implementation: [harness/model_overlaps.py](../harness/model_overlaps.py).

### Ordinary buildings

Every footprint without an architectural model gets a `fabric` record. It names a renderer **family** (`plaster`, `brick`, `timber`, `panel`, the optional panel designs below, `rendered`, `office`, `hall`, `shopfront`, `service` or `canopy`), a roof, the `rule` that chose the family and the `evidence` behind it. The evidence can be **Observed** (a mapped or supplied wall material), **Derived** (a mapped building type or supplied use), **Estimated** (context, size, form or age) or **Synthetic** (a fallback, nothing known). A fallback rule also sets `review: true`. Rules are data. The built-in set lives in [fabric_rules.json](../harness/fabric_rules.json). A city adds its own in `building_fabric_file`. Area rules come first, then city rules, then the built-in ones, and the first rule that matches wins.

The optional panel families default to a flat roof. Keep the structural fact `wall: panel` even when a local rule estimates a particular design. Without a local rule, a panel wall still selects `panel` and a documented renovation of a residential block still selects `rendered`.

| Family | When to use it |
| --- | --- |
| `panel-balcony` | Projecting balconies above ground-floor windows. |
| `panel-loggia` | Recessed loggias, with a perforated concrete stair screen on taller blocks. |
| `panel-relief` | Patterned concrete balcony fronts on a stepped plan. |
| `panel-tower` | A ten- or twelve-storey point block with one escape stair. Rectangular twelve-storey blocks place it on an end wall and have paired, slightly projecting loggias. Stepped plans keep their mapped returns. |
| `panel-renovated` | A panel block with evidence of a retrofit. Insulation covers panel joints, the stair glazing has horizontal divisions and the loggias are enclosed. Put the local rule before the built-in renovation rule. |

These are estimates of a facade. A storey count alone cannot identify a building series. Mapped wall colour and roof finishes take priority over the defaults.

On five-storey `panel-relief` blocks the tile generator checks for a pair of recessed stairwells.
The plan must be 31–35 m long and 14.4–16.7 m wide. Exactly one long face must step inward
by at least 0.55 m at both quarter points relative to the centre and ends. The two recesses
receive entrances and half-landing windows. Loggias face the other way and the end walls
stay blank. Ambiguous plans keep their usual layout. This is a geometric estimate, independent
of street names, the first vertex and ring direction. For all five families the door height
is measured from the local pavement to avoid stretching doors on exposed foundations.

When a survey records plaster over a panel wall, a city adapter can set `fabric.wall_finish` to `"plaster"` before tiling. This works with `panel-balcony`, `panel-loggia`, `panel-relief` and `panel-tower`. It covers concrete joints and aggregate while preserving the original windows, projecting or recessed balconies, relief and stair screens. Keep the wall and finish facts separate. Plaster alone does not establish that insulation or new glazing was installed.

The render tile carries the finish and `fabric.wall_color`. A mapped `finish.wall_color` still takes priority. The distant shell uses the smooth `rendered` texture with the same base colour. Without a finish the original concrete surface remains.

If both end walls have a distinct paint, set `fabric.gable_color` to a six-digit hex colour such as `"#ad6247"`. At near and medium detail this tints only blank exterior end panels. Windows, stairs and balcony fronts keep their original colours. The tint reuses the main wall texture and adds no texture layers. A mapped `finish.wall_color` overrides both colours. Stepped plans without identifiable ends and distant shells retain the main wall colour.

If a colour repeats across the building, `fabric.balcony_color` paints the opaque balcony fronts at near and medium detail. `fabric.entrance_color` paints the surround behind the door at street level. Both accept six-digit hex colours and yield to mapped wall paint. Separately painted fronts split the wall at sill height to keep the glass clear. They use the existing texture and draw batch. Renovated blocks retain their uniform glazing and integrated panels.

The viewer places windows and balconies along whole straight walls even when a survey divides them into short edges. At street level the building ID and bay determine the glazing pattern. Some stacks are fully enclosed. Others have one or two open balconies, sometimes with a partial windscreen that shares the night lighting of the window behind it. Projecting balconies have a narrow concrete lip. Renovated stacks keep their uniform glazing.

At close range, exposed foundations can have small framed windows clear of the doors. The viewer chooses one estimated porch type for the whole building, including both automatic and supplied layouts.

At near and medium detail the entire entrance bay has a solid ground floor. Stair windows and screens begin above the canopy. A recessed tower stair has a sill at that height. Basement window frames clear both sides of the porch.

| Building | Entrance detail |
| --- | --- |
| `panel-balcony` | Open porch with one windbreak |
| `panel-relief` below eight storeys | Shallow landing with short side walls |
| `panel-relief` from eight storeys | Raised landing with three steps and handrails |
| `panel-loggia` | Two deep concrete side walls |
| `panel-tower` | Wide lobby with a glazed sidelight and a deep canopy |
| `panel-renovated` | Glazed door with a thin metal canopy |

Each entrance checks the ground and the building outline locally. A raised porch can fall back to a low step or just the framed door and canopy. The model has no measurements for ramps, adjacent paths or individual door designs. The porch details share the roof batch. Only the door and canopy remain at medium detail.

For example, a fictional survey in Lindenmere found projecting balconies on five-storey slabs from 1962–1969. A rule in the profile's `rules` array can use that local finding. Placing it after `wall-brick` gives the built-in renovation rules priority. Missing dates and conflicting storey counts leave this rule unmatched.

```json
{
  "id": "early-slabs", "after": "wall-brick", "family": "panel-balcony", "evidence": "Estimated",
  "when": {
    "kind": ["apartments"], "form": ["slab"], "wall": ["panel"], "floors": [5, 5],
    "year": [1962, 1969], "not_finish_differs": [true], "not_floors_conflict": [true]
  }
}
```

A rule reads these facts. A missing fact fails any condition that needs it, so a rule about the year never fires on a building without one.

| Fact | Where it comes from |
| --- | --- |
| `kind` | The mapped building type. |
| `use` | The same in a build and in the [refine pass](REFINE.md), and never the activity stage's own use (it is derived later, from the same map). In this order: **supplied**: `properties.use_hint.use` (an adapter that knows the use of a building, a premises register say, sets `use_hint = {"use": ..., "evidence": ..., "source": ...}` in a stage before `architecture`), else the `fabric.use` the build recorded (below), else the property the refine settings name (`fabric_use_property` and an optional `fabric_use_map`, for scenes built before `fabric.use` existed); then **mapped**: the `properties.use` the build stored, else the use of the mapped `building_type` (`mapped_use` in [osm_activity.py](../harness/osm_activity.py), so a host that sets no `use` still gives rules the mapped use). `unknown` is no use and a building without one has no `use` fact. The supplied use is recorded in the fabric record as `fabric.use = {"value": "residential", "basis": "supplied"}` because a finished scene cannot give it back; the mapped use is not recorded, since it is recomputed from the map. A scene built without a supplied use has no `fabric.use`. The vocabulary is the one in [osm_activity.py](../harness/osm_activity.py). |
| `context` | The zone the building stands in (below), else `default_context`, else `mixed`. |
| `wall` | The mapped `finish.wall_material`, or the wall a [facts file](#building-facts) supplies when its status is at least as good. |
| `finish`, `renovated` | Only from a [facts file](#building-facts): the exterior finish (same words as `wall`) and whether the building was re-clad, insulated or re-rendered since it was built. `renovated` is `true`, `false` or missing; write it as a list, `"renovated": [true]`. |
| `finish_differs`, `floors_conflict` | Derived, always `true` or `false`, so write them as lists (`"finish_differs": [true]`, `"not_floors_conflict": [true]`). `finish_differs` is true when a supplied `finish` names another exterior than the `wall` (a plaster finish over a brick wall) and some rule of the profile takes that finish word (a `finish` condition names it); a finish no rule takes does not displace the wall. `floors_conflict` is true when the supplied `floors` disagree with the scene's own storeys (see [checked records](#check-the-records)). |
| `height_m`, `area_m2`, `floors` | The scene properties. `floors` can also come from a [facts file](#building-facts). |
| `height_status` | The status the build gave the height: `Observed`, `Derived`, `Estimated` or `Synthetic`. A height from a mapped storey count or a size guess is not a measurement; a rule can tell (see the built-in small shop below). A building without the property has no `height_status`. |
| `year`, `era` | `properties.year_built`, which the OpenStreetMap adapter fills from a `start_date` written as a year, month or day (`year_source` links the object), or the year a [facts file](#building-facts) supplies. `era` is the first entry of the profile's `eras` that contains the year. |
| `form`, `depth_m`, `length_m`, `attached` | Computed from the footprint and its neighbours by [building_form.py](../harness/building_form.py). `attached` is true when the footprint shares a wall of at least 2 m with a neighbour, whatever its form, and false otherwise; write it as a list, `"attached": [true]` or `"attached": [false]`. |

The forms carry no regional meaning. `detached` is a small building touching no neighbour. `row` is a small building sharing a wall. `perimeter` shares walls with a larger neighbour or encloses a court (an interior ring), so it is part of a closed block edge. A `slab` is at most 16 m deep, at least three times as long as deep and fills 70 % of its rectangle. A freestanding slab is a `slab`, and so is a slab that touches its neighbours only at its short ends (a chain of slabs end to end): the shape decides, as long as the shared wall is no more than 2.5 times its depth (two end walls). A slab that shares a long side stays `perimeter`. A freestanding building is otherwise a `point` (as wide as long and 25 m or taller), a `big-box` (1,500 m2 or more and at most 12 m high) or else a `block`. A very large, low building that shares walls is also a `big-box`. The thresholds have named defaults and can be changed under `forms`, for example `{"forms": {"slab_max_depth_m": 18, "slab_end_contact_max_ratio": 2}}`.

A short fictional profile for a town called Lindenmere shows the keys. Every key is optional.

```json
{
  "default_context": "mixed",
  "zones": [
    {"context": "estate", "polygon": [[0.0008, 0.0008], [0.0012, 0.0008], [0.0012, 0.0012], [0.0008, 0.0012]]},
    {
      "context": "market", "bbox": [-0.0006, -0.0004, 0.0, 0.0004],
      "note": "Hand-drawn around the market hall and its stalls", "source": "Field notes, 2026-12-01"
    }
  ],
  "disable_rules": ["timber-small"],
  "eras": [{"id": "early", "to": 1939}, {"id": "recent", "from": 1990}],
  "forms": {"slab_max_depth_m": 18},
  "variants": {
    "early-terrace": {
      "family": "plaster", "label": "Early terrace house", "roof": "gabled",
      "palette": ["#d4c3a3", "#c9b79a"], "reference": "Survey photographs, 2026-12-01"
    }
  },
  "rules": [
    {
      "id": "early-terrace",
      "when": {"form": ["row"], "era": ["early"], "height_m": [null, 12]},
      "variant": "early-terrace",
      "evidence": "Estimated",
      "reference": "Street survey of the old quarter"
    },
    {
      "id": "corner-shop", "when": {"use": ["retail"], "area_m2": {"lt": 120}}, "family": "shopfront",
      "evidence": "Derived", "after": "wall-brick", "note": "Placed after the mapped walls, so a mapped wall wins."
    }
  ],
  "areas": {
    "lindenmere": {"default": "mixed", "zones": [{"context": "timber", "bbox": [0.001, -0.001, 0.0015, 0.0]}], "rules": []}
  }
}
```

In `when`, a list means membership (`kind`, `use`, `context`, `form`, `era`, `wall`, `finish`, `height_status`, and `attached` and `renovated` with `true` or `false`) and a pair means an inclusive range with `null` for an open end (`height_m`, `area_m2`, `floors`, `year`, `depth_m`, `length_m`). A range can also be an object with `gt`, `gte`, `lt` and `lte` when an edge must be exclusive. A `not_` prefix (`not_kind`) matches when the fact is missing or not in the list. All keys must hold. Each rule needs an `id`, an `evidence` and exactly one of `family` or `variant`. It can add a `roof` (a mapped roof shape still wins; `"keep"` changes the family and leaves the roof as the fallback would have given it, see [city defaults](#city-defaults)) and a `reference`. A variant gives a family, a label, a default roof and a palette. The wall colour is chosen from the palette by the building's id, so it is the same on every build, and a mapped colour still wins in the game. Zones are `bbox` ([west, south, east, north]) or `polygon` (longitude, latitude pairs). An area's own zones come first, then the city's `zones`, then the default. A zone and a rule can each carry a text `note`, and a zone a text `source`, for the reader of the file; the engine ignores them. A rule's `reference` is text as well. `"builtin_rules": false` drops the built-in set, so end your rules with one that has no `when`.

**Override a built-in rule.** City rules are tried before the built-in ones, so a city rule that replaces a built-in rule would otherwise need guards (`not_kind`, `not_wall`) to keep what the built-in rules before it decide. Two keys avoid the guards.

- `"disable_rules": ["<built-in id>", ...]` drops the named built-in rules (under an area, `areas.<id>.disable_rules`, only for that area). A city rule may reuse the id of a rule dropped for the whole city. An id that is not a built-in rule stops the build, and so does a profile that no longer has a rule without conditions to fall back on.
- `"after": "<built-in id>"` on a city or area rule places it right after that built-in rule instead of before all of them, so the built-in rules in front of it still decide first. `"after": "wall-brick"` (the last of the mapped-wall rules) keeps the canopy and service kinds and every mapped wall ahead of the rule. A dropped rule keeps its place for `after`. Rules placed at the same rule stay in order, an area's before the city's. An unknown id stops the build.

The built-in small-shop rules decide a retail or supermarket footprint under 400 m2. `shop-small` takes one under 9 m. `shop-small-unmeasured` also takes one under 13 m whose `height_status` is `Estimated` or `Synthetic`, because a height guessed from storeys or footprint size must not turn a small shop into a hall. A measured height of 9 m or more (status `Observed` or `Derived`) keeps the hall.

#### City defaults

Every built-in value that stands for an ordinary building is a starting point, and it fits one kind of town: a brick wall under a gabled roof with a chimney, 3.2 m for a mapped storey and a height guessed from the footprint (3.2, 6.4, 9.6 and at most 12.8 m). A city says what its own ordinary building is in an optional top-level `defaults` object of the fabric file. Every key is optional. A block that is missing, or leaves a key out, gives the built-in value, and a scene built without a block is byte for byte what it always was.

```json
{
  "variants": {"cottage": {"family": "timber", "label": "Cottage", "palette": ["#c9b79a", "#b7c2a8"]}},
  "defaults": {
    "variant": "cottage",
    "roof": {"timber": "gabled"},
    "roof_finish": {"timber": "felt"},
    "chimneys": false,
    "storey_height_m": 2.8,
    "height_guess": [{"below_m2": 28, "height_m": 2.8}, {"below_m2": 260, "height_m": 5.6}, {"height_m": 8.4}]
  }
}
```

| Key | What it sets | Built-in value |
| --- | --- | --- |
| `family` or `variant` | The building when no rule knows more. The rule is named `fallback-<name>` (`fallback-timber`, `fallback-cottage`) and keeps the fallback's `review` mark and its `Synthetic` evidence, so a scene never says brick of a building the city calls timber. `disable_rules`, `after` and `reviewed.allow` name it as `fallback-<name>`. `builtin_rules: false` has no fallback to change and stops the build. | `brick` (`fallback-brick`) |
| `roof` | The roof of a family when nothing maps one and no rule or variant names one. One roof name stands for every family but the canopy; an object names some families and leaves the others at the built-in roof. | Timber and brick gabled, plaster hipped, service shed, shopfront and rendered flat, every other family flat |
| `flat_roof_from_m`, `flat_roof_contexts` | A brick or plaster building is flat from this height and in these contexts, whatever its family roof is. `null` for the height, or an empty list, turns the exception off. | 21 m; `estate`, `market`, `office` |
| `roof_finish` | The roof material class the game paints (`tile`, `metal`, `felt`), as one name or an object by family. A mapped roof material, a roof colour and a roof plan still win. The colour inside the class stays a seeded choice. | Tile on most plaster, brick and shopfront roofs, felt on flat roofs, metal on the rest |
| `chimneys` | `false` draws no chimney stacks on the pitched roofs of the ordinary families. | `true` |
| `storey_height_m` | Metres of a mapped storey (`building:levels`, 1.5 to 10) in the district build and in the city massing level. The game reads it for the storeys of a building with no count (window rows and the night-light profile). | 3.2 m (3.25 m in the game's guess) |
| `height_guess` | The height of a building with no mapped height or storeys, from its footprint: steps of `{"below_m2": ..., "height_m": ...}` in growing order, the last without `below_m2`. The status stays `Synthetic` and the method says the guess is the city's. | Under 28 m2 3.2 m, under 115 m2 6.4 m, under 430 m2 9.6 m, else 12.8 m |

The roof of a building is, in this order: its mapped roof shape, the `roof` of the rule that decided (a rule's `"roof": "keep"` skips this step and the variant's roof, and takes the roof the fallback would give: the mapped shape, the roof of the default variant, else `defaults.roof` or the built-in roof of the default family), the `roof` of the variant, the `defaults.roof` of the family, the built-in roof. Flat roofs by height and context apply to the last two.

The build writes only what the city declared into the building's `fabric` record: `chimney: false`, `roof_finish` for a family the city named, and `storey_m`. Together with a variant's `wall_color` they are in the tile's render file, which is what the game's detailed view reads (a variant's wall colour reached only the far city before). The refine pass rewrites them with the other keys it manages. A building with its own model has no `fabric` record, and an education building drops these keys with the family it replaces.

The `buildings` stage and the city massing level read the block for the heights, so editing it rebuilds them; the fabric rules read it in the `architecture` stage. Heights that a city measures or a register gives are never replaced by the guess. The same block stands for every area of the city. Not covered yet: a different block for one area, the storey height of the education families and of the activity grid's floor-area estimate, the driving side and the wall vocabulary.

Unknown keys, families, variants, forms, eras, height statuses, contexts that no zone or default assigns, unknown `disable_rules` or `after` ids and duplicate ids stop the build with an error that names the rule. The file and `fabric_rules.json` are cache dependencies, so editing either rebuilds the `architecture` stage (and the file also the `buildings` stage, which reads its [defaults](#city-defaults)). The `buildings` stage notes `year_built` and `year_source`. A host context without a `bbox` (a test, say) measures the forms at the latitude of the middle of the buildings' own extent. A scene built from a synthetic source reports every observed and estimated value as synthetic, evidence included.

Check the result with the counts that the build stores next to `fabric_families` (`metrics.buildings.fabric_rules` and `fabric_evidence`, `fabric_facts` when a facts file is in use, and `fabric_reviewed_skipped` when [reviewed contexts](#guard-reviewed-places) refused a rule) or with the review command.

```sh
./city fabric-review generated/my-district/scene.json
./city fabric-review generated/my-district/scene.json --strict
```

It prints the buildings per rule, evidence, family, context and form, the buildings per supplied fact and status and how the facts records matched, the [rejected records](#check-the-records) (building, record, reference, reason and the two numbers) and the storey conflicts, then lists every building a fallback decided, with its type, use, height, area, context and form. A district atlas works too. `--strict` exits with 1 while any building remains. A city without its own rules reaches the fallback often (every building no built-in rule recognises), so expect a long list and a failing `--strict` until you have written rules for its patterns; use it as a gate only once they exist. Write a rule for each pattern you recognised in the field notes, or record why the fallback stands. The city massing level applies the same rules to buildings outside the detailed scenes. It takes its zones from the massing file, so only `rules`, `variants`, `eras` and `forms` of the fabric file apply there. A variant's palette colour reaches the far city too (a mapped wall colour still wins, and a palette colour outside the far city's lightness and saturation bounds is held to them, as a mapped one is). A city that is already joined can adopt changed rules without rebuilding its districts with the [`fabric` pass of `./city refine`](REFINE.md).

### Front doors

An ordinary building has one generic door. The `front-doors` stage ([front_doors.py](../harness/front_doors.py)) puts it on a wall that faces a road or a path:

- From the middle of the wall, the nearest road lies ahead, at most 60 degrees to the side and 80 m away. No building, annex or other wing stands within 3 m of the door or on the straight way to the road.
- The wall is longer than 4 m. Of the walls whose road is at most 10 m farther than the nearest one, the longest gets the door. Of equally long walls it is the one with the nearer road.
- A path, a service road or a track counts as 20 m farther away than it is, so that a house does not turn its back to the street. Motorways, trunk roads, tunnels, bridges and ways with `foot=no` do not count.

Where no wall passes, the door stays in the middle of the longest outer wall, the first of those equally long within 1 cm. The stage writes [`fabric.door`](SCENES.md#district-features) only where the door moves. It leaves out buildings with `apartment_entrances`, the panel blocks with their stairwells, buildings in several parts and those with an architecture model. A wall painting (`wall_art`) also keeps the old door.

#### Steps at a door

The floor of a building is at the highest ground under its outline. Where the ground at the door is more than 15 cm lower, the door keeps its height of up to 2.45 m, and the same stage writes `fabric.steps`:

- `out` is a flight straight out from the door, preferred up to 60 cm. `left` and `right` are flights along the wall as seen from outside, preferred above that. The one with fewer steps wins. Each has a landing of 1.7 × 1.1 m and steps of at most 19 cm. Where the flight or its landing is more than 1 m above the ground there is a plain handrail.
- Steps never stand in another building, on another wing or on a road or path. The path that ends at the door is the exception.
- `down` has no steps: the door stands at the ground, below the floor. This is for a floor more than 2.2 m up and for a door with no room for steps.

Under an eave too low for a door of 1.9 m at the floor, the game always draws the door at the ground, as before. Farther tiles leave steps and handrails out. A scene without `fabric.steps` keeps its tall doors. All steps are plain and `Synthetic`.

The [ornaments at the door](#lights-on-homes) hang where the door now is. Schools and kindergartens with their wide lobbies have no steps.

### Guard reviewed places

A rule that applies everywhere changes every place it reaches, including streets a person has already looked at and accepted. Three guards keep reviewed places from changing by accident. Use them in this order: **declare the reviewed contexts, build or run the refine pass, read the change table, look at the samples, then publish.**

**Reviewed contexts are closed.** List the contexts you have checked by hand under `reviewed` in the fabric file:

```json
{
  "zones": [{"context": "frontage", "bbox": [-0.0014, -0.001, -0.0011, -0.0007]}],
  "reviewed": {"contexts": ["frontage"], "allow": ["wall-brick"], "note": "Frontage street, checked on foot"},
  "rules": [{"id": "frontage-plaster", "when": {"context": ["frontage"]}, "family": "plaster", "evidence": "Estimated", "after": "context-plaster"}]
}
```

In a reviewed context a rule may decide only if its `when` names a context (the rule above, and any built-in rule that names the context, such as `office-quarter` in an `office` context), or if its id is listed under `allow`, which is how a city lets a fact about the building, such as a mapped brick wall, decide there. Every other rule is skipped as if it had not matched, so a new rule or data source cannot reach a reviewed zone by accident. A reviewed context needs a rule of its own to fall back on: a building that no permitted rule decides stops the build with a message that names the context. A `contexts` entry must be a context a zone, an area default or the profile's `default_context` assigns, and `allow` must name rules of the profile; anything else stops the build. A profile without `reviewed` decides exactly as before. The build counts the refused decisions per rule in `metrics.buildings.fabric_reviewed_skipped` (only when there are any), and `./city fabric-review` prints them. A building with its own model or roof plan is not decided by the rules and is unaffected.

**Reference places.** List reviewed buildings and streets with the families expected there in a JSON file and name it in the area configuration as `fabric_reference_file` (a path like `building_fabric_file`):

```json
{
  "version": 1,
  "buildings": [{"id": "building-osm-way-1001", "family": "plaster", "note": "Corner house"}],
  "streets": [{"street": "Linden Row", "family": ["plaster", "rendered"], "min": 12}]
}
```

A building entry is compared with the building's fabric record, whatever decided it, and may name any family a scene can carry (the education families too). An entry for a building with no fabric record (an own model, say) cannot be checked: it is reported like an entry that matches no building.

A street is the street of the building's address: the `street` fact of a [city facts bundle](MUNICIPAL.md) when one is given, else the address label of its activity record without the house number. Names compare without regard to case or spacing, and an optional `context` (a name or a list) limits an entry to buildings of that fabric context, which tells apart streets that share a name. The street check looks at the **rule-decided** buildings only: those with a fabric record that is not an education family and that have no own model or reviewed roof plan. Every other building on the street is skipped and counted as "not rule-decided" in the report. Every rule-decided building on the street must have one of the allowed families, and `min`, when written, is the fewest such buildings the street may have, each counted once even if a building turns up in several district scenes. The build stops on any mismatch and lists building, expected family, actual family and rule.

**One file for the whole city, checked on one district.** A city's reference file lists every district, so a district scene cannot meet a `min` (a street cut by the district edge has fewer buildings) and does not hold the buildings and streets of the others. The district build and `./city fabric-review` on a single scene are therefore **partial**: they compare the family of every listed building and street that is in the scene, skip `min` and say so (`Not checked in a partial scene: min of Linden Row (12)`, and `metrics.buildings.fabric_reference.min_not_checked`), and do not report an entry that matches nothing, so `--strict-reference` does not fail on it either. A mismatch fails as before. The [refine pass](REFINE.md#guard-the-pass) and a review of a whole atlas are not partial: they enforce `min` and report every entry that checked nothing (`metrics.buildings.fabric_reference.unmatched` and `not_rule_decided` count what the build skipped). An area that is the whole city sets `"fabric_reference_scope": "city"` in its configuration to keep the whole check in the build, and `./city fabric-review scene.json --whole` does the same for a single scene. Check a built district or a joined atlas later with the review command:

```sh
./city fabric-review generated/my-district/scene.json --area my-district
./city fabric-review atlas/scene.json --reference reference.json --facts atlas-facts --strict-reference
```

`--area` takes the file from the configuration's `fabric_reference_file`, `--reference` names it, `--facts` supplies the street facts of a bundle, `--whole` checks a single scene as the whole city, and `--strict-reference` also fails on an entry that checked nothing (never in a partial scene). A mismatch always exits with 1. The command reads each district once and keeps no geometry, but it still holds one slim record per building of the atlas, so run it on a machine sized for the whole city. The [refine pass](REFINE.md#guard-the-pass) checks the same file.

**A host with its own pipeline mirrors** the calls, not the rules: the `architecture` stage passes `reviewed_skips` to `assign_fabric` and writes `fabric_reviewed_skipped`, then (after the education and fountain builders) runs the `fabric_reference_file` check as in [area_pipeline.py](../harness/area_pipeline.py), with `Check(..., partial=True)` for a district (read `fabric_reference_scope`, and write `partial` and `min_not_checked` into `fabric_reference`); its `refine` command passes `--strict` and `--report` on to `visible_city.assemble(config, base, out, passes, strict, report)`; and its `fabric-review` keeps the `--reference`, `--area`, `--facts` and `--strict-reference` options. A host that decides fabric itself (a massing level, say) gets reviewed contexts for free when it calls `Profile.decide`, which is where the guard lives.

### Building facts

Rules by form and size are guesses. A city can replace a guess with an observation by supplying per-building facts in an optional `building_facts_file` (a path, resolved like `building_fabric_file`). The facts can come from a cadastre or building register, from mapped tags, from a field survey or from open street imagery that a person or a classifier has read (Panoramax, for example). Check the terms of each source and record them under `sources`; the build copies the credit of every source it used into the scene.

```json
{
  "version": 1,
  "sources": {
    "survey": {"name": "Lindenmere street survey", "url": "https://example.org/lindenmere-survey", "licence": "CC0", "retrieved": "2026-12-01"}
  },
  "records": [
    {"lon": 0.0011, "lat": 0.0009, "year_built": 1972, "wall": "panel", "floors": 5, "source": "survey"},
    {
      "id": "building-osm-way-1005", "renovated": true, "renovated_year": 2016, "finish": "render",
      "status": {"renovated": "Estimated", "renovated_year": "Estimated"}, "source": "survey", "reference": "survey sheet 14"
    }
  ]
}
```

A record names a building by `id` (a feature id of the scene) or by a point (`lon`, `lat`) that lies inside its footprint, and carries at least one fact: `year_built`, `wall`, `finish`, `renovated`, `renovated_year` (which implies `renovated: true`) and `floors`. `status` gives the evidence of each fact, keyed by fact name. It is `Observed` unless the record says otherwise. `source` must name an entry of `sources`, and `reference` can hold a record id or a URL for the reader of the file. `wall` and `finish` use the words the mapped wall tags use (`brick`, `plaster`, `wood`, `glass`, `stone`, `concrete`, `metal`) and the generic `panel` (large prefabricated concrete panels) and `block` (masonry blocks). `timber` is read as `wood` and `render` as `plaster`. Other values are kept but match no built-in rule. Unknown keys, a record without an id or a point, a missing source, an unknown status and a fact out of range stop the build with a message that names the record.

Matching goes by `id` first. A record without an id, or with an id that names no footprint, uses its point, which must lie inside exactly one footprint (the edge counts as inside, so a point on a shared wall is ambiguous). A record that matches no footprint, or several, is counted and not applied. A record that matches a footprint it does not plausibly describe is [rejected](#check-the-records). A point outside the bounding box of the area belongs to another area and is counted as `outside`, so a city-wide file can serve every district. A building with its own architectural model keeps the model; its records are counted under `own_architecture`. When several records reach one building, the facts merge field by field. The better status wins (`Observed`, `Derived`, `Estimated`, `Synthetic`) and the later record wins a tie. A supplied fact then replaces the mapped one only when its status is at least as good, because a mapped tag counts as `Observed`. A wall recorded as `Estimated` therefore never overrides a mapped wall material. Without a mapped fact the supplied one stands whatever its status.

The rules read the supplied facts as `wall`, `finish`, `renovated`, `floors`, `year` and `era`. The evidence of the deciding rule is the weakest of its own and the status of the supplied facts its `when` reads, so a wall recorded as `Estimated` never yields `Observed`. The built-in rules add four, and four more for a supplied finish (see [checked records](#check-the-records)):

- `renovated-block` and `renovated-block-tall`: a renovated residential building that is not a house (three storeys or more, or 9 m or more) becomes `rendered`, a block with a smooth rendered facade, flat colour fields, one or two accent bands, regular windows without panel joints, glazed balconies and a flat roof with a parapet. They come before the wall rules because a renovation covers the original wall. A city variant can sit on `rendered` like on any family, for a renovated old block or a recent apartment building.
- `wall-panel` and `wall-panel-tall`: a `panel` wall on a building of three storeys or more (or 9 m or more) becomes `panel`. These rules follow the mapped wall rules and read any `panel` wall, mapped or supplied.

A building a facts file reaches keeps what was used in `properties.fabric.facts`, for example `{"wall": {"value": "panel", "status": "Observed", "source": "survey"}}`, with one entry for each of `year_built`, `wall`, `finish`, `renovated`, `renovated_year` and `floors` that stands for the building. Facts that lost to a mapped fact are left out, and the key is missing on a building without any. A year that stands is also written to `properties.year_built`, with `year_built_status` and, when the source has a URL, `year_source`. A scene built without a facts file is the same as before. `metrics.buildings.fabric_facts` counts the buildings per fact and status, and `metrics.buildings.fabric_fact_records` the records (`records`, `matched`, `unmatched`, `ambiguous`, `outside`, `buildings`, `own_architecture`, and when records were [rejected](#check-the-records) `rejected`, `rejected_by`, `parts` and `rejected_records`). A `floors` entry that disagrees with the scene's storeys also carries a `conflict`. The facts file is a cache dependency of the `architecture` stage, so editing it rebuilds that stage.

#### Check the records

A register can be wrong about which building it describes. A point inside a street block can belong to a garage in its yard, a register's one-storey house can sit on a mapped five-storey block, and a wall is often the structure under a different exterior. Three guards keep such a record from deciding a building it does not describe.

**1. A record is applied only when it plausibly describes the footprint.** A record may carry the size the source gives the building, next to `floors`:

```json
{
  "version": 1,
  "sources": {
    "register": {"name": "Lindenmere building register", "url": "https://example.org/register", "licence": "CC0", "retrieved": "2026-12-01"},
    "survey": {"name": "Lindenmere street survey", "check": false}
  },
  "checks": {"area_ratio": [0.5, 2.0], "proxy_area_ratio": [0.33, 3.0], "storeys_diff": 2, "storeys_ratio": 2.0, "storey_height_m": 3.2, "conflict_diff": 2, "listed_rejections": 1000},
  "records": [
    {"lon": 0.0011, "lat": 0.0009, "wall": "brick", "finish": "render", "floors": 5, "footprint_m2": 380, "floor_area_m2": 1900, "source": "register", "reference": "register row 17", "status": {"floor_area_m2": "Derived"}},
    {"id": "building-osm-way-1005", "wall": "wood", "floors": 1, "source": "survey"}
  ]
}
```

`footprint_m2` is the building's footprint and `floor_area_m2` its total floor area, in square metres from 1 to 1,000,000. Neither is a fact the rules read (a record needs at least one of the facts above), and a status for either is allowed and listed with a rejection. Before a matched record is applied it is compared with the footprint and the building's own storeys, in this order:

| Reason | A record is rejected when |
| --- | --- |
| `smaller-part` | the footprint is more than `area_ratio[1]` times the record's `footprint_m2`. A record with only a floor area has a **proxy** footprint (`floor_area_m2` divided by `floors`; with no `floors`, the footprint may not exceed the whole floor area), and the wider `proxy_area_ratio` (0.33 to 3.0) is the band, because attics, basements and outbuildings spoil a total floor area: detached houses at two to three times fall inside it. The record describes a part: a yard building inside a block. |
| `larger` | the footprint is less than the low end of the band times the record's footprint. |
| `storeys` | `floors` differ from the scene's storeys by more than `storeys_diff` and by more than the factor `storeys_ratio`. The scene's storeys are the mapped `floors`, else its height divided by `storey_height_m` (3.2 m, the build's own height for a mapped storey) when the height is a measurement, a lidar surface or a mapped tag (`Observed`, `Derived` or `Estimated`). A `Synthetic` height, the massing guess for a footprint nobody measured, says nothing about a record unless the record is `Synthetic` too. |

A rejected record is not applied: the building is decided as if the record did not exist. It is counted in `metrics.buildings.fabric_fact_records` as `rejected`, by reason in `rejected_by` and by what the numbers stood on in `rejected_by_basis` (`footprint`, `proxy` or `storeys`), and listed in `rejected_records` (`id` of the building, `record` (its `id`, or `point lon,lat`), `reference`, `reason`, `basis`, `recorded` and `scene` for the two numbers, `unit` `m2` or `storeys`). At most `listed_rejections` rows are listed per scene (1,000 by default, 0 lists none); the rest are counted in `rejected_unlisted`, and the counts by reason and basis are always complete. Those keys are in the report only when something was rejected. A rejected record is still `matched`: `records = matched + unmatched + ambiguous + outside`. When several records fall in one footprint the ones that fit decide, field by field as before. A `smaller-part` record beside one that fit is a part of the building the file described and cannot override its facts; it is counted under `parts` as well. A record without size fields and without `floors` is applied as before.

`checks` in the facts file sets the tolerances and the list cap shown above (these are the defaults; write only what differs). `"checks": {"enabled": false}` switches the check off. A source may write `"check": false`: a record that names its building by `id`, whose every fact and size is `Observed` and whose source says so, is then not checked. A record found by its point is always checked, because a point is what falls into the wrong footprint. The tolerances belong to the file, so the build, the [refine pass](REFINE.md#guard-the-pass) and the review read the same ones.

**2. Storeys that disagree are exposed, not preferred.** A record that is applied but whose `floors` differ from the scene's storeys by `conflict_diff` (2) or more keeps its value, and `fabric.facts.floors` says what the scene has: `{"value": 3, "status": "Observed", "source": "register", "conflict": {"scene": 5, "basis": "floors"}}` (`basis` is `floors` or `height`). The rule fact `floors_conflict` is then true, so a city rule can read it. The built-in rules that depend on the storey count (`renovated-block` and `wall-panel`) stand down under a conflict: neither the record nor the map is believed about a block of three storeys or more. Their siblings that read the height (`renovated-block-tall`, `wall-panel-tall`) stay, because the height is the scene's own evidence. A building with a conflict then falls through to the later rules instead of becoming a panel or rendered block. `./city fabric-review` lists these buildings.

**3. The exterior decides before the structure.** A recorded `wall` is the structure and a recorded `finish` is what is seen. The built-in `finish-wood`, `finish-glass`, `finish-plaster` and `finish-brick` rules decide a supplied finish. They stand **after the kind-based rules** (canopy, service, shop, hall, office), not before the wall rules, so a mapped hall, shop, garage or office with a plaster finish stays what its kind says, as the wall rules already left it; they come before the context and size guesses. (The alternative, giving each finish rule the same exclusions, would have repeated the kind lists; the position needs none.) The built-in wall rules (`wall-wood`, `wall-glass`, `wall-plaster`, `wall-brick`, `wall-panel`, `wall-panel-tall`) stand down when a supplied `finish` names another exterior than the wall **and a rule of the active profile takes that finish word** (a `finish` condition names it, built-in or city rule); then the finish rule, or the kind rules, decide, and a brick wall under a plaster finish is `plaster` with the status of the finish, not of the wall. A finish no rule of the profile takes (`stone`, `metal`, `concrete`, ... in a city with no rule for it) does not displace the wall: the wall rule still decides, `basis` says `structure`, the finish entry in `fabric.facts` gets `"unread": true`, and the words are counted in `metrics.buildings.fabric_unread_finish` and printed by `./city fabric-review` ("Finish words no rule takes"), so the city sees the gap in its vocabulary and can add a rule for the word. A reviewed context that lists `wall-brick` under `allow` lists `finish-brick` as well to let the finish decide there. A wall with no finish decides as before.

The fabric record says what an exterior decision stood on in `basis`: `finish` when a supplied finish stands, `structure` when only a supplied wall does, so the family is a structural fact and not a seen exterior. `metrics.buildings.fabric_basis` counts them. A mapped wall has no basis, and neither does a file that uses none of the new fields: `basis` is written only for a file that carries a `finish`, a size or a `checks` block, so that scenes built from an older file stay byte for byte what they were. A file with `floors` is checked against the scene's storeys even if it uses no new field; add `"checks": {"enabled": false}` to keep the older behaviour for it.

**A host that keeps register uses mirrors** the order of the `use` fact (see the table above): the engine reads `use_hint` before the activity stage exists, so the host hands the register-derived use over as `use_hint` in a stage before `architecture`, sets no hint where it has none, and does not expect the rules to read `activity.use` in either the build or the pass. Its activity stage may keep deriving `activity.use` from the register as it likes; that value is for the game and the review, not for the fabric rules. A host that stores the mapped use under another property name sets `properties.use`, or leaves `building_type` to give it. For scenes it built before this change it names the property that holds its supplied use in the refine settings (`"fabric_use_property": "register.use"`, a dotted path, for example `activity.use` when its activity stage wrote the register use there, and `"fabric_use_map"` when the values there are its own codes), or fills `use_hint` itself before calling `visible_fabric.apply`, or passes `use_property` (a dotted path, or a `UseProperty(path, values)` with the map) to `apply`.

**A host with its own pipeline mirrors** the calls, not the rules. It calls `Facts.match(features, bbox)` on the footprints it decides (the same features it passes to the rules, with `footprint_area_m2`, `floors`, `height_m` and `height_status` as the build gives them), passes each building's result to `Profile.decide` unchanged (the result carries what the guards need, so do not rebuild it from the plain dict), and writes the whole report into `metrics.buildings.fabric_fact_records`, the new keys included. It supplies in its records `footprint_m2` and `floor_area_m2` wherever its register has them (they are what separates a yard building from a block), `floors`, `finish` when the register or a survey names the exterior apart from the structure, and a `reference` that names the register row. A host that carries its own copy of the matching must apply the three guards there too.

### Choose the builders for your place

The agent can select modules by adding files to the area profile. The filenames below are profile **keys**. Each value points to a local catalogue you prepare from the study. Start with one site, check its ID and evidence, then reuse the treatment where the same design occurs.

| What the user recognises | Builder and profile key | Evidence to collect |
| --- | --- | --- |
| Roofs and walls across an ordinary block | [Building fabric](../harness/building_fabric.py) runs by default. Optional `building_fabric_file` adds [rules](#ordinary-buildings) for local types, ages and forms, and `building_facts_file` supplies [per-building facts](#building-facts) (year, wall, renovated state) | Compare roof shape, ridge direction, materials, building types, ages and block forms for a representative sample. |
| A tower, dome or civic building | [Architecture](../harness/architecture.py) · `architecture_file` | Start with the [example tower](../examples/harbor/architecture.json). Record dimensions, target ID and the view used to check it. |
| A distinctive row of shops | [Streetscape](../harness/streetscape.py) · `streetscapes_file` | Identify the street-facing wall, frontage rhythm, entrances and upper floors. |
| Schools and campuses | [Education](../harness/education.py) · `education_file` | Match representative exteriors to footprints and retain wings and courtyards. |
| A fuel station | [Fuel stations](../harness/fuel_stations.py) · `fuel_stations_file` | Supply a network profile and its inventory with orientation, canopy dimensions and brand cues. |
| A fountain | [Fountains](../harness/fountains.py) · `fountains_file` | Supply mapped geometry, dated references and a review view. Inspect the `fountains` layer in the version 1 scene. |

These are advanced inputs. Follow the linked loaders for their structures. Keep one architectural treatment per target. Check the version 1 output, then confirm that the selected viewer and transport format support the detail you added. Tile verification covers the collections listed in [the format guide](SCENES.md).

### Time and transport

The optional `clock` object takes an ISO `date` and an IANA `timeZone`. The centre of the district provides the default solar coordinates. The `traffic` option builds a directed lane network and turn movements from mapped roads. It does not predict actual congestion. Lane turn markings (`turn:lanes`) apply at the junction with the next street: a driveway or other access road on the way there does not take a marked lane's through movement, and it stays an extra option for the lane marked towards it. Run `./city access-exits <area>` to list street lanes whose only movement still leads into an access road, for example because of an explicit turn restriction.

Signal heads are drawn where a city has a register of them (`traffic_controls_file`). Without one, set `"osm_signals": true` to [estimate them](../harness/osm_signals.py) from the signal-controlled junctions, stop lines and crossings mapped in OpenStreetMap. Every approach that has to stop gets a head at its right-hand kerb, and a signalled crossing gets a pair. The control is observed; the pole, its position and its direction are marked as estimates. Heads show the lane network's synthetic signal phases (`traffic`), and they are lit only while the lane simulation runs (a scene with lane sequences, or `?laneTraffic=1`). The estimated flow has no phases: it slows at a signal, and the heads stay dark. The build reports the counts as `signalInventory`. The two options exclude each other.

Set `access_sites` to `true` to estimate how many cars each minor road gets from what it leads to. It needs `traffic`. The [parking stage](../harness/parking.py) reads mapped car parks and garage entrances. The [site stage](../harness/access_sites.py) groups connected access lanes, attaches the car parks and buildings they serve, and adds `accessSites` to the lane network with a `site` on each access lane. A street that leads only to access roads becomes part of their site. Each site has its arrivals on an average day, split by use, the rule that gave them, a status and the assumptions behind it. The build prints a summary by rule.

The lane simulation of the game [reads the sites](../game/src/traffic-access.js) and turns the hourly numbers into times, the same ones after every seek or camera jump:

- A departure enters at the inner end of its site, or on the next piece of it where that end is too short for a car. It waits up to two minutes for room.
- An arrival is taken by the nearest car within about 500 m that can legally drive there. It drives to the inner end, stops and is removed there. If no car can take it within five minutes, it is dropped, so a site far from any traffic can get fewer cars than its number.
- No other car turns into an access road, unless its street leads nowhere else. A street lane that leads only to a site, such as a turning lane before a drive, holds the arrivals of that site, and passing cars keep out of it.
- A site mapped with only an entrance or only an exit gets only arrivals or only departures, and one that no road connects to a street gets none.

The device's limit on cars stays as it is. Without `access_sites`, minor roads keep one rate per road class. To compare a place with and without them, run:

```sh
node game/scripts/check-access-sites.mjs generated/linden-row-tiles LON,LAT --from 08:00 [--sites off]
```

The two other traffic layers read the same numbers. In the estimated flow, which fills the streets around the lane simulation and all of them at high clock speeds, an access road holds its hourly flow divided by its speed. In the [city table](../harness/far_traffic.py), a [link that belongs to a site](../harness/access_flow.py) carries the flow of the site on the table's weekday. Service roads stay out of the table. A street atlas with `access_sites` reads car parks and buildings from the city's OpenStreetMap file, within the extent of its lane network. Check that the layers of a built scene agree:

```sh
node game/scripts/check-traffic-layers.mjs generated/linden-row-tiles [LON,LAT] [--hours 8,14,23]
```

It compares each layer with what the sites ask for: the distance driven on access roads in an hour, and for the simulation the cars that turn in and out. A quiet hour needs more `--weeks`. The simulation is measured in windows of 15 minutes, each from a fresh start, because in a busy centre a jam can grow over an hour and would be measured instead.

Run `./city minor-roads <area>` to review them. Sites where nothing is known come first, then capped ones, then those that rest on a guess, with the busiest first in each group. Narrow the list with `--rule fallback`, `--assumption noParkingFactor` or `--way 1234`, or print every field with `--json`. Add `--hours` to `--way` to see the arrivals and departures of a working day, a Saturday and a Sunday. [Linden Row](../tests/fixtures/linden-row/area.json) is an invented district with a hotel forecourt, an office car park, a courtyard, an empty dead end, a shared garage and a supermarket to try it on:

```sh
./city build tests/fixtures/linden-row/area.json --tiles
./city minor-roads linden-row
```

The [default rates](../harness/access_demand.json) are generic and name their basis. Some are guesses without a source, such as `noParkingFactor`, the 15% used for buildings with no mapped parking. Hotels are not reduced, because taxis stop at the door. The file also has the hours of the day for each use. A city replaces them under `defaults.patterns` with 24 `arrivals` and 24 `departures` from midnight, and a `week` with the levels of a working day, a Saturday and a Sunday. Replace the object's values for a city, and state a known number for a road by its OSM way:

```json
"access_sites": {
  "defaults": {"values": {"noParkingFactor": 0.3}, "rates": {"shop": {"perSpace": 4.2}}},
  "sites": [{"way": 1234, "arrivals_per_day": 60, "uses": {"hotel": 1}, "source": "Count on 3 March"}]
}
```

The [game](../game/README.md#seasons) starts spring on March 15, summer on June 1, autumn on September 15 and winter on December 1 by default. To change the calendar, set `experience.seasons` in the area or city profile. Supply all four inclusive starts as distinct `MM-DD` dates that occur every year. Keep the seasons in cyclic order. Any season can span New Year, as summer does in this synthetic example.

```json
{
  "experience": {
    "seasons": {"spring": "09-01", "summer": "12-01", "autumn": "03-01", "winter": "06-01"}
  }
}
```

To show the snow really lying on the ground, add a [live snow provider](WEATHER.md#providers) under `experience.weather.snow`: weather stations through the SYNOP edge adapter, or modelled snow for a point from Open-Meteo, and how long a reading stays valid.

For scheduled service, add this object to the area. Use a GTFS ZIP with the text files at its root. Set a service day included in the feed and provide its source and terms.

```json
{
  "transit": {
    "file": "timetable.zip",
    "date": "2026-06-22",
    "url": "https://example.org/transit",
    "terms": "Replace with the publisher's terms"
  }
}
```

Use feeds with routes, trips, stops, explicit arrival and departure times, and calendar or calendar exceptions. Shapes are optional. Without a usable shape, the exported call stays unmatched. The schedule covers the supplied feed for the service date. Use a local subset when the feed is large.

Where the OpenStreetMap stops carry the feed's `stop_id` in a tag, name that tag in the area's `transit` object, for example `"platform_ref_tag": "ref"`. The [lane sequences](MUNICIPAL.md) then link each call to its mapped platform. Shapes that only trams or trains use get no lane sequence: they stay on the timetable's shape.

### Festive decorations

Trees, garlands and other things that a place puts up for some days of the year go into a file of their own. Name it as `decorations_file` in the area. [Alder Harbor](../examples/harbor/decorations.json) has a small tree that stays until 6 January and a garland that comes down after 27 December. Build it with `./city build harbor --tiles` and open the game with `?date=2026-12-24&time=20:00`, then with `?date=2027-01-03&time=20:00`.

```json
{
  "version": 1,
  "groups": [
    {
      "id": "spring-fair", "from": "2026-03-06", "to": "2026-03-08",
      "source": {"name": "Programme of the fair", "url": "https://example.org/fair", "date": "2026-02-10"},
      "models": {"post": {"tubes": [{"color": "#46505a", "radius_m": 0.05, "path": [[0, 0, 0], [0, 0, 4]]}]}},
      "sites": [{"model": "post", "at": [25.001, 54.001]}, {"model": "post", "at": [25.0012, 54.001]}],
      "strings": [{"path": [[25.001, 54.001], [25.0012, 54.001]], "height_m": 4, "sag_m": 0.5, "every_m": 0.8, "color": "#ffd68f", "size_m": 0.4}]
    }
  ]
}
```

- Each group has its own days, also beside another group in the same square. `from` and `to` are both included and use the city's local date. `MM-DD` comes back every year and may cross New Year. `YYYY-MM-DD` is one edition. Use the same form for both.
- A model is in metres, `[east, north, up]`. It has `solids` (`color`, `vertices`, triangular `faces`), `tubes` (`color`, `radius_m`, `path`), `bulbs` (`color`, `size_m`, `at` with a list of points) and `pools` of light on the ground (`color`, `radius_m`, `strength`, `at` with one point). `glow` makes a solid or a tube shine at night. A pool is a flat disc, so leave it out on a slope or beside a wall.
- A site puts a `model` `at` a longitude and latitude inside the area, turned clockwise by `turn_deg`. It stands on the ground as the game draws it, with the finer [height patch](FIELDWORK.md#2-measure-the-ground-and-roofs) where the area has one, or on the paving where the point lies in a mapped square. `standing_m` raises it. The pavement of a street is drawn about 0.6 m above the ground.
- A string hangs along its `path` of posts at `height_m`, with `sag_m` between two posts and a bulb `every_m`. Draw the posts as sites.
- `source` is optional and joins the credits of the scene. In a city joined from districts it travels in the [file of its district](SCENES.md#calendar-areas).

The build refuses unknown keys, days that are not in the calendar and places outside the area. It writes one small `decorations-*.json` per group. The game asks for that file on the first day shown that belongs to the group, and never outside its days. By day the objects stand unlit. They light up with the street lamps, and the lamp switch turns them off too. The date of the city clock decides, so `season=` changes the leaves and the snow and leaves the decorations alone. A visible group costs one draw by day and at most three at night.

A [city joined from districts](MUNICIPAL.md#decorations-and-calendars-of-the-districts) has the decorations of all of them. Name the file in the profile of each district, not in that of the city. There the game loads only the groups near the camera, within a distance that depends on the device, so decorations farther away are not drawn. In a district opened on its own they are drawn at any distance.

For a city that is already released, [put a new season on it](DEPLOY.md#change-the-season-of-a-released-city) without building it again. Build and check the district on its own first.

### Lights on homes

A group may have `homes`: strings of lights along the roofs of ordinary homes, icicles of light under their eaves, small things in their windows, an ornament at their door, a lit tree in their garden and lights on the balconies of apartment blocks, with nothing to draw or to place. Which home has them is invented. It follows from the `seed` and the building's id, so it is the same in every build, and the file is marked `Synthetic`.

```json
{
  "id": "homes", "from": "12-06", "to": "01-06",
  "homes": {
    "seed": "alder", "share": 0.4,
    "things": {"eaves": 5, "gable": 3, "outline": 1},
    "palettes": {"warm": 9, "amber": 3, "mixed": 3},
    "windows": {"share": 0.3, "things": {"tree": 3, "star": 5, "candles": 4}},
    "doors": {"share": 0.3, "things": {"wreath": 4, "garland": 2, "lights": 2}},
    "icicles": {"share": 0.2},
    "balconies": {"share": 0.12, "things": {"string": 3, "curtain": 2}},
    "gardens": {"share": 0.2},
    "neighbourhoods": [{"polygon": [[25.0, 54.0], [25.01, 54.0], [25.01, 54.01], [25.0, 54.01]], "share": 0.7, "palettes": {"mixed": 1}}],
    "without": ["building-osm-way-12"]
  }
}
```

- `share` of the homes have strings, from 0 to 1. A larger share adds homes and keeps the others.
- `things` and `palettes` are weights, and a name left out is not used. `eaves` and `gable` are on the side of the nearest road, or of the door where the build has turned it to one, and `outline` goes around the roof. A home whose roof has no room for one takes the next. Palettes: `warm`, `amber`, `cool` and `mixed`.
- `windows` puts a little tree, a paper star or an arch of candles in one to three windows of a home, on the same side and exactly inside the panes of the game. It has a `share` and `things` of its own, so a home may have strings, windows or both. Leave it out for no windows. An empty `{}` takes the values above, with a share of 0.4. Adding it changes no strings.
- `doors` works the same way: a wreath on the door, a garland of twigs around its frame or a bare string of `lights` there. An empty `{}` takes the values above. The ornament is on the door that the game draws, which [faces the road](#front-doors) where it can. A home gets none if another building stands within 6 m of the door, if its longest wall is 4 m or less or its door is lower than 1.9 m. Adding `doors` changes no strings and no windows.
- `icicles` hangs a curtain of light of uneven length under the level eaves on that side too. It has only a `share`, 0.2 in an empty `{}`. Adding it changes nothing else, and a home may have a string on the same eave. The longest icicle of a home is 0.35 to 0.8 m. It ends above the door and the glass of the highest windows, and where that leaves less than 0.3 m, or a lower building such as an annex is in the way, the eave stays free. A home with a gable to the road has none.
- `balconies` puts a `string` of lights along the railing of a balcony, or a short `curtain` of them below it, from the first floor up. Here `share` is the share of the balconies, not of the buildings, because each flat chooses for itself, with its own colours from `palettes`. An empty `{}` takes the values above. Adding it changes nothing else. It works on the balconies that the game builds in front of the wall: those of the families `panel` and `panel-balcony`, in a building of any size. Glazed or recessed ones of other families have none. Neither has a balcony with another building within 6 m. A building is left out if the build cannot tell its balconies from the outline, for example a flat roof over 7 m around a courtyard, or `panel-balcony` with `panel_entrances` or with a map point inside a straight wall.
- `gardens` winds strings of lights around one tree in the garden of a home, in the colours of that home. It has only a `share`, 0.2 in an empty `{}`: that of the homes that have a tree for it. Adding it changes nothing else and plants nothing. The tree is one that the scene has, 1.5 to 9 m high, within 10 m of the wall and nearer to this home than to any other building. The strings follow the limbs that the game draws for a bare tree, and go around a conifer from bough to bough. In a season with leaves the limbs are inside the crown, so most of their bulbs are hidden.
  - A tree stays dark within 4 m of a carriageway, within 1 m of a drive or a path, or where one of them runs between it and the wall. It also stays dark on the land cover of a wood, a paved place, a park, a cemetery, an orchard, a field and the like, or with its crown in the wall.
  - The build sees only what the map has. It does not know fences or owners, so a tree on common grass right beside a home may be lit where the map has no path or park, or draws that lawn by itself inside the park. Set a `share` of 0 for such a neighbourhood, or list the home in `without`.
- `neighbourhoods` change `share`, `things`, `palettes`, `windows`, `doors`, `icicles`, `balconies` or `gardens` inside a `polygon`. Where two overlap, the first one counts.
- `without` lists the ids of buildings to leave out. The build stops if one is no longer there, so that a changed id does not bring the lights back. A building with a new id gets a new choice.
- Only buildings with the use `residential` take part, except for `balconies` up to 3 floors, 11 m and 700 m². Vacant buildings and those with an architecture model or a roof plan are left alone. Strings and icicles need a pitched roof. Things in windows need a wall of the family `plaster`, `brick`, `timber`, `panel`, `rendered` or `shopfront` (above the shop only), and never stand in a flat `panel` or `rendered` building over 7 m. Doors need one of these families too, except `shopfront`, and any roof will do. Icicles need one of them as well, and a `shopfront` a floor above the shop. None of these three is used where `apartment_entrances` are set. A lit tree needs no particular wall or roof.

The build writes one file for each square kilometre. The game asks for those near the camera, in season only, and draws all strings and icicles of a file at once and, close by, all things in its windows and at its doors at once. How near is `festiveHomeMetres` of the device profile (`device-profile.js`): 2,000 m on `high`, 900 m on `low` and 600 m on `minimal`. A [city joined from districts](MUNICIPAL.md#decorations-and-calendars-of-the-districts) does not carry them yet, and its build stops at a group with `homes`.

To give the lights on homes a schedule of their own, name the group as the `decoration` of an entry in the [city calendar](#city-calendar). With `"lit": "evening"` from the example there they go out at 23:00 while the street lamps stay on, and what is in a window or on a door stays there unlit. All of it stands in the days of the group, as every decoration does.

### City calendar

A market can close while its garland still glows, and a projection can start after both. Four schedules say so, each on its own: `stands` (is it there), `lit` (are its lights on), `open` (can visitors use it) and `performs` (which shows run). Write them into a file and name it as `calendar_file` in the area, beside `decorations_file`. The area needs a `clock` with a `timeZone` that exists, and all times are local to it.

```json
{
  "version": 1,
  "rules": {
    "evening": {"kind": "lit", "follows": "lamps", "until": "23:00"},
    "fair-hours": {
      "kind": "open",
      "hours": {
        "weekly": {"fri": [["16:00", "01:00"]], "sat": [["10:00", "14:00"], ["16:00", "24:00"]], "sun": []},
        "periods": [{"from": "11-01", "to": "02-28", "weekly": {"sat": [["10:00", "15:00"]], "sun": []}}],
        "dates": {"2026-03-07": [["10:00", "14:00"]], "12-25": []}
      },
      "source": {"name": "Programme of the fair", "url": "https://example.org/fair", "date": "2026-02-10", "status": "Observed"}
    },
    "opening": {"kind": "performs", "shows": [
      {"id": "light-show", "start": "2026-03-06T22:00", "end": "2026-03-07T00:30"},
      {"id": "organ", "hours": {"weekly": {"sat": [["12:00", "12:30"]]}}}
    ]}
  },
  "entries": [
    {"id": "fair", "site": "market-square", "decoration": "spring-fair", "lit": "evening", "open": "fair-hours"},
    {"id": "light-show", "site": "town-hall", "performs": "opening"}
  ]
}
```

An entry is one installation or activity. Only its `id` is required. Several entries may share a rule or a `site`, which is a free label. An entry without `stands` is permanent. Presence belongs to its own entry: taking the fair down turns off its lights and leaves the show on the town hall alone.

- **Stands.** `{"kind": "stands", "from": "12-01", "to": "01-06"}` uses the days of [festive decorations](#festive-decorations): both are included, `MM-DD` comes back every year and `YYYY-MM-DD` is one edition. `decoration` ties an entry to a group of the decorations file, one entry per group. The days of that group then are its presence, so leave `stands` out. Different days are an error. A group without an entry works as before: it stands on its days and is lit with the street lamps. A decorations file needs no change.
- **Lit.** `"follows": "lamps"` switches with the street lamps. With `until` the lights go out at that time while the lamps stay on. An evening runs from noon to noon, so `"until": "01:00"` is an hour after midnight. Use `hours` instead of `follows` for fixed times. Such a light is dark on a weekday that `hours` leaves out. `level` is the share of full light, from 0 to 1, and 1 if left out.
- **Open.** `weekly` has the hours of `mon` to `sun`. **A weekday left out has unknown hours. An empty list is a confirmed closed day.** Leave a day out when no source gives it.
- **Dates.** A day in `dates` replaces that whole local day, also a day with unknown hours, and an empty list is a day off. `YYYY-MM-DD` is one day. `MM-DD` is that day of every year, for a holiday that keeps its date. `02-29` comes only in leap years.
- **Periods.** `periods` lists weekly hours for a part of the year, such as shorter winter hours. `from` and `to` follow the rules of `stands`. The `weekly` of a period replaces the usual week completely, so **a weekday that the period leaves out has unknown hours on those days**. If periods overlap, the first in the list counts.
- **Which hours count.** For each local day the first of these that exists: its full date, its yearly date, the first period that contains it, `weekly`. `hours` needs at least one of `weekly`, `dates` and `periods`, wherever it is used: for lights, opening hours and shows.
- **Intervals.** The start is included and the end is not. A day may have several, up to `24:00`. An end earlier than the start runs past midnight and belongs to the day it starts on. Above, Friday stays open until 01:00 on Saturday 7 March, although that Saturday has hours of its own.
- **Performs.** Each show has an `id` of its own in the calendar, and either a local `start` and `end` or `hours`. A show with `hours` runs in every interval of them, and its elapsed time begins again with each one. Shows may overlap. A time in the hour that the clocks skip in spring means the moment of the change, so the build refuses a dated show that lies wholly inside that hour.
- **Water.** An entry can govern fountains and boats that the scene already draws. Name them by ID in a list, or write `"all"` for every one in the district. An entry that names one comes before an entry for `"all"`.
  - `fountains` takes the `id` of the [fountains file](#choose-the-builders-for-your-place).
  - `boats` takes the `hydroId` of a route: `water-route-<id>` for a drawn [water service](WATER.md#4-add-a-seasonal-passenger-route-when-supported), the `route_id` for a GTFS one.

  Water runs while its entry stands and, if the entry has `performs`, only during a show. The dry basin and the piers are always there. A boat that no entry names appears, and a fountain that no entry names runs, only in the summer preview, as before. For water on an entry the calendar decides there too. In a scene with a timetable the preview opens at 08:00, so a show from 09:00 has not begun: add `time=12:00` to the link to see it. In a [joined city](MUNICIPAL.md#decorations-and-calendars-of-the-districts) this does not work yet: there only the summer preview decides.

  An entry is away on the days outside its `stands` rule. On the last day of the season, a show that runs past midnight ends at midnight.
- **Sources.** A rule or an entry may have a `source`, as a decoration group does: `name` and, if known, `url`, `license`, `date` and `status`. It joins the credits of the scene once, also when several rules repeat it. In a joined city it travels in the [file of its district](SCENES.md#calendar-areas). The calendar in the scene keeps only the `status`, so that the game can tell hours somebody published from hours you guessed. Use the [usual four words](SCENES.md#district-features): `Observed`, `Derived`, `Estimated` or `Synthetic`. Without a source, `status` may stand alone.

Fountains that run from May to September, 09:00 to 22:00, with `warm-months` a `stands` rule and `jets` a `performs` rule whose show has those `hours`:

```json
{"id": "fountains", "stands": "warm-months", "performs": "jets", "fountains": "all"}
```

The build also stops when a fountain or boat is not in the scene, when two entries name the same one, or when its entry does not stand on the `scenario_date` or `scenarioDate` of the summer preview.

The build stops at an unknown key, a rule that is missing, unused or of the wrong kind, an impossible date or time, an empty interval and hours of one week that overlap. The message names the entry or the rule and the field. A dated day may overlap hours that run over from the day before, and so may the first day of a period or the first day after it. The place is then open for both.

The calendar travels inside `scene.json` and holds no geometry. Only the instant of the city clock decides: with the same `date` and `time`, `season=` changes nothing. `season=summer` on its own still sets the clock to noon of the scenario day, or to 08:00 in a scene with a timetable, and the calendar follows the clock there. [The game's guide](../game/README.md#city-calendar) covers how to read the state and what happens when the clocks change.

[Lantern Fairground](../examples/fairground/calendar.json) is a small fictional example. Its stalls stay from 1 December 2026 to 6 January 2027, with a garland until 23:00, short hours on 24 December and a day off on the 25th. The hall has a projection over New Year and a lantern show on the Saturdays from 1 December to 6 January and on 13 December, every year. All of it is marked `Synthetic`. Four lanterns beside them come back every winter. Run `./city play fairground`, open the game with `?date=2026-12-24&time=22:59`, then with `time=23:00`: the garland goes out and the lanterns stay lit. The shows exist only as a schedule, so nothing is drawn on the hall.

A [city joined from districts](MUNICIPAL.md#decorations-and-calendars-of-the-districts) has the calendars of all of them, each named as `calendar_file` in the profile of its district. Two districts may use the same IDs. In a district opened on its own the whole calendar is part of the scene file, so keep it to the entries a visitor can meet.

New opening hours or a new edition of a fair need no new export of a released city either. See [Change the season of a released city](DEPLOY.md#change-the-season-of-a-released-city).

## Check open water

The `water` stage follows terrain corrections. It uses mapped surfaces and channels. Add [water checks and a seasonal service](WATER.md) for a waterfront. Use `./city water harbor-tiles --expect-surface harbour` to check the packaged geometry. Ornamental fountains have their own builder.

## Check a building height

How tall is the school in the second example? After [setup](../README.md#build-your-first-district), run these commands from the repository root.

```sh
./city build orchard
.venv/bin/python - <<'PY'
import json
from pathlib import Path

scene = json.loads(Path("generated/orchard/scene.json").read_text())
for building in scene["buildings"]["features"]:
    p = building["properties"]
    print(p["name"] or building["id"], f'{p["height_m"]:.1f} m', p["height_method"])
PY
```

Three storeys at 3.2 metres each give **9.6 metres**. [Orchard Grove](../examples/orchard/area.json) is synthetic. With real map data, that calculation is marked as an estimate.

## Optional Python helpers

The commands above use only the packages in `requirements.txt`. The lower-level `municipal_water` and `margin_streets` helpers read prepared PBF extracts and additionally need `osmium`. Install it with `.venv/bin/python -m pip install osmium` if you call these helpers directly.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Stage registry needs a newer Python | Create the virtual environment with Python 3.12 or newer. |
| Missing node or relation | Export the area again with complete references. |
| Empty map | Check coordinate order, the extract extent and the presence of building or highway tags. |
| Unknown recipe or missing target | Build once without the catalogue and check the IDs in the scene. |
| Checksum mismatch | Rebuild from the original inputs into a clean output directory. |
| `Warning: build --tiles did not read the profile key …` | No builder in a `--tiles` build looked that key up. Check its spelling against the suggested name, whether its builder belongs to a newer version, or whether another command (export, refine, facts, package) reads it. Shorter builds skip this check. |
