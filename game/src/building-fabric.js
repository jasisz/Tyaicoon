import * as THREE from 'three';
import {apartmentEntrances, panelBlock, panelBays} from './panel-blocks.js';
import {dormantFacadeTint} from './visible-ruins.js';
import {derivedRoofColor, mappedColor, renderedTones, wallOf} from './fabric-materials.js';
import {fabricRoof, roofCaps, roofFixtures, roofHousings, validRoofMutedLids} from './fabric-roofs.js';
import {entryIndexAt, entryTriangles} from './feature-ranges.js';
import {weldEntries, simplifyEntries, simplifierReady} from './geometry-optimize.js';

export const bayWidths = {plaster: 3.2, brick: 3.0, timber: 2.8, panel: 3.3, office: 2.1, kindergarten: 3.8, school: 5.2, university: 3.5, 'academic-court': 3.3, hall: 6, service: 3.7, shopfront: 4, rendered: 3.4, ...panelBays};
const tile = ['#9a5841', '#a76249', '#975440', '#8e6051', '#ad6c4a'];
const sheet = ['#747d7d', '#777771', '#6c797c', '#8b7669'];
const felt = ['#757877', '#868782', '#7a807e', '#828784'];
const mutedLid = new THREE.Color('#989e9b');

function seedFor(id) {
  let seed = 2166136261;
  for (const c of String(id)) seed = Math.imul(seed ^ c.charCodeAt(0), 16777619);
  return seed >>> 0;
}

const capCircle = Array.from({length: 10}, (_, i) =>
  new THREE.Vector2(Math.cos(i * Math.PI / 5), Math.sin(i * Math.PI / 5)));

// Heights and colours are illustrative. Keep the whole profile inside the
// reviewed diameter and the existing relief above the flat roof.
function appendRoofCaps(caps, bottom, eave, dropBelow, vertex) {
  const stem = new THREE.Color('#85746e'), shade = new THREE.Color('#423b38');
  const edge = new THREE.Color('#774d40'), rim = new THREE.Color('#b87f65'), cover = new THREE.Color('#ae9280');
  // Darken the neck under the overhang with vertex colours in the same roof batch.
  function side(a, b, low, high, from, to) {
    vertex(a, low, 0, 0, from); vertex(b, low, 0, 0, from); vertex(b, high, 0, 0, to);
    vertex(a, low, 0, 0, from); vertex(b, high, 0, 0, to); vertex(a, high, 0, 0, to);
  }
  for (const {centre, width: diameter} of caps) {
    if (diameter < dropBelow) continue;
    const top = eave + Math.min(.8, diameter), lip = top - .5 * diameter;
    const inner = capCircle.map(dir => centre.clone().addScaledVector(dir, diameter / 4));
    const outer = capCircle.map(dir => centre.clone().addScaledVector(dir, diameter / 2));
    for (let i = 0; i < capCircle.length; i++) {
      const j = (i + 1) % capCircle.length;
      side(inner[i], inner[j], bottom, lip, stem, shade);
      // Downward winding keeps the underside dark in winter.
      for (const p of [inner[i], inner[j], outer[j], inner[i], outer[j], outer[i]]) vertex(p, lip, 0, 0, shade);
      side(outer[i], outer[j], lip, top, edge, rim);
      for (const p of [centre, outer[i], outer[j]]) vertex(p, top, 0, 0, cover);
    }
  }
}

// The measured outline includes the cover. Inset the walls so the overhang
// stays inside it. Parents keep the silhouette without the narrow trim.
const housingHeight = 2.3;
function appendRoofHousings(housings, bottom, top, dropBelow, quad, vertex, roofColor) {
  const wall = new THREE.Color('#c4bdaf'), edge = new THREE.Color('#888680'), shade = new THREE.Color('#56534f');
  for (const {corners, width, depth} of housings) {
    if (width < dropBelow) continue;
    if (dropBelow > 0) {
      corners.forEach((p, i) => quad(p, corners[(i + 1) % 4], bottom, bottom, top, top, wall));
    } else {
      const [a, b, c, d] = corners, lip = top - .16;
      const u = b.clone().sub(a).multiplyScalar(.1 / width), v = d.clone().sub(a).multiplyScalar(.1 / depth);
      const inner = [a.clone().add(u).add(v), b.clone().sub(u).add(v), c.clone().sub(u).sub(v), d.clone().add(u).sub(v)];
      for (let i = 0; i < 4; i++) {
        const j = (i + 1) % 4;
        quad(inner[i], inner[j], bottom, bottom, lip, lip, wall);
        for (const p of [inner[i], inner[j], corners[j], inner[i], corners[j], corners[i]]) vertex(p, lip, 0, 0, shade);
        quad(corners[i], corners[j], lip, lip, top, top, edge);
      }
    }
    for (const i of [0, 1, 2, 0, 2, 3]) vertex(corners[i], top, 0, 0, roofColor);
  }
}

// A polygon entirely inside a strip of width 6 m has area at most three
// times its perimeter. Count courtyards too so narrow wings stay protected.
function broadRoof(rings) {
  let area = 0, perimeter = 0;
  for (const [i, ring] of rings.entries()) {
    area += (i ? -1 : 1) * Math.abs(THREE.ShapeUtils.area(ring));
    for (let j = 0; j < ring.length; j++) perimeter += ring[j].distanceTo(ring[(j + 1) % ring.length]);
  }
  return area > 3 * perimeter;
}

// The outer wall nearest to `fabric.door`, the place [east, north] in metres from the middle of the bounding box where the build puts
// the door so that it faces a road (harness/front_doors.py). It has to be long enough for a door.
function doorWall(spans, ring, door) {
  const {min, max} = new THREE.Box2().setFromPoints(ring), spot = min.clone().add(max).multiplyScalar(.5).add(new THREE.Vector2(...door));
  const line = new THREE.Line3(), point = new THREE.Vector3(spot.x, spot.y, 0), near = new THREE.Vector3();
  let best, least = Infinity;
  for (const span of spans) {
    if (!span[3] || !(span[2] > 4)) continue;
    line.start.set(span[0].x, span[0].y, 0);
    line.end.set(span[1].x, span[1].y, 0);
    const away = line.closestPointToPoint(point, true, near).distanceTo(point);
    if (away < least) [best, least] = [span, away];
  }
  return best;
}

