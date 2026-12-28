# Tyaicoon browser engine

[Project home](../README.md) · [Entry point](src/main.js) · [District format](../docs/SCENES.md) · [Deployment](../docs/DEPLOY.md)

The engine is a Three.js application. It runs in the browser, streams geometry around the camera, draws buildings and terrain, simulates vehicles, plays a dated timetable and loads discovery cards on demand. The current playable experience is city exploration. There is no company economy or campaign in this release.

## Launch a district

Run from the **repository root**. Use Python 3.12+, Node 24 and a browser with WebGL 2.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm --prefix game ci
./city play harbor
```

Open [the harbor](http://127.0.0.1:8000/?time=13:30&speed=1). The clock is local to the scene. The yellow shuttle reaches the square around 13:30. Select the tower and read its story. Stop with Ctrl+C. Run `./city play /absolute/path/to/area.json --port 8001` for your own [area profile](../docs/BUILD.md).

[`play`](../harness/engine.py) compiles the profile, exports tiles, stages a site in a temporary directory, builds the browser application with the chosen manifest URL and serves that site on loopback. Keep a permanent copy with `./city package harbor-tiles --engine --out ../harbor-release`. Keep the whole release together. The game expects HTTP and paths rooted at the host.

## Railway stations

Near a [configured platform](../docs/RAIL.md), open the train board, pick **Watch** for a dated call and use **Follow train** during the approach or departure. **View platform** returns to the station without changing time. The board distinguishes a saved service day from the current clock.

## Flights in motion

[Fly to another city](../docs/CITY-CARD.md) in opted-in builds. The button appears only while at least one other listed city can be reached. At an airport with a timetable it is inside the arrivals and departures. Check the destination address and select an airport. Escape cancels a departure. Skip flight goes straight to the other site. After touchdown the camera pulls back and returns control to you.

[Replay a service day](../docs/FLIGHT-DAY.md) from the city clock. In Now mode a configured [passenger board](../docs/FLIGHT-DAY.md#optional-dated-passenger-board) updates movement times. Click the runway, the apron or the terminal, or press **Flights**, for the arrivals and departures of the next 12 hours. A row with an arrow opens the aircraft and follows it. The card of an aircraft says who it is, what it is doing and what comes next; the codes and what is modelled are under Details.

One line above the hour names the next landing or take-off at the airport in view ([next-event.js](src/next-event.js)). In view means the camera is within 4.5 km of a runway and below 4 km, with some of the runway or a stand on the screen. The line counts down within an hour, gives the hour up to 12 hours ahead and is absent beyond that. Press it to see where it happens. **Skip to it** appears when the event is more than ten minutes away and moves the city clock to about 40 seconds before it; the clock button at the bottom left returns to now. A railway station with a timetable uses the same line. Another kind of place needs only a provider, described at the top of that file.

Run `npm run build:flights` here for the fictional practice field, with approach, landing, take-off, lighting and apron cameras.

## Aircraft gallery

Open `/aircraft.html` on the Vite development server to compare airframes, liveries and light phases on a synthetic apron. The normal city build excludes the catalogue. To build the [standalone gallery](../docs/AIRCRAFT.md), run `npm --prefix game run build:aircraft` from the repository root. Serve `game/output/aircraft-site` over HTTP and open `/aircraft.html`. The [paint guide](../docs/LIVERIES.md) covers airline withdrawal and checking missing codes.

## Opening and credits

See [authoring a city opening and credits](../docs/PRESENTATION.md). Use `?intro=3` to replay the first-visit sequence or `?intro=0` to go straight to the map. Click **Who made it?** to see a district's credit reel and open **Data & licences** for the source register. A district without a reel provides direct access to map credits.

## Edit the game

```sh
npm --prefix game run dev
```

Vite builds the sample data on startup and prints a local URL. Changes under `game/src` update during development. To use your own tiles, build them first and start Vite with their path.

```sh
./city build orchard --tiles
VITE_DEFAULT_SCENE=/generated/orchard-tiles/scene.json npm --prefix game run dev
```

Restart the dev server after rebuilding a district. It stages a snapshot of the requested package. A plain `npm --prefix game run build` writes application files to `game/dist`. The [package command](../docs/DEPLOY.md) puts both application and district into one release.

## Find the code

| I want to change | Start with | What to check |
| --- | --- | --- |
| Loading, scene composition and render loop | [main.js](src/main.js), [tiles.js](src/tiles.js), [tile worker](src/tile-worker.js) | Initial view, second view, cache and failed requests |
| Mouse, touch, keyboard and camera flights | [camera rig](src/camera-rig.js), [camera math](src/camera-math.js), [view defaults](src/experience.js) | Ground anchor, tilt, clipping and Home |
| Buildings and roofs | [architecture](src/architecture.js), [building fabric](src/building-fabric.js), [roof geometry](src/fabric-roofs.js) | Silhouette, courtyards, nearby ordinary buildings |
| Terrain, rivers and fountains | [land cover](src/land-cover.js), [water](src/hydrography.js), [ferry example](../docs/WATER.md), [basins](src/fountains.js), [jets](src/fountain-water.js) | Dry and operating states, waterline and bridge clearance |
| Day and night | [city clock](src/city-clock.js), [sun](src/sun.js), [street lights](src/street-lighting.js), [airfield lights and PAPI](src/airfield-lights.js), [festive decorations](src/decorations.js) and [lights on homes, under eaves, on balconies, in windows, at doors and on garden trees](src/festive-homes.js), [city calendar](src/city-calendar.js), [buildings](src/building-light.js) | Service date, zone, shadow direction and pavement |
| Road movement | [simulation](src/traffic-sim.js), [worker](src/traffic-worker.js), [drivers](src/traffic-drivers.js), [signals](src/traffic-signals.js), [drawing](src/road-traffic.js) | Lane placement, queues, intersection turns and vehicle counts |
| Bus movement and selection | [timetable](src/transit-service.js), [lane paths](src/transit-lane-path.js), [follow camera](src/transit-follow.js), [fleet geometry](src/vehicle-fleet.js) | Stops, vehicle body, trip direction and continuity |
| Search, selection, sharing and facts | [HUD](src/hud/hud.js), [selection](src/hud/selectable.js), [facts](src/hud/facts.js), [story lines](src/hud/discovery.js), [credits](src/hud/credits.js) | Click two neighbouring buildings and inspect their different sources |

## Share the engine with a city project

Keep one source for reusable code. Pin a Tyaicoon commit in your city project and use the same checkout for development. Keep the city's entry HTML, data, local artwork and profiles in its own repository. A city can use the engine directly through `./city play PROFILE` or link its source files into the application's tree.

For a linked application, keep the same directory layout and supply a local [city-settings.js](src/city-settings.js). It sets the title, opening scene, near-ground default, storage key and source labels. Optionally supply `walk` as a list of camera stops or `start({surveyMode, sceneUrl})` to initialise the host page. Keep browser side effects inside the function. Workers and Node tests may import the settings too.

With file links, set Vite `resolve.preserveSymlinks` and esbuild `preserveSymlinks` to true. Use `node --preserve-symlinks` for direct Node imports. That keeps scene profiles, local addresses, workers and dependencies relative to the application. Test a clean checkout before updating the pin. Contribute reusable changes [in the shared source](../AGENTS.md#when-a-module-is-missing).

### Precompute geometry for a local city preview

From the application's game directory, run the following command on a separate local copy of a version 3 bundle. Use the same city profiles and engine source for the script and the viewer build.

```sh
node scripts/bake-parents.mjs path/to/preview-tiles --min-level 1 --max-level 3 --fast --workers 4 --write-manifest
```

This replaces the copy's `scene.json` HLOD section and writes compressed binary files alongside it. The fast mode stores full precision arrays and uses more disk space. Add `--available-only` for a partial local download. Omit `--write-manifest` to print the result without installing it. Rebuild the viewer after changing geometry code. Serve the binary files as raw bytes with no additional gzip content encoding.

The viewer downloads groups on demand and builds missing or incompatible ones from the original tiles. During camera movement the default desktop scheduler admits new jobs when fewer than two workers are busy. This keeps several large mesh assemblies from arriving at once. The full pool resumes after 180 ms at rest. Explicit `?workers=N` and ordered capture bypass that scheduling. Use `?keepRecent=0` to disable the reversal cache for comparison.

### Panning across districts

The desktop scheduler shares one main-thread assembly turn per frame between tiles while moving. This gives the browser a chance to paint between chunks of a large forest. Individual chunks can still exceed the target time. The ordinary task scheduler takes over when the camera rests.

Trees use conservative bounds for blocks of 64 instances. Parts touching a view boundary still test individual trees and keep the existing exit margin. A lamp batch draws its visible instances first and retains the original feature IDs for selection. Its light pools remain active. Large static meshes skip leading and trailing runs of triangles outside the camera, with their original draw ranges restored after each draw. These changes leave the camera distances, shadow settings and model detail intact.

To check smoothness, repeat a sideways pan at the same camera distance and viewport size. Record long frame intervals separately for the first pass and the return. The first pass can include new tile builds, uploads and shader compilation. The return often reuses already prepared data.

### Answer a touch first

A touch is answered when the next frame is on the screen. While the map loads, a long task keeps that frame waiting. In the game view [turns.js](src/turns.js) splits such work: `await turn()` goes on at once until 8 ms are used up, then lets the browser run. After a press, a release or a key every pause waits for the next frame. The moves of a drag do not count, or the city would load slowly under the finger. Survey mode, captures and benchmarks never call `answerFirst()` and load as before.

This is for loading only. `loadingOver()` ends it once everything is ready (`scene-ready`), when the loading fails or the page is left, and when the WebGL context is lost. Tiles that arrive during a later pan are compiled and assembled without turns, and a press no longer holds them back.

The viewer is assembled in several tasks, and shader programs are handed to the driver one object at a time ([warmup.js](src/warmup.js)). Do not ask the driver about a program between two of them: it answers only after finishing the ones before.

To measure it, slow the processor down in Chrome (`Emulation.setCPUThrottlingRate`), send the page a press every 130 ms while it loads and take the time from the moment it is due to the task after the next animation frame. Compare the longest answer of each visit.

### Tiles that a long street reaches

A tile owns the streets that start in its square, and a long street can run far beyond it. When the manifest carries `content_bounds` for a tile, the viewer also wants that tile when the box of its content comes within 250 m of the eye (`REACH_M` in [tiles.js](src/tiles.js)), so a road does not stop at the edge of the square under the camera.

Those reach-only leaves (wanted for their content, not because their square is in range) are the cost that grows with the length and overlap of the streets, not with the radius, so a device with a tile ceiling treats them as a lower class. The profile setting `maxReachLeaves` (the `?reachLeaves=N` parameter overrides it, and `?reachLeaves=off` keeps every reach-only leaf and switches these rules off, for comparisons) is `Infinity` on the desktop profile, 2 on `low` and 1 on `minimal`. Under a ceiling:

- reach-only leaves are admitted nearest first, only while the leaves the view holds and needs (resident, building or about to start, without the reach-only ones) plus the leaf stay under the tile budget, and at most `maxReachLeaves` of them;
- they start after the leaves of the squares in view and never hold those back; a reach-only leaf starts only if the load under the ceiling, with every build in flight counted at the larger of the mean cost and its own, plus the leaf at its own cost, stays under the ceiling;
- under memory pressure they are released before any other tile, whatever their age, and a view that waits only for them counts as ready.

A view without a ceiling and without a limit (the desktop) keeps every reach-only leaf. The street of a refused leaf stops at the edge of the squares in view until the budget allows it. The box of a diagonal street still claims the whole rectangle; a coarser reach mask per tile in the build would let the viewer ask for less and is not done yet. `stats()` reports `reachWanted` and `reachAdmitted` for the current view.

## Camera and links

Drag the ground or use WASD and arrow keys. Scroll or pinch to zoom. Alt+drag or the middle mouse button rotates and tilts. Q and E rotate, R and F tilt, N points north and Home returns to the opening view. Double-click to fly to a point.

Use `?cam=longitude,latitude,distance_m,heading_deg,tilt_deg` to share a view. Use `?photo=longitude,latitude,height_m,heading_deg,tilt_deg,fov_deg,roll_deg` to stand at a point with any lens, as a photographer does, for example to compare the city with an old photograph. The height is above the ground, the tilt is above the horizon (negative looks down), `fov_deg` is the vertical angle of view and the roll is optional. In that view dragging turns the head, the wheel or a pinch changes the lens, WASD walk, Page Up and Page Down change the height, and Escape returns to the map view above the same place. The camera stays at least 0.4 m above the ground. This is a service mode with no button in the interface; on a phone, which has no Escape, leave it with Home or the compass. Combine `cam` with `names=1` or `survey=1`. Use `airfieldNetwork=1` on a scene with an airfield network to draw its taxi graph over the airfield (nodes, edges by kind, stands with their refs and nose bars, holds and exits; click two places for a route; `anRoutes=exit:ID>stand:ID;stand:ID>hold:ID` draws routes at once, `anAirfield=ID` picks an airfield; [airfield-network-debug.js](src/airfield-network-debug.js)). It is loaded on demand: a visit without the flag downloads none of it. Use `time=13:30` to pause at a fixed instant or `time=13:30&speed=1` to watch vehicles move from that time. Use `traffic=0` for a comparison without traffic and `perf=1` to inspect rendering costs ([Measure performance](#measure-performance)). Enable `ground=2` only when a near-ground index has been built and installed.

## Seasons

The 3D view follows the city clock's date. Without a clock it uses the viewer's local date at opening. The [profile calendar](../docs/BUILD.md#time-and-transport) in `experience.seasons` takes precedence over an optional `citySettings.seasons` in a linked application's [city-settings.js](src/city-settings.js). Both use the same four start dates.

Use `?date=2026-01-15` to run from the current city hour on that day, or add `&time=12:00` to pause at noon. A fixed `time`, `shots=1`, `bench=1` or `perf=report` defaults to summer unless you supply a date. An explicit `season=spring`, `summer`, `autumn` or `winter` overrides the calendar. The existing `season=summer` scenario also enables seasonal water service where available.

The cover follows the day, stretched to the length of each season in the calendar. With the northern defaults:

| Time | What changes |
| --- | --- |
| December to mid January | A first dusting grows to full snow. Water freezes once the cover is deep enough. |
| Mid February to mid March | The snow thaws. Broadleaf trees stand bare. |
| April and May | Leaves return tree by tree, pale at first. Short trees blossom in early May. |
| Mid September to mid October | Trees turn one after another. |
| Late October and November | Leaves fall. |

Conifers stay as they are. Each tree keeps its own turn and colour at every visit, from its id. `?snow=0.4` pins the cover on any day.

A host can import `setWeather` from [weather.js](src/weather.js) and call `setWeather({snow: 0.25})` for thin cover. The value is clamped to 0–1 and stays in effect until the next update or season change, even with the clock paused. `clearWeather()` returns to the calendar, and `weatherReport()` tells whether a report is shown.

A city with a [live snow provider](../docs/WEATHER.md) shows the snow on the ground today. A city with a weather report also gets a [weather button](../docs/WEATHER.md#the-weather-button) on the right: the current conditions and temperature, and a panel with the sources, a manual season and snow cover, and **Use live weather**. `setManualWeather({snow})` from weather.js sets the same manual cover and `setManualWeather(null)` ends it. A reading from a nearby weather station or a weather model replaces the calendar's cover while it is valid and the clock is live. `?weather=calendar` keeps the calendar.

The same weather report drives [rain, wet streets and overcast light](../docs/WEATHER.md#rain-and-street-surfaces). Try `?rain=heavy` in a game scene and choose **After rain** in the weather panel to watch puddles shrink. Look for reflections of the sky by day and street lamps at night. Try `?rain=fog`, `?rain=flurry` or `?rain=sleet` to compare [visibility, wind and snowfall](../docs/WEATHER.md#fog-wind-and-falling-snow). Use `?rain=storm` for intermittent lightning or `?rain=breeze` near trees. Switch from **Snow build-up** to **Thaw** to compare melting in sun and shadow at the same [simulated cover](../docs/WEATHER.md#lightning-tree-motion-and-changing-cover).

At 0.25, snow covers roughly a quarter of level ground in soft-edged white patches. Roofs follow the sun: the side turned from it whitens first and thaws last, and steep roofs shed sooner. Raise the cover and the same patches grow. Zoom out and unresolved patches blend into the average cover. Cleared roads stay clear and ice forms evenly on water.

## City calendar

[city-calendar.js](src/city-calendar.js) answers what stands, is lit, is open and performs at an instant of the city clock. It reads the scene's optional `calendar` and the days of its [festive decorations](../docs/BUILD.md#festive-decorations). It has no three.js, page or timer in it, and asking it never fetches a file.

```js
import {createCityCalendar, lightPower} from './city-calendar.js';

