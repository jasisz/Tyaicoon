// SPDX-License-Identifier: GPL-3.0-or-later
// Strings of lights on ordinary homes, balconies and garden trees, and things in their windows and at their doors (harness/festive_homes.py). The build has decided what goes
// where: one small file for each square kilometre, nine numbers a row. A square near the camera is one draw for its strings and one
// for its windows and doors. A string is one flat strip that turns to the camera whatever its length, because the shader paints the bulbs. It
// knows how wide a pixel is there, so far away they run together into a line of light instead of flickering. Icicles are
// such strips too, but hang straight down. A little tree, a star or an arch of candles is painted the same way on one rectangle in
// front of the pane, so it shows in a lit and in a dark window, and so is a wreath on a door or a garland around its frame.
//
// The squares do not belong to the tiles of the city, so a tile that reloads or gets coarser changes nothing on its homes.
import * as THREE from 'three';

// A point in centimetres, the way to the other end or corner, palette, a number, a random number. The number is the gap between the
// bulbs of a string, the length of the longest icicle below zero, or that of a thing in a window or at a door.
const COLUMNS = 9;
const DAY_M = 400;           // by day a wire is too thin to see from farther away
const THING_M = 340;         // from here a thing in a window is two or three pixels

const vertexShader = `
  uniform float viewportHeight, reach;
  attribute vec3 from, span, look;
  flat varying vec3 vLook;
  flat varying float size;
  varying vec2 at;           // metres along the string and above it
  varying float pixel, fade;
  void main() {
    vec3 along = span * .01, start = from * .01, middle = start + along * .5, eye = cameraPosition - modelMatrix[3].xyz;
    size = length(along);
    float away = distance(eye, middle);
    pixel = 2. * away / (projectionMatrix[1][1] * viewportHeight);
    fade = 1. - smoothstep(reach * .55, reach, away);
    along /= size;
    vec3 side = cross(along, normalize(eye - middle));
    side *= (side.y < 0. ? -1. : 1.) / max(length(side), .05);
    float wide = max(.3, pixel * 2.2), drop = -.01 * look.y;
    at = vec2(mix(-pixel, size + pixel, position.x), wide * position.y);
    if (drop > 0.) {         // icicles hang straight down and turn to the camera only where they are smaller than a pixel
      side = mix(vec3(0., 1., 0.), side, smoothstep(.3, 1., pixel / drop));
      float glow = .06 + 1.5 * pixel;
      at.y = mix(-drop - glow, glow, position.y * .5 + .5);
    }
    vLook = look;
    vec4 view = modelViewMatrix * vec4(start + along * at.x + side * at.y, 1.);
    // A little toward the camera, so that the string stays in front of its wall from far away.
    gl_Position = fade > 0. ? projectionMatrix * vec4(view.xyz * (1. - .0012), 1.) : vec4(2., 2., 2., 1.);
  }`;