// Plain steps from the floor behind a door down to the ground, as harness/front_doors.py chose them: a landing at the door, then a
// flight straight out or along the wall to the left or right as seen from outside. Every step is a block without the
// faces that the wall or the step above it hides.
const stepRiser = .19, stepTread = .3, landingDepth = 1.1, stepWidth = 1.7, mostSteps = 12, railFrom = 1, railHeight = .95, railWidth = .05;
function doorSteps(side, spot, outside, floor, elevation, vertex) {
  const sign = side === 'left' ? 1 : side === 'right' ? -1 : 0;
  // `outside` turned by a quarter: to the left as seen from outside, in the plane with north up.
  const along = new THREE.Vector2(outside.y, -outside.x).multiplyScalar(sign || 1);
  const at = (s, d) => spot.clone().addScaledVector(along, s).addScaledVector(outside, d);
  const ground = p => elevation(p.x, -p.y);
  let count = 1, foot;
  for (; ; count++) {
    const far = (count - 1) * stepTread;
    foot = ground(sign ? at(stepWidth / 2 + far, landingDepth / 2) : at(0, landingDepth + far));
    if ((floor - foot) / count <= stepRiser || count === mostSteps) break;
  }
  const top = new THREE.Color('#b6b3a9'), face = new THREE.Color('#918e86'), up = new THREE.Vector3(0, 0, 1);
  // Corners in order around the face, turned so that it looks along `look` (x, north, up).
  function quad(corners, look, color) {
    const [p, q, r] = corners.map(([xy, y]) => new THREE.Vector3(xy.x, xy.y, y));
    const order = q.sub(p).cross(r.sub(p)).dot(look) > 0 ? [0, 1, 2, 0, 2, 3] : [0, 2, 1, 0, 3, 2];
    for (const i of order) vertex(corners[i][0], corners[i][1], 0, 0, color);
  }
  function block(s0, s1, d0, d1, y, joined = false) {
    const corners = [at(s0, d0), at(s1, d0), at(s1, d1), at(s0, d1)], low = Math.min(...corners.map(ground), foot) - .15;
    quad(corners.map(p => [p, y]), up, top);
    for (const [i, j, look] of [[3, 2, outside], [1, 2, along], ...(joined ? [] : [[0, 3, along.clone().negate()]])]) {
      quad([[corners[i], low], [corners[j], low], [corners[j], y], [corners[i], y]], new THREE.Vector3(look.x, look.y, 0), face);
    }
  }
  block(-stepWidth / 2, stepWidth / 2, 0, landingDepth, floor);
  for (let i = 1; i < count; i++) {
    const y = floor - i * (floor - foot) / count, from = (i - 1) * stepTread;
    if (sign) block(stepWidth / 2 + from, stepWidth / 2 + from + stepTread, 0, landingDepth, y, true);
    else block(-stepWidth / 2, stepWidth / 2, landingDepth + from, landingDepth + from + stepTread, y);
  }
  // Where the flight or a corner of the landing is more than a metre above the ground there is a plain handrail: along the open
  // sides of the landing and down the flight.
  if (floor - Math.min(foot, ...[-1, 1].map(s => ground(at(s * stepWidth / 2, landingDepth)))) <= railFrom) return;
  const metal = new THREE.Color('#4d4f4e'), far = (count - 1) * stepTread, end = floor - far / stepTread * (floor - foot) / count;
  const s1 = stepWidth / 2 - railWidth, d1 = landingDepth - railWidth, wide = new THREE.Vector3(along.x, along.y, 0), front = new THREE.Vector3(outside.x, outside.y, 0);
  const rows = sign ? [[[-s1, .1, floor], [-s1, d1, floor], [s1, d1, floor], [s1 + far, d1, end]]]
    : [-s1, s1].map(x => [[x, .1, floor], [x, d1, floor], [x, d1 + far, end]]);
  // A bar is two crossed plates, so that it has a width from everywhere.
  function bar(p, q, plates) {
    for (const plate of plates) {
      const w = plate.clone().multiplyScalar(railWidth / 2);
      quad([p.clone().sub(w), q.clone().sub(w), q.clone().add(w), p.clone().add(w)].map(v => [new THREE.Vector2(v.x, v.y), v.z]), up, metal);
    }
  }
  for (const row of rows) {
    const feet = row.map(([s, d, y]) => new THREE.Vector3(at(s, d).x, at(s, d).y, y)), hands = feet.map(p => p.clone().setZ(p.z + railHeight));
    for (let i = 1; i < row.length; i++) {
      bar(feet[i], hands[i], [wide, front]);
      bar(hands[i - 1], hands[i], [up, row[i][0] === row[i - 1][0] ? wide : front]);
    }
  }
}