const calendar = createCityCalendar({calendar: data.calendar, decorations: data.decorations, formatter});  // the clock's formatter
const state = calendar.at('stall', clock.instant);
// {id: 'stall', present: true, lighting: {level: 1, followsLamps: true}, opening: 'closed', performances: []}
const power = lightPower(state.lighting, clock.lamps);
```

- `opening` is `open`, `closed`, `unknown` (nobody has given the hours of that weekday) or null for an entry without opening hours or one that does not stand now.
- `performances` lists every running show as `{id, elapsed}`, in seconds since its start. A show has either a `start` and an `end` or `hours` of its own. With `hours` it runs in each of their intervals, and `elapsed` counts from the start of the interval that is running. Where a recurring show overlaps a dated one, `elapsed` starts again at both edges of the dated show. With Friday 22:00 to 04:00 and a Saturday date of 01:00 to 02:00 it goes to 0 at 01:00 and back to four hours at 02:00. Draw a show from `elapsed` alone and it is right after a seek, a rewind or a direct link.
- `lighting` is null for an entry that has neither a lighting rule nor a decoration. A lighting rule with `hours` is dark on a weekday it does not list.
- An entry with a `decoration` and no `stands` rule stands in the days of its group.
- `atSite(site, instant)` lists the states of all entries at a site in the order of the calendar, and `sites()` the names of the sites. An unknown site gives an empty list.
- `ofDecoration(id, instant)` finds the state by decoration group. `nextChange(instant)` is the next instant at which anything but `elapsed` can change.

The state depends only on the instant and the clock's time zone. The viewer's time zone does not matter, and `season=` changes nothing when `date` and `time` are given. `?season=summer` on its own pins the clock to noon of the scenario day, or to 08:00 in a scene with a timetable, and the calendar follows that instant. An entry that does not stand is dark and silent and has no opening state, and no other entry is affected. Hours that run past midnight belong to the day they start on, so a day off does not cut short the night before.

The hours of a local day come from the first of these that has the day:

1. `dates` under the full date, `2026-12-25`. An empty list is a day off.
2. `dates` under the day of every year, `12-25`. `02-29` exists only in leap years.
3. The first of `periods` whose `from` and `to` contain the day, both included. `MM-DD` comes back every year and may cross New Year. The `weekly` table of the period replaces the usual one as a whole, so a weekday that it leaves out has unknown hours.
4. `weekly`.

The clock paints in the tick that reaches `nextChange`, so a garland goes out at 23:00 sharp while the lamps burn on. A jump over several boundaries paints once, at its destination. A paused clock stays idle.

Fountains and boats that an entry names follow it through [calendar-gates.js](src/calendar-gates.js). `gates.of('fountains', id)` is `{on}`, one object for everything on that entry, or null when no entry names the thing and the summer preview decides. The clock updates the gates before it paints, and `gates.watch` calls back when one has changed. To make another kind follow the calendar, add its key to `FOLLOWERS` in [city-calendar.js](src/city-calendar.js) and to `BINDINGS` in [calendar.py](../harness/calendar.py), and tell `check_bindings` there where the scene has the things it names.

Window light, facade light and advertising keep rules of their own.

Groups on the same lighting rule share one set of materials, so the number of materials grows with the distinct rules and not with the groups.

A calendar with a rule that cannot be evaluated is refused when it is created, with the entry and the field in the message. The viewer then warns in the console and shows the decorations in their own days.

When the clocks change, a local time in the calendar means the first instant at which the city clock has reached it. The rule is the same in every time zone:

| Local time | Instant | Example |
| --- | --- | --- |
| Skipped in spring | The change itself | Hours from 22:00 to 02:00 in Stockholm end when the clock jumps from 02:00 to 03:00. Hours from 02:30 begin then |
| Repeated in autumn | The first occurrence | A light that burns until 02:30 goes out at the first 02:30 and stays out |
| Midnight, where the change skips it | The first instant of the new day | On 24 April 2026 in Cairo the day begins at 01:00. Hours to 24:00 or 00:00 end there |

An interval that crosses the change is shorter or longer by the time skipped or repeated, and `elapsed` counts real seconds. An interval that lies wholly in the skipped time does not happen that day. Setting the clock by hand to a skipped or repeated time follows a rule of its own (`civilInstant` in [start-time.js](src/start-time.js)). The calendar then answers for the instant where the clock lands.

To add a venue or an effect, give it an entry in the calendar, keep the `calendar` made in [main.js](src/main.js) and read `at(id, clock.instant)` on the page's `city-time-change` event. A venue that knows only its place asks for the site:

```js
const here = calendar.atSite('Harbor square', clock.instant);
const open = here.some(state => state.opening === 'open');
```

The clock sends the event on every paint, boundaries included. Between paints only `elapsed` moves; read it again in each frame that draws the show.

In the browser console `window.__viewer.camera.calendar()` returns the instant, the lamp power, the next change and the state of every entry. `light` is an entry's power at that lamp power. `status` is how well the entry is known (such as `Observed` or `Estimated`), or null, and `statuses` has the same for each of its rules that says so, as in `{open: 'Estimated'}`. They change nothing in the state. `decorations()` beside it reports what is loaded and drawn.

### A city of many districts

A city joined from districts has no `calendar` or `decorations` in its manifest. It has `calendar_areas`, a short index with the id, the box and the file of each district. [calendar-areas.js](src/calendar-areas.js) reads it and answers the same questions as one calendar, and the viewer uses it for every scene. A scene of one district keeps its inline blocks, which are always in reach.

- A district is in reach while the camera is within `decorationMetres` of its box, the height of the camera included. It leaves at 1.25 times that. The distances are worked out again after the camera has moved 50 m.
- The file of a district is fetched when it comes into reach. Only districts in reach are evaluated, and `nextChange` is the earliest of theirs. A file that fails is asked for again for about a minute and a half. After that it is asked for once more whenever the camera moves, at most every 20 s, and as new when the camera comes back. When one arrives or leaves, `clock.refresh()` paints the instant again, also while the clock is paused.
- The file of a group is fetched when the group stands and its own box is in reach. Its geometry is freed when the camera leaves. At most `decorationGroups` groups exist at once, the nearest first. Decorations farther away are not drawn. A group whose file has failed takes no place from the others. It is asked for again when the calendar next changes, a district arrives or leaves, or the camera comes back, and gets its place when the file is in.
- The scene becomes ready after at most 3 s of waiting for its first districts (`START_WAIT_S`). What comes later is painted when it comes.
- A district file may have `sources`, in the shape of those of the manifest. Their credits ([map-credits.js](src/map-credits.js)) are shown while the district is loaded and in reach. A source that the manifest or another such district has is shown once.
- The calendars of the `calendarAreas` districts used last stay parsed, so coming back does not fetch them again.
- Entries, shows and groups are named `<area>/<local id>`, such as `old-port/stall`. The names of sites stay as they are: `atSite(site, instant)` answers from every loaded district and `atSite(site, instant, 'old-port')` from one.
- `at` gives null for an entry of a district that is not loaded or not in reach. A venue in such a city has to expect that and read again on `city-time-change`.

| [Device profile](src/device-profile.js) | high | low | minimal |
| --- | --- | --- | --- |
| `decorationMetres` | 3000 | 1500 | 1000 |
| `decorationGroups` | 48 | 16 | 8 |
| `calendarAreas` | 12 | 6 | 4 |

These values are first guesses and have not been measured on a phone.

In such a city `window.__viewer.camera.calendar()` lists the entries of the districts in reach and adds `counts`: the districts in the index, in reach, loaded, kept out of reach and loading, the district files fetched, and under `decorations` the groups listed and present, their fetches, materials and draw calls. For the same view only `index` may grow with the number of districts. The fetch counts add up over the visit.

## Traffic and public transport

A district with `traffic: true` supplies the lane network. To run cars, add an area `clock` and `road_traffic_file`. The [harbor profile](../examples/harbor/area.json) connects three inputs.

1. [Demand](../examples/harbor/traffic.json) contains seven Monday-first rows of 24 relative values in [0, 1]. Each entry in `mix` names a vehicle and its relative weight. The [traffic compiler](../harness/road_traffic.py) also supports cached detector records.
2. [Fleet](../examples/harbor/fleet.json) defines vehicle body types, length, width and height in metres, paint and a palette. The traffic profile resolves `fleet` relative to itself. For the scheduled fleet, `live_transit_fleet` resolves from the area. Give a tram model `"mode": "tram"`: a model with a `mode` serves only trips of that mode, and one without it can also be drawn for a tram when no tram model fits. Set `estimatedRoutes` only with a documented reason. The route's display colour is independent of the vehicle paint.
3. [Shuttle generator](../examples/harbor/timetable.py) reproduces the checked-in fictional GTFS ZIP. The `transit` object supplies `file`, `url`, `terms` and `date`. Match the clock date to the service date. A schedule is a planned trip. Actual positions come from a separate live feed: add `transit.realtime` as described in [live transit](../docs/LIVE_TRANSIT.md).

Scheduled transit follows along its paths (`transitFollow`, `?transitFollow=0` for the bare timetable). The follower is the state of a tick sequence, so a first use or a jump of the clock replays about 45 s of ticks. That replay runs in slices of at most 8 ms on the frames before the vehicles are drawn (`catchUpMs` in `transit-follow.js`); until it has caught up `index.ready()` is false and the viewer draws no transit, as it does while a lane simulation is not ready. Sliced or at once, the ticks and the result are the same. Screenshot runs (`?shots=1`) replay in one call.

The provisional water of the opening view is built the same way, in slices of about 8 ms (`installWaterSliced`, as the final water is), on a snapshot of the terrain loaded when it starts, so tiles arriving meanwhile do not change it. The viewer's first compiled frame still waits for it. Neither start-up step is a long task.

Two more start-up steps run in slices. The base ground map (4096 px RGBA, 64 MB on the desktop profile, 2048 px on the phone profile) is uploaded to the GPU in strips of 2 MB, about 6 ms of strips per slice (`uploadSliced` in `gpu-upload.js`, `GROUND_STRIP_BYTES` in `base-layer.js`), after the worker's result is built and before the base layer's `ready` settles; the first provisional frame therefore finds the map complete, and the group stays hidden until the last strip has landed. The mipmaps are generated once, after the last strip. `createBaseLayer` takes the frame yield as `pause`; screenshot runs (`?shots=1`) pass none and upload the map at the first draw in one call. An `ImageBitmap` from the worker was tried first and gave nothing on ANGLE/Metal: into the immutable storage three.js allocates, an `ImageBitmap` uploads as slowly as the typed array (about 90 ms at 4096 px), with identical texels.

On the desktop profile the main thread builds the lane network itself (the traffic worker builds its own copy). `buildNetwork` is a generator that yields every few hundred microseconds of work; `loadTrafficState` runs it in slices of about 8 ms with the frame yield (`buildNetworkSliced`, option `pause`) and gives the result to `createTrafficState` (`network`), so nothing starts on a half-built network. The one-call `buildNetwork` is what the worker, the screenshot runs and the tests use; both build the same lanes in the same order.

At city scale, [estimate trip origins and destinations](../docs/MUNICIPAL.md#where-trips-start-and-end) for the distant traffic layer. For another city, follow [fleet research](../docs/FIELDWORK.md#5-research-the-vehicles) before assigning models. If there are no dependable counts, label the traffic scenario as an estimate. Without schedule data leave scheduled service off.

## Measure performance

Without a `perf` parameter the page runs no instruments and renders exactly as before. All of these are opt-in:

| Parameter | What it does |
| --- | --- |
| `?perf=1` | Overlay and `window.__perf.snapshot()`. Renders on demand as usual. |
| `?perf=loop` | As `perf=1`, but draws every frame, so the CPU render time and GPU time are measured on every frame. |
| `?bench=1` | Scripted camera route in Survey mode (use `./city municipal bench`, or `node game/scripts/bench.mjs --url …`). The JSON result has per-segment figures and an `overall` block. |
| `?perf=report` | The route flown by itself in the game view on this device, then a full-screen report with **Copy** and **Share**. |
| `&benchTimeout=20` | With `bench=1` or `perf=report` on a tiled scene: seconds to wait for the tiles at each stop (default 20). |

What the overlay and the snapshot show:

- **Frame interval** (median / p95 / worst of the last 120 animation frames). A display locked to 60 Hz hides headroom in this figure.
- **`frameCostMs`**: the CPU time of `renderer.render` plus the GPU time of the same frame, per frame, with median and p95. It is not capped by vsync. Where GPU time is unavailable it is the CPU time alone and `basis` says `cpu`.
- **`gpu`**: the GPU time of the main pass (`gpuMainMs`) and of the shadow pass (`gpuShadowMs`), measured with `EXT_disjoint_timer_query_webgl2` queries. Results arrive a few frames late; a disjoint GPU event discards the queries in flight. The shadow pass only counts frames in which a cascade was drawn. **Caveat:** Safari, most phones and some headless or software GPUs do not offer the extension. Then `gpu` is the string `'unavailable'`, never zero, and the frame cost is CPU only. Browsers may also round the timer.
- **`long_tasks`**: long tasks (`longtask`, Chromium) and long animation frames (`long-animation-frame`, Chromium 123 and later) from page start: count, total, worst, and the last 20 entries with start and duration. A long animation frame names its slowest scripts. A browser without these entry types reports `'unsupported'`.

The bench keeps the GPU and frame-cost figures per segment (`gpu`, `frame_cost_median_ms`, `frame_cost_p95_ms`, `frames_over_50_ms`) and for the whole route (`overall`). `bench.mjs` prints a one-line summary on stderr and writes the whole result to its JSON.

`?perf=report` is for a phone without a debugger. After the scene is ready it flies the bench route (about 30 s; the screen is kept awake where the browser allows it), keeps the device profile that was chosen for this device (add `&profile=low` only to test another one) and shows a compact JSON summary: build, scene, user agent, device profile and the signals that chose it, canvas size and pixel ratio, per-segment frame intervals, frame cost, GPU time, draw calls and triangles, long tasks, tile memory, JS heap where the browser has one, and the first-frame, playable and scene-ready times. Its `startup` block says where the start went: the times of each step from the page to scene-ready (`src/startup.js`), the sums of the tile steps, how many files came from the browser's cache, shader programs and tile workers. Add `&time=12:00` for a comparable sun. Nothing is uploaded: the report leaves the device only if the person copies or shares it. The same object is in `window.__perf.report` once `window.__perf.reportDone` is true.

### Bench stops on a tiled scene

The overview route above suits a small single-file scene. A tiled city of tens of kilometres cannot be viewed from above in one piece, so a **tiled** scene flies a list of stops instead, for `?perf=report`, `?bench=1` and `scripts/bench.mjs` alike (`game/src/bench-route.js`). A scene that is not tiled keeps the overview route unchanged.

The scene manifest may list its own stops. Each uses the experience block's home-view fields, which are also the parts of the `cam=` URL parameter (`lon,lat,distance,heading,tilt`):

```json
"bench": {"stops": [
  {"name": "market square", "lon": 10.0123, "lat": 20.0456, "distance_m": 300, "heading_deg": 90, "tilt_deg": 65},
  {"name": "harbor", "cam": "10.0300,20.0400,2500,0,55"},
  {"name": "square at night", "lon": 10.0123, "lat": 20.0456, "distance_m": 300, "heading_deg": 90, "tilt_deg": 65, "hour": "22:00"}
]}
```

`name` is required and unique; `lon`, `lat` and `distance_m` (or `cam`) place the camera on the target ground point; `heading_deg` defaults to 0 and `tilt_deg` to 55; `hour` (`HH:MM`, the city's local time) is optional and sets the clock for that stop, a stop without it uses the hour the route started at. There are at most 12 stops, and an invalid entry is dropped with a console warning. Without a list, a tiled scene gets: `home` (the home view), `street` (300 m, looking lower), `district` (2.5 km), `far` (6 km, the cap for any derived stop, over the home target), `home-noon` (the home view at 12:00, so shadows are measured whatever the hour) and `home-night` (the home view at 22:00). The zoom range of the scene can drop stops it squeezes together.

Each stop is placed, waits until the wanted tiles are built (at most 20 s; the terrain that arrives moves the camera back onto the ground once), is held for 3 s and sampled. A stop whose wait ran out is marked `timeout` and still measured, so a slow connection or an oversized view cannot hang the report. The report lists `stops` by name with `status` (`settled` or `timeout`), `settle_ms`, `distance_m` and `hour`; every segment carries the same fields, and `bench.mjs` prints them on stderr. The manifest field is read as written: the build does not generate it.

## Check a change

```sh
npm --prefix game test
./city build harbor --tiles --preview
./city package harbor-tiles --engine --out ../harbor-check
node game/scripts/smoke.mjs ../harbor-check output/harbor --harbor --traffic
```

The smoke test needs Chrome and the locked Playwright dependency. It serves only the staged site, loads the clock and timetable, opens a tower card, moves the camera and saves screenshots at desktop and phone widths. A narrow desktop window does not measure phone GPU performance. Use [municipal tools](../docs/MUNICIPAL.md) for a repeatable camera path and tile budgets.

[Third-party notices](THIRD_PARTY.md) · [Contributing](../CONTRIBUTING.md)

## View controls and sharing

Open **Graphics** with the sliders below the names button. **Automatic** chooses a starting preset from the screen, input, memory and WebGL limits reported by the browser. A desktop with up to four hardware threads starts on Balanced when the scene supports it. After the scene is ready, turn the camera to see the average FPS over the last 120 moving frame intervals in the menu. At least 45 intervals are needed. Slow turns can change the recommendation. The running scene never switches presets by itself.

| Preset | Effect |
|---|---|
| High | Full desktop detail, resolution and traffic budgets |
| Balanced | Desktop foreground settings with a detailed radius of 1.2–4 km |
| Performance | A smaller render and traffic budget with a shorter view |
| Compact | Performance with a detailed radius of 0.7–1.5 km |
| Minimal | Lower resolution without traffic or transit |

Balanced and Compact use the distant building layer beyond the detailed radius. Far windows and street lighting can disappear at night. When the layer is unavailable the ordinary profile radius applies. **Apply & reload** keeps the camera and chosen hour. The only graphics preference saved in local storage is the preset name. Device signals and frame times stay in memory. Selecting Automatic clears the preference.

For comparison, `?profile=high`, `?profile=low` and `?profile=minimal` override the saved selection. Append `&detailRadius=short` to request the shorter detailed radius. Survey ignores personal preferences. The existing recovery mode can override a saved setting after a failed load on a constrained device.

The first visit teaches a pan, zoom and object selection in that order. One prompt is active at a time. Progress is local to the browser and origin. A previous tab's completed steps migrate to local storage when available. Storage failure leaves the lesson usable in memory.

Drag the marker or the bottom track horizontally to scrub the day. Taps, clicks and vertical gestures leave the time alone. The upper arc follows a drag and fades on release. Tap the hour for persistent presets and keyboard controls. The clock arrow to the left of the strip returns to current city time. The strip changes the thumb immediately and batches lighting updates by frame.

A touch-first device can open the system share sheet. Cancelling leaves the clipboard unchanged. Desktop and unsupported devices copy a link with confirmation. Hosts can use citySettings.prepareShare(url, night) to choose a static preview page and refreshShare(url, night) to keep an existing shared path in sync with camera changes. Keep the camera and selected time in the query. Use a document base for assets when serving the same game at nested URLs.

## Hidden discoveries

A city can opt into a collectible set in its own game/src/city-settings.js. The hook receives the scene pathname. Return null for other scenes, or return a promise for a module exporting profile. A profile owns the display text and stable IDs. Keep city names, stories, geographic anchors, custom shapes and the challenge URL in the host. A tiny fictional example follows.

```js
// In citySettings
discoveries: path => path === '/generated/harbor-tiles/scene.json' ? import('./harbor-finds.js') : null,