const fragmentShader = `
  uniform vec3 colors[COLORS];
  uniform float power, lamps;
  flat varying vec3 vLook;
  flat varying float size;
  varying vec2 at;
  varying float pixel, fade;
  vec3 tint(float i) { return colors[int(vLook.x) * 4 + int(mod(i, 4.))]; }
  float edge(float d) { return clamp(.5 - d / max(pixel, .004), 0., 1.); }
  // The core and the halo of the nearest of the little bulbs in a row, d metres away. Where a pixel holds several, inside tells
  // how much of their even light is there.
  vec2 row(float d, float every, float inside) {
    vec2 small = vec2(.016, .045), wide = max(small, pixel * vec2(.7, 1.1));
    return mix(exp(-d * d / (wide * wide)) * small / wide, 1.77 * small / every * inside, smoothstep(.25, .6, pixel / every));
  }
  // Icicles of uneven length on a thin white cable, a bulb every 10 cm. Far away they are one soft band.
  vec4 icicles(float drop) {
    float i = floor(at.x / .15), beside = at.x - (i + .5) * .15, down = -at.y, blur = 1.5 * pixel;
    float bulbs = max(1., floor(drop * (.3 + .7 * fract(sin((i + vLook.z) * 12.9898) * 43758.5453)) * 10. + .01)), end = .1 * bulbs;
    float along = down - .1 * (clamp(floor(down * 10.), 0., bulbs - 1.) + .5), many = smoothstep(.25, .6, pixel / .15);
    float band = smoothstep(-blur - .05, 0., down) * (1. - smoothstep(.3 * drop, drop + blur, down));
    vec2 light = row(beside, .15, 1.) * row(along, .1, mix(edge(max(down - end, -down)), band, many));
    float thin = min(1., .008 / pixel), drops = edge(max(down - end, -down)) * mix(edge(abs(beside) - .004) * thin, .05, many);
    vec3 mean = .25 * (tint(0.) + tint(1.) + tint(2.) + tint(3.));
    return vec4(mix(tint(i), mean, many) * dot(light, vec2(2., .6)), max(drops, edge(abs(down) - .006) * thin));
  }
  void main() {
    // The ends go out over one pixel. Cut off sharply, the short strings on a tree would flicker from far away.
    float seen = fade * clamp((size * .5 - abs(at.x - size * .5)) / pixel + .5, 0., 1.);
    if (vLook.y < 0.) {
      vec4 hung = icicles(-.01 * vLook.y);
      gl_FragColor = vec4(vec3(.75) * mix(1., .1, lamps) * hung.a + min(hung.rgb, 1.) * power, hung.a) * seen;
      return;
    }
    float gap = vLook.y * .01, i = floor(at.x / gap), beside = at.x - (i + .5) * gap;
    // The light of one bulb: a pixel wider than the bulb spreads it.
    float core = max(.028, pixel * .7), halo = max(.12, pixel * 1.1), d = beside * beside + at.y * at.y;
    float bulb = 1.7 * exp(-d / (core * core)) * .028 / core + .42 * exp(-d / (halo * halo)) * .12 / halo;
    bulb *= .75 + .5 * fract(sin((i + vLook.z) * 12.9898) * 43758.5453);
    // The same light spread along the string, in the mean colour.
    float even = 1.77 / gap * (.0476 * exp(-at.y * at.y / (core * core)) + .0504 * exp(-at.y * at.y / (halo * halo)));
    vec3 light = mix(tint(i) * bulb, .25 * (tint(0.) + tint(1.) + tint(2.) + tint(3.)) * even, smoothstep(.25, .6, pixel / gap));
    float most = max(light.r, max(light.g, light.b));
    if (most > 1.) light = mix(light / most, vec3(1.), .45 * (1. - 1. / most));
    float wire = edge(abs(at.y) - .008) * min(1., .016 / pixel);
    float glass = edge(length(vec2(beside, at.y + .03)) - .032) * step(pixel, .05);
    vec3 body = mix(vec3(.13), tint(i) * .8 + .1, glass) * mix(1., .1, lamps);
    // One pass for both: the wire hides what is behind it, the light is added.
    gl_FragColor = vec4(body * max(wire, glass) + light * power, max(wire, glass)) * seen;
  }`;

const windowVertex = `
  uniform float viewportHeight, reach;
  attribute vec3 from, span, look;
  flat varying vec3 vLook;
  flat varying vec2 size;
  varying vec2 at;           // metres from the middle of the foot
  varying float pixel, fade;
  void main() {
    vec3 start = from * .01, across = vec3(span.x, 0., span.z) * .01, eye = cameraPosition - modelMatrix[3].xyz;
    size = vec2(length(across), span.y * .01);
    float away = distance(eye, start + across * .5);
    pixel = 2. * away / (projectionMatrix[1][1] * viewportHeight);
    fade = 1. - smoothstep(reach * .55, reach, away);
    float glow = .12 + min(1.5 * pixel, .3);      // room for the light around the thing
    at = vec2((position.x - .5) * (size.x + 2. * glow), mix(-glow, size.y + glow, position.y * .5 + .5));
    vLook = look;
    vec4 view = modelViewMatrix * vec4(start + across * (.5 + at.x / size.x) + vec3(0., at.y, 0.), 1.);
    gl_Position = fade > 0. ? projectionMatrix * vec4(view.xyz * (1. - .0012), 1.) : vec4(2., 2., 2., 1.);
  }`;