// Appends one footprint's walls and roof to shared output arrays and returns the vertex ranges it
// wrote: walls are [start, wallEnd), the roof and its fittings [wallEnd, end). Normals are not written;
// the geometry is non-indexed, so computeVertexNormals gives face normals, except on irregular hip
// roofs, whose smooth surface normals are returned in `surfaceNormals` from `surfaceStart`.
// `uvOrigin` ([x, z] of the frame origin in the scene frame) keeps roof texture phase independent of the tile.
// `dropBelow` (metres, HLOD parents): doors, balconies and roof plant narrower than this are left out; the
// shell, roof and bands always stay (docs/MUNICIPAL.md). A shopfront wall is two textures: [start, groundEnd) is
// the ground floor (display windows, fascia, doors), [groundEnd, wallEnd) the storeys above it, whose v starts
// at 1 so the night shader keeps reading the ground profile for the shop floor only; every other family has
// groundEnd === wallEnd. `roofGrid` (metres, far parents from L2 up, hlod.js): irregular
// hips are cut on that grid, and each wall is one quad from the ground to the eave, without the plinth, trim, upstand,
// entrance and balcony bands, which are under 1 m tall (REPORT.md section 21). `roofDetail` (leaf tiles, info.roofDetail,
// fabric-roofs.js ROOF_DETAILS): a cheaper roof surface only, the walls, bands and doors stay as in the full leaf; parents ignore it.
export function appendOrdinaryBuilding(feature, shape, base, elevation, out = {positions: [], uvs: [], colors: []}, uvOrigin = [0, 0],
                                       {dropBelow = 0, entranceDropBelow = dropBelow, roofGrid = 0, roofDetail = '', walkEndAt} = {}) {
  const {positions, uvs, colors} = out;
  const start = positions.length / 3;
  const {fabric, height_m: height, floors} = feature.properties;
  const {family, roof} = fabric;
  const shop = family === 'shopfront', rendered = family === 'rendered' || family === 'panel-renovated';
  const seed = seedFor(feature.id);
  const flat = roof === 'flat';
  const {rings, faces, faceSamples, ends, rise, axis, aboveEave, surfaceNormal, interior, clearance} = fabricRoof(shape, roof, height, {minGrid: roofGrid, detail: roofGrid ? '' : roofDetail});
  const finish = feature.properties.finish ?? {};
  const plan = feature.properties.roof_plan;
  // `fabric.roof_finish` is the city's default for the family (harness/ordinary_defaults.py); a mapped material or a roof plan wins.
  const roofFinish = plan?.finish ?? (finish.roof_material === 'roof_tiles' ? 'tile' : finish.roof_material ? 'metal'
    : fabric.roof_finish ?? (flat ? 'felt' : (family === 'academic-court' || ['plaster', 'brick', 'shopfront'].includes(family) && (seed >>> 12) % 6) ? 'tile' : 'metal'));
  const palette = roofFinish === 'felt' ? felt : roofFinish === 'tile' ? tile : sheet;
  const roofColor = new THREE.Color(mappedColor(finish.roof_color) ?? plan?.color
    ?? derivedRoofColor(feature.properties) ?? palette[(seed >>> 8) % palette.length]);
  // A rendered block's parapet and eave band are a near-neutral cap tone and its plinth a muted grey-brown, both
  // derived from the wall (renderedTones). The bands sample the wall texture at its corner and multiply it by their
  // vertex colour, so the colour is the tone divided by the wall, which makes the tone the colour that is seen.
  const isPanelBlock = Object.hasOwn(panelBays, family);
  const mappedWall = mappedColor(finish.wall_color);
  const wallColor = mappedWall ? finish.wall_color : mappedColor(fabric.wall_color) ?? finish.wall_color;
  const panelPaint = value => isPanelBlock && !roofGrid && !mappedWall && typeof value === 'string'
    && /^#[0-9a-f]{6}$/i.test(value) ? value : null;
  const gableColor = panelPaint(fabric.gable_color);
  const balconyColor = family !== 'panel-renovated' && panelPaint(fabric.balcony_color);
  const tones = rendered ? renderedTones(wallOf(family, seed, wallColor)) : null;
  const texel = rendered || gableColor || balconyColor ? new THREE.Color(wallOf(family, seed, wallColor)) : null;
  // Blank ends and balcony fronts sample the wall layer. Paint lighter than
  // that base may need a multiplier above one in a linear colour channel.
  const seen = (tone, limit = 1) => {
    const c = new THREE.Color(tone);
    return c.setRGB(Math.min(limit, c.r / Math.max(texel.r, .02)), Math.min(limit, c.g / Math.max(texel.g, .02)), Math.min(limit, c.b / Math.max(texel.b, .02)));
  };
  const trim = tones ? seen(tones.cap) : new THREE.Color(family === 'timber' ? '#cac2aa' : flat ? '#a4a7a3' : '#c9bdab');
  const plinth = tones ? seen(tones.plinth) : new THREE.Color('#968f83');
  const parapetFace = tones ? trim.clone().multiplyScalar(.85) : plinth;
  const white = new THREE.Color(dormantFacadeTint(feature.properties));
  const cap = Math.min(rendered ? 0.3 : 0.25, height * 0.06);
  const plastered = isPanelBlock && family !== 'panel-renovated' && fabric.wall_finish === 'plaster';
  const canFitPlant = !plan && flat && height > 7 && (isPanelBlock || ['office', 'panel', 'hall', 'rendered'].includes(family));
  // The generic unit needs a 3 m incircle in one triangle. A stepped roof can
  // have only thin triangles even where several checked units fit across seams.
  // Keep the same eave height at every LOD, including parents that omit the units.
  const checkLayout = canFitPlant && fabric.roof_fixtures && isPanelBlock && clearance <= 3;
  const layout = checkLayout && broadRoof(rings) && roofFixtures(fabric.roof_fixtures, rings);
  const plant = canFitPlant && (clearance > 3 || !!layout);
  // Validate the full layout even at distances that omit the housings.
  // A conflict must never move the deck as a fitting drops out of view.
  const housingRows = isPanelBlock && fabric.roof_housings;
  const fixtures = plant && (dropBelow <= 5 || housingRows) && fabric.roof_fixtures &&
    (layout || roofFixtures(fabric.roof_fixtures, rings));
  const caps = fixtures && fabric.roof_caps && (housingRows || !roofGrid && dropBelow <= 1) &&
    roofCaps(fabric.roof_caps, rings, fixtures);
  const housings = fixtures && housingRows && roofHousings(housingRows, rings, fixtures, caps);
  // A city that builds without chimneys says so in its defaults (`fabric.chimney: false`).
  const stack = !flat && clearance > 1.4 && height > 4 && fabric.chimney !== false && ['plaster', 'brick', 'timber', 'shopfront'].includes(family);
  const relief = Math.max(plant ? .8 : 0, ...(plan?.runs ?? []).map(run => run.rise_m));
  // Reserve the housing height inside the recorded envelope. Keep the
  // original eave for estimating storeys when no floor count was supplied.
  const originalEave = base + height - rise - relief;
  const roofDeckY = housings ? base + height - housingHeight : flat ? originalEave - cap * .6 : originalEave;
  const eave = housings ? roofDeckY + cap * .6 : originalEave;
  const sill = base + Math.min(height * 0.08, 0.48);
  const wallTop = eave - cap;
  // Storeys of a building with no mapped count: the city's metres per storey (`fabric.storey_m`), else 3.25 m (a hall 6.5 m).
  const levels = Math.max(1, floors || Math.round((originalEave - cap - sill - (shop ? .8 : 0)) / (family === 'hall' ? 6.5 : fabric.storey_m ?? 3.25)));
  // A shop floor is a little taller than the storeys above it, which keep at least 2.7 m.
  const storey = (wallTop - sill) / levels;
  const ground = shop && levels > 1 ? Math.max(storey, Math.min(storey * 1.25, 4.2, wallTop - sill - 2.7 * (levels - 1))) : wallTop - sill;
  function vertex(p, y, u, v, color) {
    positions.push(p.x, y, -p.y);
    uvs.push(u, v);
    colors.push(color.r, color.g, color.b);
  }
  function quad(a, b, lowA, lowB, highA, highB, color, repeat = 0, rows = 0, from = 0, fromU = 0) {
    vertex(a, lowA, fromU, from, color); vertex(b, lowB, repeat, from, color); vertex(b, highB, repeat, rows, color);
    vertex(a, lowA, fromU, from, color); vertex(b, highB, repeat, rows, color); vertex(a, highA, fromU, rows, color);
  }
  const spans = [], upper = [];
  const panels = isPanelBlock && !roofGrid ? panelBlock(rings[0], family, levels, sill, wallTop, seed, white, dropBelow, vertex, {
    gableTint: gableColor ? seen(gableColor, Infinity).multiply(white) : white,
    balconyTint: balconyColor ? seen(balconyColor, Infinity).multiply(white) : null,
    entranceColor: panelPaint(fabric.entrance_color),
    entrances: fabric.panel_entrances,
  }) : null;
  const apartments = fabric.apartment_entrances && !roofGrid && !panels &&
    apartmentEntrances(rings[0], family, levels, sill, wallTop, seed, white, entranceDropBelow, vertex, fabric.apartment_entrances, elevation);
  for (const ring of rings) {
    ring.forEach((a, i) => {
      const b = ring[(i + 1) % ring.length], length = a.distanceTo(b);
      // Short survey cuts can belong to a full facade. Real returns keep their trim.
      const split = length < 1.4 && ring === rings[0] && panels?.runLength(i) >= 1.4;
      if (length < 0.01 && !split) return;
      spans.push([a, b, length, ring === rings[0], split]);
      if (length < 1.4 && !split && !roofGrid || family === 'canopy') return;
      const bays = Math.max(1, Math.round(length / bayWidths[family]));
      if (roofGrid) quad(a, b, elevation(a.x, -a.y) - 0.15, elevation(b.x, -b.y) - 0.15, eave, eave, white, bays / 3, levels);
      else if (panels) panels.wall(a, b, length, i, ring === rings[0]);
      else if (shop) {
        quad(a, b, sill, sill, sill + ground, sill + ground, white, bays / 3, 1);
        if (levels > 1) upper.push([a, b, bays / 3]);
      } else if (!apartments || ring !== rings[0] || !apartments.wall(a, b, length, i, bays, quad)) {
        quad(a, b, sill, sill, wallTop, wallTop, white, bays / 3, levels);
      }
    });
  }
  const groundEnd = positions.length / 3;
  for (const [a, b, repeat] of upper) quad(a, b, sill + ground, sill + ground, wallTop, wallTop, white, repeat, levels, 1);
  const wallVertices = positions.length / 3;
  for (const [a, b, length, exterior, split] of roofGrid ? [] : spans) {
    const bottomA = elevation(a.x, -a.y) - 0.15, bottomB = elevation(b.x, -b.y) - 0.15;
    if (family === 'canopy') {
      // Only the perimeter supports reach the ground under a mapped open roof.
      const corners = [[-0.12, -0.12], [0.12, -0.12], [0.12, 0.12], [-0.12, 0.12]]
        .map(([dx, dy]) => new THREE.Vector2(a.x + dx, a.y + dy));
      corners.forEach((p, i) => quad(p, corners[(i + 1) % 4], bottomA, bottomA, wallTop, wallTop, plinth));
    } else {
      quad(a, b, bottomA, bottomB, sill, sill, plinth);
      if (length < 1.4 && !split) quad(a, b, sill, sill, wallTop, wallTop, trim);
    }
    quad(a, b, wallTop, wallTop, eave, eave, trim);
    if (flat && length > .75 && family !== 'canopy') {
      const ring = exterior ? rings[0] : rings.find(r => r.includes(a));
      const left = (THREE.ShapeUtils.isClockWise(ring) ? -1 : 1) * (exterior ? 1 : -1);
      const inset = new THREE.Vector2(a.y - b.y, b.x - a.x).multiplyScalar(left * .20 / length);
      const innerA = a.clone().add(inset), innerB = b.clone().add(inset);
      for (const p of [a,b,innerA,b,innerB,innerA]) vertex(p,eave,0,0,trim);
      quad(innerA,innerB,eave-cap,eave-cap,eave,eave,parapetFace);
    }
  }
  // The generic panel balconies use the longest wall, and so does the single door when the build names no other.
  // Of walls that are equally long within a centimetre it is the first one. Rounding must not choose, because the build puts
  // decorations on the same door (harness/festive_homes.py).
  const widest = spans.reduce((best, span) => span[3] && !(span[2] <= best?.[2] + .01) ? span : best, undefined);
  const entrance = fabric.door && !roofGrid ? doorWall(spans, rings[0], fabric.door) ?? widest : widest;
  if (panels) panels.fittings(quad, elevation, spans, walkEndAt);
  else if (apartments) apartments.fittings(walkEndAt);
  else if (!roofGrid && entrance && entrance[2] > 4 && !['canopy', 'service'].includes(family)) {
    const [a, b, length] = entrance;
    const direction = b.clone().sub(a).normalize();
    const outside = new THREE.Vector2(direction.y, -direction.x)
      .multiplyScalar(THREE.ShapeUtils.isClockWise(rings[0]) ? -1 : 1);
    const bays = Math.max(1, Math.round(length / bayWidths[family]));
    // A shopfront's door bay is the middle of its three-bay texture repeat: the bay nearest the middle that is one in three.
    const doorBay = shop ? Math.min(bays - 1, Math.max(0, Math.round(((bays - 1) / 2 - 1) / 3) * 3 + 1)) : Math.floor(bays / 2);
    const center = a.clone().lerp(b, (doorBay + 0.5) / bays);
    // Where the ground is lower than the floor, the build says how the door is reached: over steps, or at the ground.
    // Under an eave too low for a door at the floor it is a hatch down to the ground.
    const lintel = Math.min(wallTop, base + 2.45), low = elevation(center.x, -center.y);
    const steps = !['out', 'left', 'right', 'down'].includes(fabric.steps) ? null : lintel - base < 1.9 ? 'down' : fabric.steps, down = steps === 'down';
    const threshold = steps && !down ? base : low, floor = down ? low : base;
    const head = Math.min(wallTop, floor + 2.45);
    // The frame of a low door covers the window it stands in, up to where the frame of any other door ends.
    const frame = head > base + .9 ? lintel : head;
    function door(width, bottom, top, offset, color) {
      if (width < dropBelow) return;
      const c = center.clone().addScaledVector(outside, offset);
      quad(c.clone().addScaledVector(direction, -width/2), c.clone().addScaledVector(direction, width/2),
        bottom, bottom, top, top, new THREE.Color(color));
    }
    // A group-room sunshade, wide school entry or recessed-looking glazed lobby reads at block scale.
    const porch = {kindergarten: [5, 1.8, '#d5a246'], school: [8, 2.4, '#a18d79'], university: [7, 2, '#829393']}[family];
    if (porch && length > porch[0]+1 && head > threshold+1.5) {
      const [width, depth, finish] = porch, shade = new THREE.Color(finish);
      const left = center.clone().addScaledVector(direction, -width/2), right = center.clone().addScaledVector(direction, width/2);
      const frontL = left.clone().addScaledVector(outside, depth), frontR = right.clone().addScaledVector(outside, depth);
      const top = head + .32;
      for (const p of [left, right, frontR, left, frontR, frontL]) vertex(p, top, 0, 0, shade);
      for (const [p,q] of [[left,frontL],[frontL,frontR],[frontR,right]]) quad(p,q,head,head,top,top,shade);
      door(width*.68, threshold, head, .04, '#526b70');
    }
    door(1.65, threshold, frame, 0.055, '#c6bbab');
    door(1.32, threshold, head - 0.14, 0.065, '#504e46');
    door(0.94, (head < lintel ? floor : base) + 1.0, head - 0.32, 0.075, '#697e7c');
    if (steps && !down && dropBelow <= .3) doorSteps(steps, center, outside, base, elevation, vertex);
  }
  if (!roofGrid && family === 'panel' && widest && levels > 1 && 0.85 >= dropBelow) {
    const longest = widest[2];
    const slab = new THREE.Color('#a69f93'), parapet = new THREE.Color('#c4bcb0');
    for (const [a, b, length, exterior] of spans) {
      if (!exterior || length < Math.max(16, 0.7 * longest)) continue;
      const direction = b.clone().sub(a).normalize();
      const depth = new THREE.Vector2(direction.y, -direction.x)
        .multiplyScalar(THREE.ShapeUtils.isClockWise(rings[0]) ? -0.85 : 0.85);
      const bays = Math.max(1, Math.round(length / bayWidths.panel)), bay = length / bays;
      for (let k = 2; k < bays; k += 3) {
        const left = a.clone().addScaledVector(direction, (k + 0.12) * bay);
        const right = a.clone().addScaledVector(direction, (k + 0.88) * bay);
        const frontL = left.clone().add(depth), frontR = right.clone().add(depth);
        for (let floor = 1; floor < levels; floor++) {
          const y = sill + storey * floor;
          for (const p of [left, right, frontR, left, frontR, frontL]) vertex(p, y, 0, 0, slab);
          for (const [p, q] of [[left, frontL], [frontL, frontR], [frontR, right]]) {
            quad(p, q, y - 0.12, y - 0.12, y + Math.min(0.78, storey * 0.3), y + Math.min(0.78, storey * 0.3), parapet);
          }
        }
      }
    }
  }
  for (const [a, b] of ends) {
    const ha = aboveEave(a), hb = aboveEave(b);
    // A rendered gable end is wall, not trim.
    if (ha + hb > 0.001) quad(a, b, eave, eave, eave + ha, eave + hb, rendered ? white : trim);
  }
  const surfaceStart = positions.length / 3;
  let sampleIndex = 0;
  for (const face of faces) {
    for (const p of face) {
      // Irregular hips: aboveEave(p) is faceSamples[...].height, precomputed per face vertex.
      const y = eave + (faceSamples ? faceSamples[sampleIndex++].height : aboveEave(p));
      const px = p.x + uvOrigin[0], py = p.y - uvOrigin[1];
      const u = px * axis.x + py * axis.y, v = -px * axis.y + py * axis.x;
      // The slight recess on flat roofs leaves the actual perimeter upstand visible.
      vertex(p, flat ? roofDeckY : y, u / 2.4, v / 2.4, roofColor);
    }
  }
  if (fixtures) {
    // Keep these in the roof batch for the same material and seasonal pass.
    // Lid indices always refer to the full input order, before distance filtering.
    const body = new THREE.Color('#89908e'), lid = new THREE.Color('#e7e9e9');
    const muted = isPanelBlock && !roofGrid && validRoofMutedLids(fabric.roof_muted_lids, fixtures.length)
      ? new Set(fabric.roof_muted_lids) : null;
    const bottom = roofDeckY;
    for (let index = 0; index < fixtures.length; index++) {
      const {corners, width, depth} = fixtures[index];
      if (roofGrid || width < dropBelow) continue;
      const top = eave + Math.min(.8, depth * .6);
      const cover = muted?.has(index) ? mutedLid : lid;
      corners.forEach((p, i) => quad(p, corners[(i + 1) % 4], bottom, bottom, top, top, body));
      for (const i of [0, 1, 2, 0, 2, 3]) vertex(corners[i], top, 0, 0, cover);
    }
    if (caps && !roofGrid && dropBelow <= 1) appendRoofCaps(caps, bottom, eave, dropBelow, vertex);
    if (housings && !roofGrid) appendRoofHousings(housings, bottom, base + height, dropBelow, quad, vertex, roofColor);
  } else if ((plant || stack) && (plant ? 3.3 : 0.82) >= dropBelow) {
    // The incircle stays inside a single roof triangle, including on courtyard footprints.
    const across = new THREE.Vector2(-axis.y, axis.x);
    const w = plant ? 1.65 : 0.41, d = plant ? 0.85 : 0.32;
    const corners = [[-w, -d], [w, -d], [w, d], [-w, d]].map(([u, v]) =>
      interior.clone().addScaledVector(axis, u).addScaledVector(across, v));
    const bottom = eave + Math.min(...corners.map(aboveEave)) - 0.2;
    const top = Math.min(base + height, eave + Math.max(...corners.map(aboveEave)) + (plant ? 0.8 : 0.95));
    const body = new THREE.Color(plant ? '#8a9391' : '#985f48');
    const lip = new THREE.Color(plant ? '#b0b5b1' : '#6e6660');
    corners.forEach((p, i) => {
      const q = corners[(i + 1) % 4];
      quad(p, q, bottom, bottom, top - 0.12, top - 0.12, body);
      quad(p, q, top - 0.12, top - 0.12, top, top, lip);
    });
    for (const i of [0, 1, 2, 0, 2, 3]) vertex(corners[i], top, 0, 0, lip);
  }
  let surfaceNormals = null;
  if (surfaceNormal) {
    // surfaceNormal(p) for every face vertex, precomputed in faceSamples.
    surfaceNormals = new Array(faceSamples.length * 3);
    faceSamples.forEach(({normal: n}, i) => {
      surfaceNormals[3 * i] = n.x;
      surfaceNormals[3 * i + 1] = n.y;
      surfaceNormals[3 * i + 2] = n.z;
    });
  }
  return {
    start, wallEnd: wallVertices, groundEnd, end: positions.length / 3, surfaceStart, surfaceNormals,
    // At L2+ the wall is one repeated quad. The panel atlas contains separate
    // stair and balcony cells, so use the plain window repeat on this shell.
    family: isPanelBlock && roofGrid ? (rendered || plastered ? 'rendered' : 'panel') : family, seed, roofFinish,
    wallFinish: plastered && !roofGrid ? 'plaster' : roofGrid && family === 'panel-renovated' ? 'panel-renovated' : undefined,
    wallColor: isPanelBlock && roofGrid ? wallOf(family, seed, wallColor) : wallColor,
    roofDeckY, modeledRoof: !flat,
  };
}