// In harbor-finds.js, use an existing clear spot inside a detailed tile.
export const profile = {
  city:'Harbor', heading:'Harbor Secrets', award:'Honorary Pilot', finish:'Every buoy accounted for.',
  storageKey:'harbor:secrets:v1', home:'/',
  items:[{
    id:'buoy', title:'Dry Dock', line:'That tide is very late.', fact:'The old quay used to be under water.',
    site:[0,0,20,0,1], icon:'M16 4v24M6 22q10 9 20 0',
    load:async()=>p=>p.part(0,1,0,g=>g.ball(0,0,0,1,1,1,'#da7951'),(group,t)=>{
      group.position.y=1+Math.sin(t*Math.PI);
    })
  }]
};
```

Replace the placeholder longitude and latitude with WGS84 coordinates. The other site values are yaw in degrees, height above local ground in metres and uniform scale. Set range in metres if a design needs a different camera distance from the 480 m default, up to 760 m. Draw local Y-up metre geometry facing +Z with box, ball, cyl, ring, rod and optional text from [miniature.js](src/hud/miniature.js). Shape rotations are radians. The part callback receives an absolute local pivot and normalized animation progress, with 0 for idle. Provide an identifiable idle state for reduced motion. Keep the 32 × 34 badge path legible as a small single-colour outline.

Only displayed detail tiles near the game camera get geometry. Static primitives share one vertex-coloured mesh per part. Resources are disposed on departure. The normal pointer classifier rejects drags, long presses and multiple fingers. Only deliberate taps on visible geometry should count. Review obstacles from both directions, the day/night appearance at ordinary zoom, carrier tile unload, touch reach and other clickable neighbours. No changes to the scene format or upstream GIS build are needed.

The counter follows the last onboarding step. A separate local record holds stable discovery IDs and an optional repeated delay. Locked slots reveal no clues in the collection. Unavailable storage falls back to one visit. Offline client code remains inspectable. A challenge shares the score with a clean home URL. Check native dismissal, manual copy and the downloadable card before release. See [progress tests](tests/secret-progress.test.js).

## Workplace windows

The game uses the local civil clock and solar darkness. A building activity table can set `lit_by_floor` for offices, industrial buildings and public services. At low occupancy the floor groups give way to a few individual rooms. A fixed building and room seed keeps the same desks lit as the camera moves. When mapped opening hours apply, the entrance closes on schedule and simulated upper floors taper over five hours. A separate ground-floor schedule takes precedence. The simulation makes no inference about actual attendance.

For an authored block, map its footprint key in `window_profiles.workplaces` to an object such as `{"glass":["#527584"],"bands":["#334759"],"storey_m":3.6}`. Match only the reviewed curtain wall and ribbon window finishes from the model. Vertical glazing receives light in the existing batched wall shader. Roofs, trim, authored roles and dark lifecycle states keep their treatment. The mapping controls simulated light independently of the recorded building purpose. A newer ISO-dated `reviewed` table in the bundled configuration supersedes an older scene table at the same clock site. Rebuild the viewer after changing the table. The coarse city stand-ins have no occupancy metadata and retain their generic glow.

### Distant landmarks and visits

For a rotational landmark in a massing catalogue (`configs/*-massing-profiles.json`), use its measured centre, footprint diameter and eave range to select one important building. Author `bands` as arrays of side count, six-digit sRGB hex colour and successive [height, radius] pairs in metres. Leave out the clock dial, arches and cross for a plain tower. Optional `litBands` lists zero-based bands to light at dusk, including in merged distant blocks. Verify the match in both the m1 and landmark layers and check the transition to the detailed model.

For the detailed model, use `window_profiles.steadyLights` keyed by building ID and finish colour. Each finish has a `min_m` and `max_m` above the lowest vertex plus an sRGB `tint`. Check the part boundaries so the band covers the intended side walls and leaves existing lighting roles intact.

For an optional local celebration, `citySettings.visitEffect({path,model,camera,scene,canvas,reducedMotion,requestRender})` may return a function invoked before drawing a game view with (target, hidden, timeMs). Return false from that function to detach. Keep calendar, location, presentation and cleanup in the city, and use real time for expiry even when the simulation is paused.

### Railway playback

Open the train board to watch a stop or ride a connected service. A scene
URL with `&ride=NUMBER` starts the dated journey at 8×. See the [rail guide](../docs/RAIL.md#ride-across-a-tiled-city)
for the data contract and browser checks.

The station board highlights all occupied platforms and supports filtering
long timetables by number, time, place or vehicle. A selected journey stays
in view alongside neighboring services. Check saloon lights after dusk.

### Watch a level crossing

On a [configured rail corridor](../docs/RAIL.md#road-level-crossings),
centre a road crossing and select **Watch train** for a dated replay.
Inspect warning lights, arm clearance, cars and pedestrians on both sides.
Use **Replay** while the crossing is closed to restart the approach.

For a configured [non-boarding ride](../docs/RAIL.md#non-boarding-demos),
open **Train demos** in the station sheet. **Trackside** watches a pass at
1×. **Follow** resumes the ride and **Exit** restores the original view.