const windowFragment = `
  uniform vec3 colors[COLORS];
  uniform float power, lamps;
  flat varying vec3 vLook;
  flat varying vec2 size;
  varying vec2 at;
  varying float pixel, fade;
  vec3 tint(float i) { return colors[int(vLook.x) * 4 + int(mod(i, 4.))]; }
  float edge(float d) { return clamp(.5 - d / max(pixel, .004), 0., 1.); }
  float noise(float n) { return fract(sin(n * 12.9898 + vLook.z) * 43758.5453); }
  // The light of a bulb of this radius. A pixel wider than the bulb spreads it.
  float bulb(float d, float radius) {
    float core = max(radius, pixel * .7), halo = max(radius * 4., pixel * 1.1);
    return 1.5 * exp(-d * d / (core * core)) * radius / core + .35 * exp(-d * d / (halo * halo)) * radius * 4. / halo;
  }
  void main() {
    vec3 mean = .25 * (tint(0.) + tint(1.) + tint(2.) + tint(3.)), body = vec3(0.), light = vec3(0.);
    float cover = 0., h = at.y / size.y;
    if (vLook.y < .5) {                           // a little tree: three tiers on a short trunk
      float tier = fract(h * 3.2), side = (1. - h) * .5 * size.x * (1. - .26 * tier);
      cover = edge(max(h > .1 ? abs(at.x) - side : max(abs(at.x) - .04, -at.y), at.y - size.y));
      body = h > .1 ? vec3(.08, .24, .12) * (.8 + .4 * noise(floor(at.x * 50.) + 9. * floor(at.y * 50.))) : vec3(.25, .16, .1);
      light = body * cover * (.7 + .8 * mean);
      for (float k = 0.; k < 16.; k++) {          // left, middle and right in turn, so that the lights spread over the whole tree
        float y = .14 + .048 * k, x = (mod(k, 3.) - 1. + .5 * (noise(k) - .5)) * .36 * size.x * (1. - y);
        light += tint(k) * bulb(distance(at, vec2(x, y * size.y)), .013);
      }
      light += vec3(1., .82, .4) * 1.6 * bulb(distance(at, vec2(0., size.y * .96)), .016);
    } else if (vLook.y < 1.5) {                   // a paper star with five, six or eight rays, lit from inside
      vec2 p = at - vec2(0., size.y * .5);
      float r = length(p) / (.5 * size.y), rays = vLook.z < 86. ? 5. : vLook.z < 171. ? 6. : 8.;
      float turn = 6.28318 / rays, angle = atan(p.x, p.y), a = abs(mod(angle + turn * .5, turn) - turn * .5);
      // The side of a ray runs from its tip at (1, 0) to the notch between two rays.
      vec2 notch = .45 * vec2(cos(turn * .5), sin(turn * .5)), n = normalize(vec2(notch.y, 1. - notch.x));
      float d = dot(r * vec2(cos(a), sin(a)) - vec2(1., 0.), n) * .5 * size.y, inside = edge(d);
      float fold = mod(angle + turn * 8., turn) < turn * .5 ? 1. : .72;
      vec3 paper = mix(vec3(1., .78, .42), mean, .55);
      cover = max(inside, .4 * edge(d - .03) * power);      // a dark rim, so that it shows in a lit window too
      body = mix(vec3(.93, .88, .78), paper, .35) * fold * inside;
      light = paper * (inside * fold * (1.05 - .45 * r) + .25 * exp(-16. * max(0., d) / size.y));
    } else if (vLook.y < 2.5) {                   // seven candles on a wooden arch
      float high = size.y - .1, wide = .47 * size.x;
      float ring = abs(length(vec2(at.x / wide, max(0., at.y - .04) / high)) - 1.) * high;
      float wood = max(edge(max(abs(at.y - .025) - .025, abs(at.x) - size.x * .5)), edge(ring - .014) * step(.04, at.y));
      cover = wood;
      body = vec3(.52, .36, .2);
      for (float k = -3.; k < 4.; k++) {
        float x = k * .145 * size.x, y = .04 + high * sqrt(1. - x * x / (wide * wide));
        float wax = edge(max(abs(at.x - x) - .011, abs(at.y - y - .02) - .025));
        cover = max(cover, wax);
        body = mix(body, vec3(.95, .92, .84), wax);
        light += vec3(1., .72, .36) * bulb(distance(at, vec2(x, y + .06)), .022);
      }
      light += body * cover * vec3(.3, .2, .1);
    } else if (vLook.y < 3.5) {                   // a wreath of twigs with a red bow and nine little lights
      vec2 p = at - vec2(0., size.y * .5);
      float r = length(p), ring = .34 * size.y, turn = atan(p.y, p.x) / 6.28318 + .5;
      cover = edge(abs(r - ring) - size.y * (.08 + .07 * noise(floor(turn * 40.) + 41. * floor(r * 60.))));
      body = mix(vec3(.06, .2, .09), vec3(.17, .4, .19), noise(floor(turn * 48.) + 49. * floor(r * 50.)));
      vec2 q = vec2(abs(p.x), p.y + ring);
      float bow = edge(min(max(q.x - .1, abs(q.y) - .012 - .4 * q.x), max(abs(q.x + .4 * q.y) - .02, max(q.y, -q.y - .13))));
      cover = max(cover, bow);
      body = mix(body, vec3(.72, .08, .08), bow);
      light = body * cover * (.35 + .5 * mean);
      for (float k = 0.; k < 9.; k++) light += tint(k) * bulb(distance(p, ring * vec2(cos(k * .698), sin(k * .698))), .011);
    } else {                                      // a garland of twigs or a bare string on the frame of a door, both sides alike
      vec2 p = vec2(abs(at.x), at.y), way = vec2(.5 * size.x, size.y) - .08;
      bool upright = way.x - p.x < way.y - p.y;
      float off = upright ? abs(p.x - way.x) : abs(p.y - way.y), along = upright ? p.y : way.y + way.x - p.x;
      float gap = (way.x + way.y) / floor((way.x + way.y) / .16), i = floor(along / gap), beside = along - (i + .5) * gap;
      bool twigs = vLook.y < 4.5;
      float thick = twigs ? .045 + .035 * noise(floor(at.x * 50.) + 151. * floor(at.y * 50.)) : .007, stands = step(0., at.y);
      cover = edge(off - thick) * min(1., 2. * thick / pixel) * stands;
      body = twigs ? mix(vec3(.07, .2, .09), vec3(.16, .35, .17), noise(floor(at.x * 45.) + 137. * floor(at.y * 45.))) : vec3(.13);
      // As along the roof: single bulbs close by, and farther away the same light as an even line.
      float core = max(.02, pixel * .7), halo = max(.08, pixel * 1.1);
      float even = 1.77 * .02 / gap * (1.5 * exp(-off * off / (core * core)) + 1.4 * exp(-off * off / (halo * halo)));
      light = stands * mix(tint(i) * bulb(length(vec2(beside, off)), .02) * (.75 + .5 * noise(i)), mean * even, smoothstep(.25, .6, pixel / gap));
      light += body * cover * mean * (twigs ? .5 : 0.);
    }
    float most = max(light.r, max(light.g, light.b));
    if (most > 1.) light = mix(light / most, vec3(1.), .45 * (1. - 1. / most));
    gl_FragColor = vec4(body * mix(1., .1, lamps) * cover + light * power, cover) * fade;
  }`;