function writeNormals(geometry, normals, start) {
  if (normals) geometry.getAttribute('normal').array.set(normals, start * 3);
}

// One mesh per footprint with groups [walls, roof]; kept for tests and for footprints with roof fittings.
export function ordinaryBuilding(feature, shape, base, elevation, materials, uvOrigin = [0, 0], options = {}) {
  const out = {positions: [], uvs: [], colors: []};
  const part = appendOrdinaryBuilding(feature, shape, base, elevation, out, uvOrigin, options);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(out.positions, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(out.uvs, 2));
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(out.colors, 3));
  geometry.addGroup(0, part.wallEnd, 0);
  geometry.addGroup(part.wallEnd, part.end - part.wallEnd, 1);
  geometry.computeVertexNormals();
  writeNormals(geometry, part.surfaceNormals, part.surfaceStart);
  const mesh = new THREE.Mesh(geometry, materials(part.family, part.seed, part.roofFinish, part.wallColor, part.wallFinish));
  mesh.castShadow = mesh.receiveShadow = true;
  mesh.userData.roofDeckY = part.roofDeckY;
  mesh.userData.feature = feature;
  mesh.userData.fabricMaterials = mesh.material;
  mesh.userData.modeledRoof = part.modeledRoof;
  mesh.userData.fabricPart = part;
  return mesh;
}

