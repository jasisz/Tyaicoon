import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import * as THREE from 'three';
import {appendOrdinaryBuilding} from '../src/building-fabric.js';
import {createCityCalendar} from '../src/city-calendar.js';
import {createDecorations} from '../src/decorations.js';
import {PROFILES} from '../src/device-profile.js';
import {paintFacade} from '../src/fabric-materials.js';
import {footprintShape} from '../src/footprint-shape.js';
import {civilInstant, clockFormatter} from '../src/start-time.js';
import {computeVegetation, vegetationResources} from '../src/vegetation.js';

const homes = {version: 1, status: 'Synthetic', cell_m: 1000, palettes: [['#ffd08a', '#ffd08a', '#ffd08a', '#ffd08a']]};
const rows = {version: 1, strings: [0, 400, 0, 1000, 0, 0, 0, 34, 7, 0, 400, 0, 500, 200, 0, 0, 34, 7]};
const group = {id: 'homes', from: '12-06', to: '01-06', file: 'decorations-1.json',
  parts: [{file: 'decorations-near.json', at: [0, 0, 5]}, {file: 'decorations-far.json', at: [5000, 0, 5]}]};
const settled = () => new Promise(resolve => setTimeout(resolve, 5));

function town({groups = [group], ...options} = {}) {
  const asked = [], parent = new THREE.Group(), camera = new THREE.PerspectiveCamera();
  const answer = file => ({ok: true, json: async () => file.includes('decorations-1') ? {version: 1, models: {}, sites: [], homes} : rows});
  const load = async url => { const file = url.pathname.split('/').pop(); asked.push(file.slice(12, -5)); return (options.answer ?? answer)(file, answer); };
  const decorations = createDecorations({groups, baseUrl: 'https://example.org/town/', parent, project: ([x, z]) => [x, z], ...options, load});
  const go = async (x, y = 20) => { camera.position.set(x, y, 0); camera.updateMatrixWorld(); decorations.follow(camera); await settled(); decorations.follow(camera); };
  return {asked, parent, decorations, go, drawn: () => decorations.stats().map(g => g.drawCalls)};
}

test('squares near the camera are asked for once, in season only, and given back', async () => {
  const {asked, parent, decorations, go, drawn} = town();
  decorations.setLamps(1);
  await decorations.setDate('2026-11-30');
  await go(0);
  assert.deepEqual(asked, []);
  await decorations.setDate('2026-12-24');
  await go(0);
  await go(9);
  assert.deepEqual(asked, ['1', 'near']);
  assert.deepEqual(drawn(), [1]);
  await go(5000);
  assert.deepEqual(asked, ['1', 'near', 'far']);
  assert.equal(parent.children[0].children.length, 1);
  await decorations.setDate('2027-01-07');
  await go(5000);
  assert.deepEqual([asked.length, drawn()], [3, [0]]);
  await decorations.setDate('2026-12-26');
  await go(5000);
  assert.deepEqual([asked.length, drawn()], [3, [1]]);
});

test('lights that arrive ask for a frame, only a group with bodies asks for new shadows', async () => {
  const calls = [], body = {star: {tubes: [{color: '#ffffff', radius: .1, glow: 0, path: [0, 0, 0, 0, 0, 2]}]}};
  const count = () => ['changed', 'drawn'].map(name => calls.filter(call => call === name).length);
  const heard = {changed: () => calls.push('changed'), drawn: () => calls.push('drawn')};
  const {decorations, go} = town(heard);
  decorations.setLamps(1);
  await decorations.setDate('2026-12-24');
  assert.deepEqual(count(), [0, 1]);            // the group itself, with nothing but homes
  await go(0);
  await go(5000);
  assert.deepEqual(count(), [0, 3]);
  await decorations.setDate('2027-02-01');
  assert.deepEqual(count(), [0, 4]);
  calls.length = 0;
  const solid = town({...heard, answer: (file, answer) => file.includes('decorations-1')
    ? {ok: true, json: async () => ({version: 1, models: body, sites: [['star', 0, 0, 0, 0]], homes})} : answer(file)});
  await solid.decorations.setDate('2026-12-24');
  await solid.go(0);
  assert.deepEqual(count(), [1, 1]);
  await solid.decorations.setDate('2027-02-01');
  assert.deepEqual(count(), [2, 1]);
});