const strip = new THREE.BufferGeometry()
  .setAttribute('position', new THREE.Float32BufferAttribute([0, -1, 0, 1, -1, 0, 1, 1, 0, 0, 1, 0], 3)).setIndex([0, 1, 2, 0, 2, 3]);

export function rowGeometry(numbers) {
  if (!numbers.length || numbers.length % COLUMNS) throw new Error('Not a file of lights on homes');
  const geometry = new THREE.InstancedBufferGeometry(), box = new THREE.Box3(), p = new THREE.Vector3(), way = new THREE.Vector3();
  geometry.setAttribute('position', strip.getAttribute('position'));
  geometry.setIndex(strip.getIndex());
  const rows = new THREE.InstancedInterleavedBuffer(new Float32Array(numbers), COLUMNS);
  ['from', 'span', 'look'].forEach((name, k) => geometry.setAttribute(name, new THREE.InterleavedBufferAttribute(rows, 3, 3 * k)));
  geometry.instanceCount = rows.count;
  for (let i = 0; i < numbers.length; i += COLUMNS) {
    box.expandByPoint(p.fromArray(numbers, i)).expandByPoint(p.add(way.fromArray(numbers, i + 3)));
  }
  box.min.multiplyScalar(.01);
  box.max.multiplyScalar(.01);
  geometry.boundingSphere = box.getBoundingSphere(new THREE.Sphere());
  geometry.boundingSphere.radius += 1;
  return geometry;
}