// Ordinary buildings merged by material. Each batch is one draw call; `entries[i]` is the footprint
// part that wrote triangles up to `ends[i]`, as in street-space.js. A part writes to a walls batch
// (role 0) and a roof batch (role 1); untextured status massing uses role 0 only. Textured batches
// share one material per role and pick their texture per vertex from a layer array.
// Typed storage (Float32 unless given) that grows by doubling, so merged batches never hold large
// arrays of JS numbers.
class Floats {
  constructor(Type = Float32Array) {
    this.array = new Type(1024);
    this.length = 0;
  }
  reserve(count) {
    if (this.length + count <= this.array.length) return;
    let size = this.array.length * 2;
    while (size < this.length + count) size *= 2;
    const grown = new this.array.constructor(size);
    grown.set(this.array.subarray(0, this.length));
    this.array = grown;
  }
  copy(source, start, end) {
    this.reserve(end - start);
    for (let i = start; i < end; i++) this.array[this.length++] = source[i];
  }
  fill(value, count) {
    this.reserve(count);
    this.array.fill(value, this.length, this.length + count);
    this.length += count;
  }
  repeat(r, g, b, count) {
    this.reserve(count * 3);
    for (let i = 0; i < count; i++) {
      this.array[this.length++] = r;
      this.array[this.length++] = g;
      this.array[this.length++] = b;
    }
  }
  attribute(itemSize) {
    return new THREE.BufferAttribute(this.array.slice(0, this.length), itemSize);
  }
}