test('every profile has its own reach, shorter on a phone', () => {
  const [high, low, minimal] = ['high', 'low', 'minimal'].map(name => PROFILES[name].festiveHomeMetres);
  assert.ok(high > low && low > minimal && minimal > 0);
});

test('by day, from high above and on a phone only what can be seen is loaded', async () => {
  const {asked, decorations, go, drawn} = town({reach: 900});
  await decorations.setDate('2026-12-24');
  await go(1000);
  assert.deepEqual(asked, ['1']);               // a wire by day
  await go(0, 1000);
  decorations.setLamps(1);
  assert.deepEqual(asked, ['1']);
  await go(1000);
  assert.deepEqual([asked.length, drawn(), decorations.stats()[0].lit], [2, [1], true]);
  decorations.setLamps(0);
  assert.deepEqual([drawn(), decorations.stats()[0].lit], [[0], false]);
});

test('things in windows and at doors are one draw close by, also in a file without strings', async () => {
  const windows = [100, 90, 0, 60, 80, 0, 0, 1, 7], doors = [300, 0, 0, 165, 245, 0, 0, 4, 7], file = {version: 1, doors};
  const {asked, decorations, go, drawn, parent} = town({answer: (name, answer) => name.includes('near') ? {ok: true, json: async () => ({...rows, windows, doors})}
    : name.includes('far') ? {ok: true, json: async () => file} : answer(name)});
  decorations.setLamps(1);
  await decorations.setDate('2026-12-24');
  await go(0);
  assert.deepEqual(drawn(), [2]);
  const {boundingSphere: sphere, instanceCount} = parent.children[0].children[1].geometry;
  assert.equal(instanceCount, 2);
  assert.ok(sphere.containsPoint(new THREE.Vector3(1, .9, 0)) && sphere.containsPoint(new THREE.Vector3(1.6, 1.7, 0)));
  await go(1000);
  assert.deepEqual(drawn(), [1]);
  await go(5000);
  assert.deepEqual([asked, drawn(), parent.children[0].children.length], [['1', 'near', 'far'], [1], 1]);
  decorations.setLamps(0);
  await go(5000);
  assert.deepEqual(drawn(), [1]);               // a tree or a star is there by day too
});

test('icicles are one draw with the strings, seen from as far, and hang inside the bounds of their square', async () => {
  const icicles = [0, 400, 0, 1000, 0, 0, 0, -80, 7], both = {...rows, icicles};
  const {asked, decorations, go, drawn, parent} = town({answer: (name, answer) => name.includes('near') ? {ok: true, json: async () => both}
    : name.includes('far') ? {ok: true, json: async () => ({version: 1, icicles})} : answer(name)});
  decorations.setLamps(1);
  await decorations.setDate('2026-12-24');
  await go(1000);
  assert.deepEqual([asked, drawn()], [['1', 'near'], [1]]);
  const {geometry} = parent.children[0].children[0];
  assert.equal(geometry.instanceCount, 3);
  await go(5000);
  assert.deepEqual([asked, drawn()], [['1', 'near', 'far'], [1]]);
  const {boundingSphere: sphere} = parent.children[0].children[0].geometry;
  for (const x of [0, 10]) assert.ok(sphere.containsPoint(new THREE.Vector3(x, 3.2, 0)));
  decorations.setLamps(0);
  await go(5000);
  assert.deepEqual(drawn(), [1]);               // thin wires by day
  await go(6000);
  assert.deepEqual(drawn(), [0]);
});

test('a season that ends during a load leaves nothing behind, and two groups keep apart', async () => {
  const waiting = [];
  const {asked, decorations, go, drawn} = town({groups: [group, {...group, id: 'later', from: '12-20', to: '02-01'}],
    answer: (file, answer) => file.includes('near') ? new Promise(resolve => waiting.push(() => resolve(answer(file)))) : answer(file)});
  decorations.setLamps(1);
  await decorations.setDate('2026-12-24');
  await go(0);
  await decorations.setDate('2027-01-20');
  await go(0);
  for (const arrive of waiting) arrive();
  await settled();
  assert.deepEqual([asked, drawn()], [['1', '1', 'near', 'near'], [0, 1]]);
  await decorations.setDate('2026-12-24');
  await go(0);
  assert.deepEqual([asked.length, drawn()], [4, [1, 1]]);
});