// `homes`: what the group's file says of them. `parts`: the manifest's files, each {file, at}. `read(file)` gives its content, or
// null once the season is over. `uniforms`: the `power` of these lights and that of the street `lamps`, which tells wires
// and the things in windows night from day. The squares are drawn as children of `parent`.
export function createFestiveHomes({homes, parts = [], parent, project, read, uniforms, measure, drawn, reach}) {
  if (homes.version !== 1) throw new Error('Unknown version of the lights on homes');
  // The shader writes display values, as the bulbs of decorations.js do.
  const colors = homes.palettes.flat().map(tint => new THREE.Color().setStyle(tint, THREE.LinearSRGBColorSpace));
  const layer = (names, order, far, shaders) => ({names, order, far, material: new THREE.ShaderMaterial({...shaders,
    defines: {COLORS: colors.length}, uniforms: {...uniforms, colors: {value: colors}, reach: {value: far}},
    transparent: true, depthWrite: false, toneMapped: false, premultipliedAlpha: true})});
  const layers = [layer(['strings', 'icicles'], 5, reach, {vertexShader, fragmentShader, side: THREE.DoubleSide}),
    layer(['windows', 'doors'], 4, Math.min(reach, THING_M), {vertexShader: windowVertex, fragmentShader: windowFragment})];
  const half = homes.cell_m / 2 + 30;           // a home on the border reaches over it
  const cells = parts.map(({file, at: [lon, lat, y]}) => ({file, y, spot: project([lon, lat]), meshes: [], state: 'away', away: Infinity}));

  let disposed = false;

  async function load(cell) {
    cell.state = 'loading';
    let state = 'away';
    try {
      const content = await read(cell.file);
      if (!content || disposed || cell.away > reach) return;
      const present = layers.map(({names, ...layer}) => ({...layer, rows: names.flatMap(name => content[name] ?? [])})).filter(({rows}) => rows.length);
      if (content.version !== 1 || !present.length) throw new Error('Not a file of lights on homes');
      cell.meshes = present.map(({rows, order, far, material}) => {
        const mesh = new THREE.Mesh(rowGeometry(rows), material);
        mesh.position.set(cell.spot[0], 0, cell.spot[1]);
        mesh.renderOrder = order;
        mesh.raycast = () => {};
        mesh.onBeforeRender = measure;
        mesh.userData.far = far;
        return mesh;
      });
      parent.add(...cell.meshes);
      state = 'ready';
      drawn();                                  // no shadow changes: the lights cast none
    } catch (error) {
      state = 'failed';                         // asked for again on the next date shown
      console.warn('Lights on homes unavailable', error);
    } finally {
      cell.state = state;
    }
  }

  return {
    materials: layers.length,
    // After the squares themselves have gone with `parent`.
    dispose() {
      disposed = true;
      for (const {material} of layers) material.dispose();
    },
    retry() { for (const cell of cells) if (cell.state === 'failed') cell.state = 'away'; },
    follow(eye) {
      const far = uniforms.power.value > 0 ? reach : Math.min(reach, DAY_M);
      for (const cell of cells) {
        const [x, z] = cell.spot;
        cell.away = Math.hypot(Math.max(0, Math.abs(eye.x - x) - half), eye.y - cell.y, Math.max(0, Math.abs(eye.z - z) - half));
        for (const mesh of cell.meshes) mesh.visible = cell.away < Math.min(far, mesh.userData.far);
        if (cell.away < far && cell.state === 'away') load(cell);
        if (cell.away > 1.3 * reach && cell.meshes.length) {
          parent.remove(...cell.meshes);
          for (const mesh of cell.meshes) mesh.geometry.dispose();
          Object.assign(cell, {meshes: [], state: 'away'});
        }
      }
    },
  };
}