// heightColors (default true): collect the per-vertex height-mode status colour. Lean profiles (phones) never show
// height mode, so their workers skip it (info.lean, tile-build.js) instead of building 4 MB per heavy leaf to drop.
// indexed (default false, geometry.js passes true for leaves): finishGeometries welds the vertices that are bit for
// bit equal inside each entry and returns an index and `vertexEnds` (geometry-optimize.js weldEntries); the triangles
// and `ends` are the same as in the soup form. roofTolerance (metres, needs indexed): batches made with
// `simplify: true` are also simplified within that error (geometry-optimize.js simplifyEntries).
export function createBuildingBatches({heightColors: withHeightColors = true, indexed = false, roofTolerance = 0} = {}) {
  if (roofTolerance > 0 && !indexed) throw new Error('Roof simplification needs indexed batches');
  if (roofTolerance > 0 && !simplifierReady()) throw new Error('The roof simplifier is not ready: await geometryReady() (geometry-optimize.js) before computing tiles with a roof tolerance');
  const batches = new Map();
  // `layered` batches carry a per-vertex `fabricLayer` (texture array layer, see fabric-materials.js).
  function batchFor(key, material, {assumed, receiveShadow = true, role = 0, heightMaterial = null, layered = false, simplify = false}) {
    if (!batches.has(key)) {
      const textured = Boolean(heightMaterial);
      batches.set(key, {
        material, assumed, receiveShadow, role, heightMaterial,
        positions: new Floats(), uvs: textured ? new Floats() : null, colors: textured ? new Floats() : null,
        heightColors: textured && withHeightColors ? new Floats() : null, layers: layered ? new Floats(Uint16Array) : null,
        simplify, normals: [], entries: [], ends: [],
      });
    }
    return batches.get(key);
  }
  // Copies vertices [start, end) of `source` into the batch. `normals` override the face normals from
  // `normalsStart` (a source vertex index); `heightColor` is the status colour for height mode and
  // `layer` the texture array layer of a layered batch.
  function add(batch, entry, source, start, end, {normals = null, normalsStart = start, heightColor = null, layer = 0} = {}) {
    if (end <= start) return;
    const offset = batch.positions.length / 3;
    batch.positions.copy(source.positions, start * 3, end * 3);
    if (batch.uvs) {
      batch.uvs.copy(source.uvs, start * 2, end * 2);
      batch.colors.copy(source.colors, start * 3, end * 3);
      batch.heightColors?.repeat(heightColor.r, heightColor.g, heightColor.b, end - start);
    }
    batch.layers?.fill(layer, end - start);
    if (normals) {
      const first = Math.max(start, normalsStart), last = Math.min(end, normalsStart + normals.length / 3);
      if (last > first) {
        batch.normals.push({offset: offset + first - start,
          values: normals.slice((first - normalsStart) * 3, (last - normalsStart) * 3)});
      }
    }
    if (batch.entries.at(-1) !== entry) {
      batch.entries.push(entry);
      batch.ends.push(0);
    }
    batch.ends[batch.ends.length - 1] = batch.positions.length / 9;
  }
  // Compute part (worker-safe): one record per batch with its geometry (normals and bounding sphere
  // computed) and everything batchMesh needs; materials are passed through as given to batchFor.
  function finishGeometries() {
    const records = [];
    for (const [key, batch] of batches) {
      let geometry = new THREE.BufferGeometry();
      geometry.setAttribute('position', batch.positions.attribute(3));
      let heightColors = null;
      if (batch.uvs) {
        geometry.setAttribute('uv', batch.uvs.attribute(2));
        geometry.setAttribute('color', batch.colors.attribute(3));
        heightColors = batch.heightColors?.attribute(3) ?? null;
      }
      if (batch.layers) geometry.setAttribute('fabricLayer', batch.layers.attribute(1));
      geometry.computeVertexNormals();
      for (const {offset, values} of batch.normals) writeNormals(geometry, values, offset);
      const {material, heightMaterial, assumed, receiveShadow, role, entries} = batch;
      let ends = batch.ends, vertexEnds;
      if (indexed) {
        ({geometry, heightColors, ends, vertexEnds} = indexBatch(geometry, heightColors, ends, batch.simplify ? roofTolerance : 0));
      }
      geometry.computeBoundingSphere();
      records.push({key, geometry, heightColors, material, heightMaterial, assumed, receiveShadow, role, entries, ends, ...(vertexEnds ? {vertexEnds} : {})});
    }
    batches.clear();
    return records;
  }
  function finish() {
    return finishGeometries().map(record => batchMesh(record));
  }
  return {batchFor, add, finish, finishGeometries};
}