test('a broken file is reported and asked for again on the next date only', async t => {
  const warn = t.mock.method(console, 'warn', () => {});
  let broken = true;
  const {asked, decorations, go, drawn} = town({answer: (file, answer) => broken && file.includes('near') ? {ok: true, json: async () => ({version: 1, strings: [1, 2]})} : answer(file)});
  await decorations.setDate('2026-12-24');
  for (let k = 0; k < 5; k++) await go(k);
  assert.deepEqual([asked, warn.mock.callCount()], [['1', 'near'], 1]);
  broken = false;
  await decorations.setDate('2026-12-25');
  await go(0);
  assert.deepEqual([asked.length, drawn()], [3, [1]]);
});

test('a calendar entry decides when the strings stand and how brightly they are lit', async () => {
  const formatter = clockFormatter('Europe/Vilnius'), at = wall => civilInstant(wall.slice(0, 10), wall.slice(11), formatter);
  const usual = {...group, id: 'usual'};
  const calendar = createCityCalendar({formatter, decorations: [group, usual], calendar: {version: 1,
    rules: {evening: {kind: 'lit', follows: 'lamps', until: '23:00', level: .5}}, entries: [{id: 'lights', decoration: 'homes', lit: 'evening'}]}});
  const {asked, parent, decorations, go, drawn} = town({groups: [group, usual], calendar});
  const seen = () => decorations.stats().map(({visible, lit, light}) => [visible, lit, light]);
  const power = () => parent.children.map(object => object.children[0].material.uniforms).map(({power, lamps}) => [power.value, lamps.value]);
  decorations.setLamps(.8);
  await decorations.setInstant(at('2026-12-05T23:59'));
  await go(1000);
  assert.deepEqual([asked, seen()], [[], [[false, false, 0], [false, false, 0]]]);
  await decorations.setInstant(at('2026-12-06T00:00'));
  await go(1000);
  assert.deepEqual(seen(), [[true, false, 0], [true, true, .8]]);    // past the cutoff of the evening before
  assert.deepEqual(asked, ['1', '1', 'near']);                       // unlit wires are too thin to see from here
  await decorations.setInstant(at('2026-12-06T22:59'));
  await go(1000);
  assert.deepEqual([seen(), power(), drawn()], [[[true, true, .4], [true, true, .8]], [[.4, .8], [.8, .8]], [1, 1]]);
  await decorations.setInstant(at('2026-12-06T23:00'));
  assert.deepEqual([seen(), power(), drawn()], [[[true, false, 0], [true, true, .8]], [[0, .8], [.8, .8]], [0, 1]]);
  await decorations.setInstant(at('2027-01-07T00:00'));
  assert.deepEqual([seen(), drawn(), asked.length], [[[false, false, 0], [false, false, 0]], [0, 0], 4]);
});

test('things in windows stay dark in place when their lights go out, and every layer is freed with the scene', async () => {
  const formatter = clockFormatter('Europe/Vilnius'), at = time => civilInstant('2026-12-24', time, formatter), waiting = [], freed = [];
  const calendar = createCityCalendar({formatter, decorations: [group], calendar: {version: 1,
    rules: {evening: {kind: 'lit', follows: 'lamps', until: '23:00'}}, entries: [{id: 'lights', decoration: 'homes', lit: 'evening'}]}});
  const both = {...rows, windows: [100, 90, 0, 60, 80, 0, 0, 1, 7]};
  const {parent, decorations, go, drawn} = town({calendar, answer: (file, answer) => file.includes('near') ? {ok: true, json: async () => both}
    : file.includes('far') ? new Promise(resolve => waiting.push(() => resolve({ok: true, json: async () => both}))) : answer(file)});
  const levels = () => parent.children[0].children.map(({material: {uniforms: {power, lamps}}}) => [power.value, lamps.value]);
  decorations.setLamps(1);
  await decorations.setInstant(at('22:59'));
  await go(0);
  assert.deepEqual([drawn(), levels()], [[2], [[1, 1], [1, 1]]]);
  await decorations.setInstant(at('23:00'));
  await go(0);
  assert.deepEqual([drawn(), levels()], [[2], [[0, 1], [0, 1]]]);   // night still, so they are not painted as by day
  const object = parent.children[0];
  for (const {geometry, material} of object.children) for (const part of [geometry, material]) part.addEventListener('dispose', () => freed.push(part));
  await decorations.setInstant(at('22:00'));
  await go(2700);
  assert.equal(waiting.length, 1);
  decorations.dispose();
  for (const arrive of waiting) arrive();
  await settled();
  assert.deepEqual([freed.length, object.children.length], [4, 2]);
});

test('squares keep their places beside the sites of the group, and everything goes with the scene', async () => {
  const star = {star: {tubes: [{color: '#ffffff', radius: .1, glow: 0, path: [0, 0, 0, 0, 0, 2]}]}}, waiting = [];
  const {parent, decorations, go} = town({answer: (file, answer) => file.includes('decorations-1')
    ? {ok: true, json: async () => ({version: 1, models: star, sites: [['star', 900, 40, 0, 0]], homes})}
    : file.includes('far') ? new Promise(resolve => waiting.push(() => resolve(answer(file)))) : answer(file)});
  decorations.setLamps(1);
  await decorations.setDate('2026-12-24');
  await go(0);
  const object = parent.children[0], [body, square] = object.children, freed = [];
  assert.deepEqual(square.getWorldPosition(new THREE.Vector3()).toArray(), [0, 0, 0]);
  assert.ok(new THREE.Box3().setFromObject(body).distanceToPoint(new THREE.Vector3(900, 1, 40)) < .1);
  assert.equal(decorations.totals().materials, 5);
  for (const part of [square.geometry, square.material]) part.addEventListener('dispose', () => freed.push(part));
  await go(2700);                               // the far square is on its way, the near one still there
  assert.equal(waiting.length, 1);
  decorations.dispose();
  for (const arrive of waiting) arrive();
  await settled();
  assert.deepEqual([freed.length, parent.children.length, object.children.length, decorations.totals().materials], [2, 0, 2, 0]);
});

// The build finds the edges from the footprint alone (harness/festive_homes.py). Here they meet the roofs the game draws, with a
// wing and with a courtyard too. The same file is compared with the build in tests/test_festive_homes.py.
test('the roof edges taken by the build are where the game draws them', () => {
  const cases = JSON.parse(readFileSync(new URL('./fixtures/festive-roofs.json', import.meta.url)));
  for (const {roof, rings, edges} of cases) {
    const feature = {id: 'x', properties: {height_m: 6.4, fabric: {family: 'plaster', roof}}}, out = {positions: [], uvs: [], colors: []};
    const shape = footprintShape(rings.map(ring => [...ring, ring[0]]), p => p);
    const {wallEnd, end} = appendOrdinaryBuilding(feature, shape, 0, () => 0, out);
    const vertex = i => new THREE.Vector3().fromArray(out.positions, 3 * i), near = new THREE.Vector3();
    const triangles = [];
    for (let i = wallEnd; i < end; i += 3) triangles.push(new THREE.Triangle(vertex(i), vertex(i + 1), vertex(i + 2)));
    for (const e of edges) for (const s of [.02, .5, .98]) {
      const p = new THREE.Vector3(...e.slice(0, 3)).lerp(new THREE.Vector3(...e.slice(3)), s);
      const away = Math.min(...triangles.filter(t => t.getArea() > 1e-6).map(t => t.closestPointToPoint(p, near).distanceTo(p)));
      assert.ok(away < .02, `${roof}, ${rings.length} rings: ${away.toFixed(3)} m from the roof at ${p.toArray()}`);
    }
  }
});

const glassOf = family => {
  const found = [], fill = {addColorStop() {}};
  const ctx = {createLinearGradient: () => fill, fillRect(x, y, w, h) { if (this.fillStyle === fill) found.push([x, y, w, h]); }};
  paintFacade(family, '#ffffff')(ctx);
  return found;
};

// Icicles end above the highest glass of a facade (PANES and BALCONY in harness/festive_homes.py). In 128ths of a storey from its top.
test('the highest glass of a facade is where the build takes it to be', () => {
  const tops = {plaster: 31.5, brick: 38.5, timber: 38.5, panel: 38.5, rendered: 21, 'shopfront-upper': 33};
  for (const [family, top] of Object.entries(tops)) assert.equal(Math.min(...glassOf(family).map(([, y]) => y)), top, family);
});