// A finished soup batch as an indexed one: every attribute, the height colours too, welded per entry, then (tolerance
// above zero) simplified. The normals are final here, so welding never changes what a triangle is lit with.
function indexBatch(soup, heightColors, ends, tolerance) {
  const attributes = {};
  for (const [name, {array, itemSize}] of Object.entries(soup.attributes)) attributes[name] = {array, itemSize};
  if (heightColors) attributes.heightColor = {array: heightColors.array, itemSize: 3};
  let welded = weldEntries(attributes, ends);
  let triangles = Float64Array.from(ends);
  if (tolerance > 0) {
    // The vertex normal is part of the error: see geometry-optimize.js NORMAL_WEIGHT.
    const simplified = simplifyEntries({...welded, ends: triangles}, tolerance, {normals: 'normal'});
    welded = simplified;
    triangles = simplified.ends;
  }
  const geometry = new THREE.BufferGeometry();
  for (const [name, {array, itemSize}] of Object.entries(welded.attributes)) {
    if (name !== 'heightColor') geometry.setAttribute(name, new THREE.BufferAttribute(array, itemSize));
  }
  geometry.setIndex(new THREE.BufferAttribute(welded.index, 1));
  const colors = welded.attributes.heightColor ? new THREE.BufferAttribute(welded.attributes.heightColor.array, 3) : null;
  return {geometry, heightColors: colors, ends: Array.from(triangles), vertexEnds: welded.vertexEnds};
}