// The same for the windows: every corner the build takes lies on a wall of the game, on the glass its texture has there.
test('the windows taken by the build are glass on the walls the game draws, and no door is in front of them', () => {
  for (const {properties, rings, windows} of JSON.parse(readFileSync(new URL('./fixtures/festive-windows.json', import.meta.url)))) {
    const {family, roof} = properties.fabric, glass = glassOf(family === 'shopfront' ? 'shopfront-upper' : family);
    const out = {positions: [], uvs: [], colors: []}, near = new THREE.Vector3(), uv = new THREE.Vector2();
    const {groundEnd, wallEnd, end} = appendOrdinaryBuilding({id: 'x', properties}, footprintShape(rings.map(ring => [...ring, ring[0]]), p => p), 0, () => 0, out);
    const walls = [], others = [];
    for (let i = family === 'shopfront' ? groundEnd : 0; i < end; i += 3) {
      const [a, b, c] = [i, i + 1, i + 2].map(k => new THREE.Vector3().fromArray(out.positions, 3 * k)), triangle = new THREE.Triangle(a, b, c);
      if (triangle.getArea() > 1e-6) (i < wallEnd ? walls : others).push({triangle, uvs: [i, i + 1, i + 2].map(k => new THREE.Vector2().fromArray(out.uvs, 2 * k))});
    }
    for (const [x0, y, z0, x1, , z1, high] of windows) for (const s of [0, .5, 1]) for (const t of [0, .5, 1]) {
      const p = new THREE.Vector3(x0 + s * (x1 - x0), y + t * high, z0 + s * (z1 - z0)), where = `${family}, ${roof}: ${p.toArray()}`;
      const {triangle, uvs} = walls.find(({triangle: wall}) => wall.closestPointToPoint(p, near).distanceTo(p) < .005) ?? assert.fail(`no wall at ${where}`);
      triangle.closestPointToPoint(p, near);
      triangle.getInterpolation(near, ...uvs, uv);
      const x = (uv.x % 1) * 384, down = 128 - (uv.y % 1) * 128;
      assert.ok(glass.some(([l, top, w, h]) => x > l - .5 && x < l + w + .5 && down > top - .5 && down < top + h + .5), `${x}, ${down} is not glass in ${where}`);
      assert.ok(others.every(({triangle: other}) => other.closestPointToPoint(p, near).distanceTo(p) > .1), `something in front of ${where}`);
    }
  }
});

// And for the doors: the frame the game draws is where the build puts an ornament, on level ground and on a slope, and on the
// first of two walls that are equally long.
test('the doors taken by the build are those the game draws', () => {
  const frame = new THREE.Color('#c6bbab');
  for (const {properties, rings, slope, door} of JSON.parse(readFileSync(new URL('./fixtures/festive-doors.json', import.meta.url)))) {
    const ground = (x, z) => slope[0] * x + slope[1] * z, base = Math.max(...rings[0].map(p => ground(...p)));
    const out = {positions: [], uvs: [], colors: []}, where = JSON.stringify(properties);
    const {wallEnd, end} = appendOrdinaryBuilding({id: 'x', properties}, footprintShape(rings.map(ring => [...ring, ring[0]]), p => p), base, ground, out);
    const drawn = [];
    for (let i = wallEnd; i < end; i++) {
      if (new THREE.Color().fromArray(out.colors, 3 * i).equals(frame)) drawn.push(new THREE.Vector3().fromArray(out.positions, 3 * i));
    }
    assert.equal(drawn.length, 6, where);
    const [x0, y0, z0, x1, y1, z1, high] = door, outward = new THREE.Vector3(z0 - z1, 0, x1 - x0).setLength(.055);
    for (const corner of [[x0, y0, z0], [x1, y1, z1], [x0, y0 + high, z0], [x1, y1 + high, z1]]) {
      const p = new THREE.Vector3(...corner).add(outward);
      assert.ok(Math.min(...drawn.map(v => v.distanceTo(p))) < .003, `${where}: no corner of the door at ${p.toArray()}`);
    }
  }
});