// Height-mode colours are one status colour per entry (geometry.js: per feature). `compactHeightColors` keeps
// that colour per entry (3 floats each) instead of one per vertex, or returns null if an entry's vertices
// differ; `expandHeightColors` writes the vertex array back, bit for bit. `ends` are triangle ends, so an
// entry's colour floats are [ends[i - 1] * 9, ends[i] * 9) in a non-indexed batch; an indexed one passes
// `vertexEnds` (cumulative vertex counts), and the floats are [vertexEnds[i - 1] * 3, vertexEnds[i] * 3).
export function compactHeightColors(values, ends, vertexEnds = null) {
  const compact = new Float32Array(ends.length * 3);
  let first = 0;
  for (let i = 0; i < ends.length; i++) {
    const last = vertexEnds ? vertexEnds[i] * 3 : ends[i] * 9;
    if (last > first) {
      const r = values[first], g = values[first + 1], b = values[first + 2];
      for (let k = first; k < last; k += 3) {
        if (!Object.is(values[k], r) || !Object.is(values[k + 1], g) || !Object.is(values[k + 2], b)) return null;
      }
      compact[i * 3] = r; compact[i * 3 + 1] = g; compact[i * 3 + 2] = b;
    }
    first = last;
  }
  return first === values.length ? compact : null;
}
export function expandHeightColors(compact, ends, vertexEnds = null) {
  const values = new Float32Array(ends.length ? (vertexEnds ? vertexEnds[ends.length - 1] * 3 : ends[ends.length - 1] * 9) : 0);
  let first = 0;
  for (let i = 0; i < ends.length; i++) {
    const last = vertexEnds ? vertexEnds[i] * 3 : ends[i] * 9, r = compact[i * 3], g = compact[i * 3 + 1], b = compact[i * 3 + 2];
    for (let k = first; k < last; k += 3) { values[k] = r; values[k + 1] = g; values[k + 2] = b; }
    first = last;
  }
  return values;
}

// Make part: the batch mesh with picking (`entries`, `ends`) and the height-mode material switch.
// Memory (docs/MUNICIPAL.md, R7 follow-up): the height colours are held per entry and expanded into a
// vertex attribute only when height mode first reads `colorAttributes.height`. `onUpload` (tile-build.js
// releaseArray for streamed tiles) then drops the CPU copy of the fabric and the height colours once each is
// on the GPU; the swap in main.js only changes which uploaded attribute the geometry binds. heapBytes
// (tiles.js) counts the enumerable fields: the fabric colours, the per-entry colours and, once made, the
// expanded attribute.
export function batchMesh({geometry, heightColors, material, heightMaterial, assumed, receiveShadow, role, entries, ends, vertexEnds = null, onUpload = null}) {
  const mesh = new THREE.Mesh(geometry, material);
  mesh.castShadow = true;
  mesh.receiveShadow = receiveShadow;
  mesh.matrixAutoUpdate = false;
  mesh.updateMatrix();
  const entryAt = hit => entries[entryIndexAt(ends, hit.faceIndex)];
  Object.assign(mesh.userData, {
    entries, ends, role, assumed,
    entryAt, featureAt: hit => entryAt(hit)?.feature,
    ...(vertexEnds ? {vertexEnds} : {}),
  });
  if (heightColors) {
    const fabric = geometry.getAttribute('color');
    if (onUpload) fabric?.onUpload(onUpload);
    const compact = compactHeightColors(heightColors.array, ends, vertexEnds);
    const colors = compact ? {fabric, perEntry: {array: compact}} : {fabric, expanded: heightColors};
    if (!compact && onUpload) heightColors.onUpload(onUpload);
    Object.defineProperty(colors, 'height', {enumerable: false, get() {
      if (!colors.expanded) {
        colors.expanded = new THREE.BufferAttribute(expandHeightColors(colors.perEntry.array, ends, vertexEnds), 3);
        if (onUpload) colors.expanded.onUpload(onUpload);
      }
      return colors.expanded;
    }});
    Object.assign(mesh.userData, {fabricMaterials: material, heightMaterial, colorAttributes: colors});
  }
  return mesh;
}

// A vertex colour attribute painting every entry of a batch mesh (walls and roof alike) with colorFor(feature),
// as a Survey colour mode: ends are triangle ends, or vertexEnds (cumulative vertices) in an indexed batch.
export function entryColors(mesh, colorFor) {
  const {entries, ends, vertexEnds} = mesh.userData;
  const array = new Float32Array(mesh.geometry.getAttribute('position').count * 3);
  let first = 0;
  entries.forEach((entry, i) => {
    const last = vertexEnds ? vertexEnds[i] : ends[i] * 3, {r, g, b} = colorFor(entry.feature);
    for (let k = first * 3; k < last * 3; k += 3) { array[k] = r; array[k + 1] = g; array[k + 2] = b; }
    first = last;
  });
  return new THREE.BufferAttribute(array, 3);
}

// Positions of the triangles [first, last) of an index, three vertices each.
function triangleSoup(position, index, first, last) {
  const values = new Float32Array((last - first) * 3);
  for (let i = first, at = 0; i < last; i++, at += 3) {
    const v = index[i] * 3;
    values[at] = position[v]; values[at + 1] = position[v + 1]; values[at + 2] = position[v + 2];
  }
  return values;
}

// Temporary geometries (one per footprint part) holding every triangle the feature wrote to the
// batches, walls before roof as in the single-mesh form, for EdgesGeometry selection outlines.
export function featureOutlineGeometries(meshes, feature) {
  const parts = new Map();
  for (const mesh of meshes) {
    const {entries, ends, role = 0, landmarkBatch} = mesh.userData;
    if (!entries || landmarkBatch) continue;
    const position = mesh.geometry.getAttribute('position').array;
    const indices = mesh.geometry.index?.array;
    entries.forEach((entry, index) => {
      if (entry.feature !== feature) return;
      const [first, last] = entryTriangles(ends, index);
      if (!parts.has(entry)) parts.set(entry, []);
      parts.get(entry).push({role, values: indices ? triangleSoup(position, indices, first * 3, last * 3) : position.subarray(first * 9, last * 9)});
    });
  }
  return [...parts.values()].map(slices => {
    slices.sort((a, b) => a.role - b.role);
    const values = new Float32Array(slices.reduce((sum, slice) => sum + slice.values.length, 0));
    let offset = 0;
    for (const slice of slices) {
      values.set(slice.values, offset);
      offset += slice.values.length;
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(values, 3));
    return geometry;
  });
}