// And for the balconies: the lights lie on the upper edge of a front that the game has built, at both ends and in the middle.
test('the railings taken by the build are those of the balconies the game builds', () => {
  const parapet = new THREE.Color('#c4bcb0'), near = new THREE.Vector3(), uv = new THREE.Vector2();
  for (const {properties, rings, railings} of JSON.parse(readFileSync(new URL('./fixtures/festive-balconies.json', import.meta.url)))) {
    const out = {positions: [], uvs: [], colors: []}, slab = properties.fabric.family === 'panel', faces = [];
    const {end} = appendOrdinaryBuilding({id: 'x', properties}, footprintShape(rings.map(ring => [...ring, ring[0]]), p => p), 0, () => 0, out);
    for (let i = 0; i < end; i += 3) {
      const [a, b, c] = [i, i + 1, i + 2].map(k => new THREE.Vector3().fromArray(out.positions, 3 * k)), triangle = new THREE.Triangle(a, b, c);
      if (triangle.getArea() < 1e-6 || slab && !new THREE.Color().fromArray(out.colors, 3 * i).equals(parapet)) continue;
      faces.push({triangle, uvs: [i, i + 1, i + 2].map(k => new THREE.Vector2().fromArray(out.uvs, 2 * k))});
    }
    // Two sides and a front of two triangles each. Every balcony of a slab is taken.
    if (slab) assert.equal(railings.length, faces.length / 6, JSON.stringify(properties));
    for (const [x0, y, z0, x1, , z1] of railings) for (const s of [0, .5, 1]) {
      const p = new THREE.Vector3(x0 + s * (x1 - x0), y, z0 + s * (z1 - z0)), where = `${JSON.stringify(properties)}: ${p.toArray()}`;
      const off = (point, {triangle}) => triangle.closestPointToPoint(point, near).distanceTo(point);
      const front = faces.find(face => off(p, face) < .003) ?? assert.fail(`no balcony at ${where}`);
      const away = new THREE.Vector3(z0 - z1, 0, x1 - x0).setLength(.06).add(p);
      assert.ok(faces.every(face => off(away, face) > .055), `in or behind something: ${where}`);
      if (slab) { assert.ok(faces.every(face => off(p.clone().setY(y + .02), face) > .015), `below the edge: ${where}`); continue; }
      front.triangle.getInterpolation(front.triangle.closestPointToPoint(p, near), ...front.uvs, uv);
      assert.ok((uv.x % 1) * 384 > 130 && (uv.x % 1) * 384 < 254 && Math.abs(uv.y % 1 - .365) < .003, `not the edge of a balcony: ${where}`);
    }
  }
});

test('the strings on a garden tree lie on the crown the game draws, near and far', () => {
  const resources = vegetationResources(), near = new THREE.Vector3();
  for (const {tree, strings} of JSON.parse(readFileSync(new URL('./fixtures/festive-trees.json', import.meta.url)))) {
    const feature = {...tree, geometry: {type: 'Point', coordinates: [0, 0]}}, {form, crown_diameter_m: wide} = tree.properties;
    const [{entries: [{matrix}]}] = computeVegetation([feature], p => p, () => 0), conifer = form === 'conifer';
    const {branches, sprays, far} = resources.recipe(conifer ? form : 'dead');
    // The full crown and the simpler one of a conifer. A bare tree has the same limbs at every distance.
    for (const [shape, most, typical] of conifer ? [[sprays, .06, .015], [far, .13, .035]] : [[branches, .035, .035]]) {
      const {position} = shape.attributes, corner = i => new THREE.Vector3().fromBufferAttribute(position, shape.index.getX(i)).applyMatrix4(matrix);
      const faces = Array.from({length: shape.index.count / 3}, (_, i) => new THREE.Triangle(corner(3 * i), corner(3 * i + 1), corner(3 * i + 2)));
      const off = strings.flatMap(([x0, y0, z0, x1, y1, z1]) => [.2, .5, .8].map(s => {
        const p = new THREE.Vector3(x0 + s * (x1 - x0), y0 + s * (y1 - y0), z0 + s * (z1 - z0));
        return Math.min(...faces.map(face => face.closestPointToPoint(p, near).distanceTo(p)));
      })).sort((a, b) => a - b);
      const [middle, last] = [off[off.length >> 1], off.at(-1)];
      assert.ok(last < Math.max(.035, most * wide) && middle < Math.max(.035, typical * wide), `${tree.id}: ${middle} and ${last} m off`);
    }
  }
});
