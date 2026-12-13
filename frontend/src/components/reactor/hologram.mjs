// The renderer eases every numeric field; accent uses a separate linear RGB interpolation.
const profile = (label, accent, energy, core, paths, shell, speed, axis, turbulence, alignment, assembly, expansion, sweep, voice, breath) => ({
  label, accent, motion: { energy, core, paths, shell, speed, axis, turbulence, alignment, assembly, expansion, sweep, voice, breath },
});
export const CONFIG = Object.freeze({
  colors: { core: '#C7F2FF', middle: '#3AD3FF', shell: '#2285FF' },
  seed: 958131,
  core: { strands: 412, steps: 20, radius: 0.49 },
  orbit: { bands: 14, steps: 156, minRadius: 0.62, maxRadius: 1.68, streams: 24, streamSteps: 25 },
  shell: { lines: 5100, sparks: 7200, markEvery: 10, radius: 1.84 },
  camera: { fov: 37, distance: 7.65, minAspect: 0.92, parallax: 0.31 },
  optics: { exposure: 1.02, bloom: 0.78, haze: 0.28, scanline: 0.033, aberration: 0.0021 },
  fragmentGain: { core: 0.82, middle: 1.76, shell: 2.08 },
  quality: {
    high:     { density: 1,    dpr: 1.65, scale: 1,    bloom: 0.42 },
    balanced: { density: 0.69, dpr: 1.35, scale: 0.92, bloom: 0.31 },
    low:      { density: 0.4,  dpr: 1,    scale: 0.79, bloom: 0.23 },
  },
  adaptive: { window: 2.5, cooldown: 6, slowMs: 23, fastMs: 17.7, maxPixels: 2300000 },
  motion: { smoothing: 4.6, attack: 18, release: 6, interrupt: 3.0, shutdown: 1.65 },
  initialIntensity: 0.82,
  states: {
    //                         accent     energy/core/paths/shell   speed/axis   noise/alignment/assembly/expansion/sweep/voice/breath
    initializing: profile('Initializing', '#76DDFF', .86,.91,1.02,1.04, .44, .26, .15,.14,1,  .04,0, 0,.12),
    online:       profile('Online',       '#168DFF', .89,.90,1.05,1.09, .48, .00, .20,.12,1,     0,0, 0,.12),
    standby:      profile('Standby',      '#244CAA', .57,.99, .78, .84, .12,-.21, .08,.08,1, -.07,0, 0,.30),
    listening:    profile('Listening',    '#00FFCF', .88,.75,1.04,1.18, .39,-.51, .16,.31,1, -.05,0,-1,.08),
    thinking:     profile('Thinking',     '#9970FF', .95,1.1,1.02, .83,1.29, .75, .69,.24,1, -.03,0, 0,.08),
    planning:     profile('Planning',     '#FFC04D', .89,.79,1.62, .81, .42,-.69, .11,.98,1,  .03,.22,0,.07),
    executing:    profile('Executing',    '#35EE90', .95,.93,1.30,1.02, .83, .51, .33,.57,1,  .04,1, 0,.08),
    speaking:     profile('Speaking',     '#8CECFF', .94,.97,1.15,1.04, .65,-.26, .24,.21,1,  .04,0, 1,.09),
    interrupted:  profile('Interrupted',  '#FF7944', .90,.87,1.26,1.21, .32,-.72, .31,.11,1,  .06,0, 0,.05),
    unavailable:  profile('Unavailable',  '#C32D45', .42,.92, .88, .82, .06, .19, .03,.23,1, -.08,0, 0,.035),
    shutting_down:profile('Shutting down','#708399', .75,.68, .88, .96, .15, .55, .13,.22,0,  .12,0, 0,.02),
  },
});

export function createReactor(THREE, canvas, stage, { transparent = false, embedded = false, onStatus, onState } = {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, premultipliedAlpha: true, antialias: false, depth: false, stencil: false, powerPreference: 'low-power' });
  if (embedded) renderer.debug.onShaderError = () => { throw new Error('Reactor shader unavailable'); };
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(CONFIG.camera.fov, 1, 0.1, 20);
  const field = new THREE.Group();
  scene.add(field);

  let seed = CONFIG.seed;
  const random = () => {
    seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5;
    return (seed >>> 0) / 4294967296;
  };
  const tau = 2 * Math.PI;
  const between = (a, b) => a + (b - a) * random();
  const clamp = (value, fallback) => Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : fallback;
  const color = name => new THREE.Color(CONFIG.colors[name]);
  const coreColor = color('core'), orbitColor = color('middle'), shellColor = color('shell');
  const accents = Object.fromEntries(Object.entries(CONFIG.states).map(([key, value]) => [key, new THREE.Color(value.accent)]));
  const bands = [];
  // Geometry creation only. Each segment shares its endpoint seeds; no CPU particle updates in frame().
  function batch(capacity, points, layer, rgb, populate) {
    const positions = new Float32Array(capacity * 3);
    const attributes = new Float32Array(capacity * 4);
    let count = 0;
    function vertex(x, y, z, salt, energy, size, band) {
      positions.set([x, y, z], count * 3);
      attributes.set([salt, energy, size, band], count++ * 4);
    }
    function segment(ax, ay, az, bx, by, bz, salt, energy, band = 0) {
      vertex(ax, ay, az, salt, energy, 0, band);
      vertex(bx, by, bz, salt, energy, 0, band);
    }
    populate(segment, vertex);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    geometry.setAttribute('aFragment', new THREE.BufferAttribute(attributes, 4));
    const material = new THREE.ShaderMaterial({
      uniforms: { ...uniforms, uLayer: { value: layer }, uColor: { value: rgb },
        uGain: { value: layer === 0 ? CONFIG.fragmentGain.core : layer === 1 ? CONFIG.fragmentGain.middle : CONFIG.fragmentGain.shell } },
      defines: points ? { SPARKS: 1 } : {},
      vertexShader, fragmentShader, blending: THREE.AdditiveBlending, transparent: true,
      depthTest: false, depthWrite: false, toneMapped: false,
    });
    const mesh = points ? new THREE.Points(geometry, material) : new THREE.LineSegments(geometry, material);
    mesh.frustumCulled = false;
    bands.push({ mesh, count, stride: points ? 1 : 2 });
    return mesh;
  }

  const uniform = value => ({ value });
  const uniforms = {
    uTime: uniform(0), uDrive: uniform(0.7), uTurbulence: uniform(0.1), uAlignment: uniform(0.1),
    uAssembly: uniform(1), uExpand: uniform(0), uPulse: uniform(0), uShock: uniform(0),
    uPixel: uniform(1), uMotion: uniform(1), uSound: uniform(0), uVoiceMode: uniform(0), uWave: uniform(0),
    uBreath: uniform(0.12), uCore: uniform(1), uPaths: uniform(1), uShell: uniform(1),
    uAccent: uniform(accents.online.clone()), uSignature: uniform(1), uDisperse: uniform(0),
  };
  const shaderNoise = `float hash(float n) { return fract(sin(n * 127.1 + 13.1) * 43758.5453); }`;
  const vertexShader = /* glsl */`
    attribute vec4 aFragment;
    uniform float uTime, uTurbulence, uAlignment, uAssembly, uExpand, uPixel, uLayer, uMotion, uSound, uShock;
    uniform float uWave, uVoiceMode, uDisperse;
    varying vec4 vInfo;
    varying vec3 vPosition;
    varying vec2 vRoute;
    ${shaderNoise}
    mat2 rot(float a) { return mat2(cos(a), sin(a), -sin(a), cos(a)); }
    void main() {
      float salt = aFragment.x;
      vec3 p = position;
      float band = aFragment.w;
      float phase = atan(p.y + .00001, p.x + .00001);
      if (uLayer == 1. && band >= 0.) {
        // Paired paths share an axis but separate into lanes as Planning aligns them.
        float plane = floor(band * .5);
        p.xz = rot((hash(plane + 2.) - .45) * (uTime * .071 + uAlignment * 1.7)) * p.xz;
        p.yz = rot(sin(plane * 2.1) * (uAlignment * 1.04 + .13 * sin(uTime * .21 + plane))) * p.yz;
        p *= 1. + uAlignment * (.09 * mod(band, 2.) + .036 * cos(phase * 2. + plane));
      }
      float t = uTime;
      vec3 warp = sin(p.yzx * (uLayer < .5 ? 7. : 4.0) + t * vec3(1.09, .83, -1.21));
      warp += .48 * sin(p.zxy * 8.1 - t * vec3(-.91, 1.16, .45));
      p += warp * uTurbulence * uMotion * (uLayer < .5 ? .102 : .036);
      float reveal = smoothstep(salt * .56, salt * .56 + .38, uAssembly);
      float radial = length(p);
      float wave = sin(radial * 13. - sign(uVoiceMode) * uWave);
      float swell = max(0., uVoiceMode) * uSound * (uLayer < .5 ? .43 : .17);
      p *= 1. + uExpand + swell + wave * uSound * abs(uVoiceMode) * uMotion * .045
        + (1. - reveal) * (.20 + salt * .51) + uDisperse * (.22 + salt * .33);
      p += (1. - reveal) * (vec3(hash(salt + 3.), hash(salt + 7.), hash(salt + 11.)) - .5) * .75;
      p.x += (hash(floor(p.y * 7.) + salt) - .5) * .91 * uShock;
      p.z += sin(floor(p.y * 12.) + salt * 8.) * .36 * uShock;
      vRoute = vec2(phase, band);
      vec4 view = modelViewMatrix * vec4(p, 1.);
      gl_Position = projectionMatrix * view;
      #ifdef SPARKS
        gl_PointSize = clamp(aFragment.z * uPixel * (7.0 / -view.z) * (1. + uSound * .45), .9, 7.5);
      #endif
      vInfo = vec4(salt, aFragment.y, reveal, clamp((7.7 + view.z) * .39 + .68, .18, 1.18));
      vPosition = p;
    }`;
  const fragmentShader = /* glsl */`
    uniform vec3 uColor, uAccent;
    uniform float uTime, uDrive, uLayer, uPulse, uSound, uMotion, uGain, uVoiceMode, uWave;
    uniform float uBreath, uCore, uPaths, uShell, uSignature;
    varying vec4 vInfo;
    varying vec3 vPosition;
    varying vec2 vRoute;
    ${shaderNoise}
    void main() {
      float id = vInfo.x;
      float twinkle = sin(uTime * (1. + hash(id * 16.) * 3.) + id * 118.) * .5 + .5;
      float glitch = step(.954, hash(floor(uTime * 7. + id * 61.) * .13 + id));
      float flicker = mix(1., .78 + .32 * twinkle - .25 * glitch, uMotion);
      float radius = length(vPosition);
      float route = uLayer == 1. && vRoute.y >= 0. ? vRoute.x * .32 : dot(vPosition, vec3(.73,.43,-.53)) * .35;
      float wave = fract(uTime * .69 - route + vRoute.y * .19);
      float pulse = pow(max(0., 1. - 5. * abs(wave - .42)), 2.) * uPulse;
      float audioWave = pow(.5 + .5 * sin(radius * 13. - sign(uVoiceMode) * uWave), 3.)
        * abs(uVoiceMode) * uSound * uMotion;
      float breath = 1. + uMotion * uBreath * (sin(uTime * 1.37) + .47 * sin(uTime * .331 + id));
      float activity = uLayer < .5 ? uCore : uLayer < 1.5 ? uPaths : uShell;
      vec3 ink = mix(uAccent, uColor, uSignature * (uLayer < .5 ? .48 : .10 + .40 * step(.80, id)));
      if (uLayer > .5) {
        float edge = smoothstep(.92, 1.85, radius) * smoothstep(.23,.72,vInfo.w);
        ink = mix(ink, mix(uAccent, vec3(.34,.81,1.), uSignature), edge * (.14 + .34 * step(.80, id)));
      }
      if (vRoute.y < 0.) activity *= .64 + .64 * pow(max(0., sin(radius * 9. - uTime * 2.7 + id * 47.)), 7.) * uMotion;
      float mask = 1.;
      #ifdef SPARKS
        vec2 uv = gl_PointCoord * 2. - 1.;
        float d = dot(uv, uv);
        mask = exp(-d * 4.3) * (1. - smoothstep(.50, 1., d));
      #endif
      float soundGain = mix(.40, .76, max(0., uVoiceMode));
      float a = uGain * vInfo.y * vInfo.z * vInfo.w * flicker * uDrive * activity * breath * mask
        * (1. + pulse * 2.25 + audioWave * 1.58 + uSound * soundGain);
      gl_FragColor = vec4(ink, clamp(a, 0., .87));
    }`;

  const core = batch(CONFIG.core.strands * CONFIG.core.steps * 2, false, 0, coreColor, (segment) => {
    const q = new THREE.Quaternion();
    const v = new THREE.Vector3(), last = new THREE.Vector3();
    const axis = new THREE.Vector3();
    for (let i = 0; i < CONFIG.core.strands; i++) {
      const salt = random(), spread = Math.pow(random(), .84);
      const radius = CONFIG.core.radius * (.29 + spread * 1.04);
      // Offset intersecting bundles to keep the knot from collapsing into one white pin.
      const lobe = i % 3 * tau / 3;
      const center = new THREE.Vector3(.13 * Math.cos(lobe) + between(-.14, .14), .095 * Math.sin(lobe) + between(-.10, .10), between(-.19, .19));
      axis.set(between(-1, 1), between(-1, 1), between(-1, 1)).normalize();
      q.setFromAxisAngle(axis, between(0, tau));
      const phase = between(0, tau), len = between(1.1, 4.4), lift = between(.08, .42), cut = between(.47, .93);
      const bright = between(.078, .32) * (.69 + spread * .39) * (salt > .92 ? 1.58 : 1);
      for (let j = 0; j <= CONFIG.core.steps; j++) {
        const f = j / CONFIG.core.steps, t = phase + f * len;
        const r = radius * (1.04 + .24 * Math.sin(t * 2.2 + salt * 8) + .22 * Math.cos(f * 4));
        v.set(Math.cos(t) * r, Math.sin(t) * r * (.55 + salt * .40), r * lift * Math.sin(t * 2.57 + phase)).applyQuaternion(q).add(center);
        if (j && !(f > cut && f < cut + .05)) {
          const taper = .45 + .55 * Math.sin(f * Math.PI);
          segment(last.x, last.y, last.z, v.x, v.y, v.z, salt, bright * taper);
        }
        last.copy(v);
      }
    }
  });

  const { bands: orbitBands, steps: orbitSteps, minRadius, maxRadius, streams, streamSteps } = CONFIG.orbit;
  const orbits = batch((orbitBands * orbitSteps * 3 + streams * streamSteps) * 2, false, 1, orbitColor, segment => {
    const q = new THREE.Quaternion(), v = new THREE.Vector3(), next = new THREE.Vector3();
    const a = new THREE.Vector3(), b = new THREE.Vector3();
    const stroke = (a, b, salt, lum, lane) => segment(a.x, a.y, a.z, b.x, b.y, b.z, salt, lum, lane);
    const arcStep = tau / orbitSteps;
    for (let i = 0; i < orbitBands; i += 2) {
      const level = i / (orbitBands - 2);
      const radius = minRadius + (maxRadius - minRadius) * level;
      const phase = between(0, tau), offset = between(-.16, .18);
      q.setFromEuler(new THREE.Euler(between(-1.28, 1.28), between(-1.21, 1.21), between(-1.65, 1.65)));
      const point = (t, r, out) => out.set(Math.cos(t) * r, Math.sin(t) * r * (.91 + .07 * Math.sin(phase)), offset + Math.sin(t + phase) * r * .075).applyQuaternion(q);
      const sectors = [between(.34, .78), between(.63, .86), between(.33, .69), between(.61, .85)];
      for (let lane = 0; lane < 2; lane++) {
        for (let j = 0; j < orbitSteps; j++) {
          const t = phase + j * arcStep + lane * .14;
          const sector = j / orbitSteps * 4, f = sector % 1;
          if (f > sectors[Math.floor(sector)] - lane * .10 || (lane && j % 9 > 6)) continue;
          const r = radius + lane * .052 + radius * .027 * Math.sin(t * 3 - phase);
          const salt = random(), lum = between(.32, .70) * (lane ? .61 : 1);
          point(t, r, v);
          point(t + arcStep * (lane ? .79 : 1.02), r, next);
          stroke(v, next, salt, lum, i + lane);
          if (!lane && j % 4 !== 3) {
            point(t, r + .014, a); point(t + arcStep, r + .014, b);
            stroke(a, b, salt, lum * .46, i);
          }
          if (j % (lane ? 5 : 7) === 0) {
            point(t + .012, r + (j % 14 === 0 ? .095 : .032), b);
            stroke(v, b, salt, lum * 1.35, i + lane);
            if (!lane && j % 14 === 0) {
              point(t + .035, r + .095, a);
              stroke(b, a, salt, lum * 2.15, i);
            }
          }
        }
      }
    }
    for (let i = 0; i < streams; i++) {
      const phase = between(0, tau), rise = between(-.72, .72), curl = between(.70, 2.1) * (i % 2 ? 1 : -1);
      const salt = random(), end = between(1.35, 1.93);
      for (let j = 0; j <= streamSteps; j++) {
        const f = j / streamSteps, t = phase + f * curl, r = .26 + (end - .26) * f;
        v.set(Math.cos(t) * r, rise * r + .16 * Math.sin(f * 6 + phase), Math.sin(t) * r * .80);
        if (j && (j + i) % 9 !== 0) stroke(next, v, salt, (j % 7 === 0 ? .39 : .15) * (1 - .32 * f), -1);
        next.copy(v);
      }
    }
  });

  const p = new THREE.Vector3(), tangent = new THREE.Vector3(), side = new THREE.Vector3();
  const distribution = () => {
    const t = between(0, tau);
    const belt = random();
    const y = belt < .62 ? .51 * Math.sin(t * 1.03 + (belt < .34 ? .54 : 2.64)) + between(-.29, .29) : between(-1, 1);
    const flat = Math.sqrt(Math.max(0, 1 - y * y));
    const wrinkle = Math.sin(t * 5.1 + y * 9.2) * .042 + Math.sin(t * 8.2 - y * 15.3) * .025;
    const depth = random() > .68 ? between(.68, .86) : between(.895, 1.055);
    const r = CONFIG.shell.radius * (depth + wrinkle);
    p.set(r * flat * Math.cos(t), r * y, r * flat * Math.sin(t));
    // Tangential bias with off-axis fragments, rather than latitude and longitude grid lines.
    tangent.set(-Math.sin(t), between(-.43, .41) + .22 * Math.sin(t * 2.4), Math.cos(t)).normalize();
    side.crossVectors(p, tangent).normalize();
    const seams = Math.sin(t * 7.1 + y * 11.4) + .56 * Math.cos(t * 3.7 - y * 12.1);
    return .22 + .78 * Math.max(0, (seams + 1.1) / 2.66) ** 1.22;
  };
  const shell = batch((CONFIG.shell.lines + Math.ceil(CONFIG.shell.lines / CONFIG.shell.markEvery) * 3) * 2, false, 2, shellColor, (segment) => {
    for (let i = 0; i < CONFIG.shell.lines; i++) {
      const cluster = distribution();
      const salt = random(), lum = between(.11, .72) * cluster * (salt > .95 ? 1.6 : 1);
      const len = salt > .88 ? between(.08, .24) : between(.013, .075);
      if (i % 5 === 0) tangent.lerp(side, between(.32, .88)).normalize();
      const x = p.x + tangent.x * len, y = p.y + tangent.y * len, z = p.z + tangent.z * len;
      segment(p.x, p.y, p.z, x, y, z, salt, lum);
      if (i % CONFIG.shell.markEvery === 0) {
        const s = salt > .66 ? between(.019, .046) : between(.007, .016);
        const dx = side.x * s, dy = side.y * s, dz = side.z * s;
        // Offset the last corner on some glyphs: strips, broken rectangles and stepped ticks.
        const tail = salt < .41 ? .53 : 1;
        segment(x, y, z, x + dx, y + dy, z + dz, salt, lum * 1.25);
        segment(x + dx, y + dy, z + dz, p.x + dx * tail, p.y + dy * tail, p.z + dz * tail, salt, lum * .76);
        if (salt > .41) segment(p.x + dx, p.y + dy, p.z + dz, p.x, p.y, p.z, salt, lum * .62);
      }
    }
  });
  const sparks = batch(CONFIG.shell.sparks, true, 2, shellColor, (_segment, vertex) => {
    for (let i = 0; i < CONFIG.shell.sparks; i++) {
      const cluster = distribution(), salt = random();
      if (salt > .973) p.multiplyScalar(between(1.03, 1.14));
      vertex(p.x, p.y, p.z, salt, cluster * between(.13, .64), salt > .968 ? between(2.4, 4.1) : between(1.02, 2.26), 0);
    }
  });
  field.add(sparks, shell, orbits, core);

  // Separable bloom: two low-resolution passes plus one premultiplied composite.
  const target = () => new THREE.WebGLRenderTarget(1, 1, { depthBuffer: false, stencilBuffer: false, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter });
  const image = target(), blurX = target(), blurY = target();
  const post = new THREE.Scene(), postCamera = new THREE.Camera();
  const plane = new THREE.PlaneGeometry(2, 2);
  const shader = (uniforms, fragmentShader) => new THREE.ShaderMaterial({
    uniforms, fragmentShader, depthWrite: false, depthTest: false, toneMapped: false,
    vertexShader: 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=vec4(position.xy,0.,1.); }',
  });
  const blurMaterial = shader({ uImage: uniform(image.texture), uShift: uniform(new THREE.Vector2()) }, /* glsl */`
    varying vec2 vUv;
    uniform sampler2D uImage;
    uniform vec2 uShift;
    void main() {
      vec3 rgb = texture2D(uImage, vUv).rgb * .227;
      rgb += (texture2D(uImage, vUv + uShift * 1.3846).rgb + texture2D(uImage, vUv - uShift * 1.3846).rgb) * .3162;
      rgb += (texture2D(uImage, vUv + uShift * 3.2308).rgb + texture2D(uImage, vUv - uShift * 3.2308).rgb) * .0703;
      gl_FragColor = vec4(rgb, 1.);
    }`);
  const out = { uImage: uniform(image.texture), uBlur: uniform(blurY.texture), uAspect: uniform(1),
    uExposure: uniform(CONFIG.optics.exposure), uBloom: uniform(CONFIG.optics.bloom), uHaze: uniform(CONFIG.optics.haze),
    uScan: uniform(CONFIG.optics.scanline), uAberration: uniform(CONFIG.optics.aberration), uTransparent: uniform(Number(transparent)),
    uFade: uniform(1), uDrive: uniforms.uDrive, uAccent: uniforms.uAccent };
  const composite = shader(out, /* glsl */`
    varying vec2 vUv;
    uniform sampler2D uImage, uBlur;
    uniform float uAspect, uExposure, uBloom, uHaze, uScan, uAberration, uTransparent, uFade, uDrive;
    uniform vec3 uAccent;
    void main() {
      vec2 axis = vUv - .5;
      vec2 chroma = axis * uAberration;
      vec3 raw = texture2D(uImage, vUv).rgb;
      vec3 split = vec3(texture2D(uImage, vUv + chroma).r, raw.g, texture2D(uImage, vUv - chroma).b);
      vec2 p = vec2(axis.x * max(1., uAspect), axis.y * max(1., 1. / uAspect));
      float rr = dot(p, p);
      float haze = exp(-rr * 25.) * (1. - smoothstep(.11, .24, rr));
      vec3 bloom = texture2D(uBlur, vUv).rgb;
      // Keep bright lines crisp. Add the halo mainly where the sharp image is dark.
      float peak = max(raw.r, max(raw.g, raw.b));
      vec3 electric = (mix(raw, split, .31) + bloom * uBloom * (1. - .60 * smoothstep(.16,.8,peak))
        + uAccent * .13 * haze * uHaze * uDrive) * uExposure;
      float scan = 1. - uScan * (.5 + .5 * cos(gl_FragCoord.y * 2.094));
      vec3 rgb = pow(clamp(1. - exp(-electric * 2.40), 0., 1.), vec3(.84)) * scan * uFade;
      gl_FragColor = vec4(rgb, mix(1., max(rgb.r, max(rgb.g, rgb.b)), uTransparent));
    }`);
  const screen = new THREE.Mesh(plane, composite);
  screen.frustumCulled = false;
  post.add(screen);

  const systemMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const active = { ...CONFIG.states.online.motion };
  const motionFields = Object.keys(active);
  const aim = new THREE.Vector2(), pointer = new THREE.Vector2();
  let state = 'online', requestedQuality = 'auto', tier = 'balanced';
  let intensity = CONFIG.initialIntensity, amplitude = 0, envelope = 0;
  let shock = 0, shutting = 0, recoverTo = 'online', timeline = 0, angle = 0, cant = 0, wave = 0, prev = 0;
  let samples = 0, sampleTime = 0, slowWindows = 0, lastTierChange = -10;
  let rendered = false;
  let frameId = 0, width = 1, height = 1, pixel = 1, blurWidth = 1, blurHeight = 1;
  let manualMotion = false, contextLost = false, disposed = false, visible = true;
  const reduce = () => systemMotion.matches || manualMotion;
  const inView = () => !document.hidden && visible && !contextLost && !disposed;
  const observer = new ResizeObserver(resize);
  const intersection = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    onVisibility();
  });

  function resetSamples() { samples = 0; sampleTime = 0; }
  function changeTier(level) {
    tier = level;
    slowWindows = 0;
    canvas.dataset.quality = tier;
    lastTierChange = timeline;
    resetSamples();
    const density = CONFIG.quality[level].density;
    for (let i = 2; i < bands.length; i++) {
      const { mesh, count, stride } = bands[i];
      mesh.geometry.setDrawRange(0, Math.floor(count / stride * density) * stride);
    }
    resize();
  }
  function resize() {
    if (disposed || contextLost) return;
    const w = stage.clientWidth, h = stage.clientHeight;
    if (!w || !h) return;
    const quality = CONFIG.quality[tier], aspect = w / h;
    pixel = Math.min(devicePixelRatio, quality.dpr, Math.sqrt(CONFIG.adaptive.maxPixels / (w * h))) * quality.scale;
    width = Math.max(1, Math.round(w * pixel)); height = Math.max(1, Math.round(h * pixel));
    blurWidth = Math.max(1, Math.round(width * quality.bloom)); blurHeight = Math.max(1, Math.round(height * quality.bloom));
    renderer.setSize(width, height, false);
    image.setSize(width, height); blurX.setSize(blurWidth, blurHeight); blurY.setSize(blurWidth, blurHeight);
    camera.aspect = aspect;
    camera.position.z = CONFIG.camera.distance * Math.max(1, CONFIG.camera.minAspect / aspect);
    camera.updateProjectionMatrix();
    out.uAspect.value = aspect;
    uniforms.uPixel.value = pixel;
    queue();
  }
  function queue() {
    if (!frameId && inView()) frameId = requestAnimationFrame(frame);
  }
  function cancel() {
    if (frameId) cancelAnimationFrame(frameId);
    frameId = 0;
    prev = 0;
    slowWindows = 0;
    resetSamples();
  }
  function onVisibility() {
    if (inView()) queue();
    else if (state === 'shutting_down') dispose();
    else cancel();
  }
  function onMotion() { cancel(); onVisibility(); }
  function onPointer(event) {
    if (reduce()) return;
    const { left, top, width, height } = embedded ? stage.getBoundingClientRect() : { left: 0, top: 0, width: innerWidth, height: innerHeight };
    if (width && height) aim.set(((event.clientX - left) / width - .5) * 2, ((event.clientY - top) / height - .5) * 2);
  }
  function leave() { aim.set(0, 0); }
  function onLost(event) {
    event.preventDefault();
    contextLost = true;
    rendered = false;
    cancel();
    onStatus?.('context-lost');
  }
  function onRestore() { if (!disposed) { contextLost = false; resize(); } }
  function onPageHide(event) { if (!event.persisted) dispose(); else cancel(); }
  function smooth(from, to, gain, dt) { return from + (to - from) * (1 - Math.exp(-gain * dt)); }

  function frame(now) {
    frameId = 0;
    if (!inView()) { prev = 0; return; }
    const quiet = reduce(), elapsed = prev ? (now - prev) / 1000 : 1 / 60;
    prev = now;
    const dt = Math.min(elapsed, .08);
    const interrupted = state === 'interrupted';
    const goal = CONFIG.states[state].motion;
    const recovery = CONFIG.states[recoverTo].motion;
    const jolt = interrupted ? (quiet ? 1 : Math.min(shock * 1.78, 1)) : 1;
    for (const key of motionFields) {
      const target = interrupted ? recovery[key] + (goal[key] - recovery[key]) * jolt : goal[key];
      active[key] = quiet ? target : smooth(active[key], target, CONFIG.motion.smoothing, dt);
    }
    const tint = uniforms.uAccent.value;
    if (quiet) tint.copy(accents[state]);
    else {
      const mix = 1 - Math.exp(-(interrupted ? 12 : CONFIG.motion.smoothing) * dt);
      tint.lerp(accents[interrupted ? recoverTo : state], mix * (1 - jolt));
      tint.lerp(accents[state], mix * jolt);
    }
    // State and envelope are independent. Only the caller supplies amplitude, never a random oscillator.
    const desired = !(embedded && quiet) && (state === 'listening' || state === 'speaking') ? amplitude : 0;
    envelope = quiet ? desired : smooth(envelope, desired, desired > envelope ? CONFIG.motion.attack : CONFIG.motion.release, dt);
    if (!quiet) {
      timeline += dt;
      const speech = Math.max(0, active.voice) * envelope;
      angle += dt * (active.speed + speech * 1.05);
      cant += dt * (active.axis * .47);
      wave = (wave + dt * (4.8 + 12.4 * envelope)) % tau;
      shock *= Math.exp(-CONFIG.motion.interrupt * dt);
      if (state === 'shutting_down') shutting += dt;
      pointer.x = smooth(pointer.x, aim.x, 2.7, dt);
      pointer.y = smooth(pointer.y, aim.y, 2.7, dt);
    }
    const fade = state === 'shutting_down' ? (quiet ? 0 : Math.max(0, 1 - shutting / CONFIG.motion.shutdown)) : 1;
    if (!fade) { dispose(); return; }
    uniforms.uTime.value = timeline;
    uniforms.uDrive.value = intensity * (active.energy + .27 * envelope);
    uniforms.uTurbulence.value = active.turbulence + .17 * envelope;
    uniforms.uAlignment.value = active.alignment;
    uniforms.uAssembly.value = state === 'shutting_down' ? 1 : active.assembly;
    uniforms.uExpand.value = active.expansion - (quiet ? 0 : Math.max(0, -active.voice) * envelope * .038);
    uniforms.uPulse.value = quiet ? 0 : active.sweep;
    uniforms.uVoiceMode.value = quiet ? 0 : active.voice;
    uniforms.uWave.value = wave;
    uniforms.uBreath.value = active.breath;
    uniforms.uCore.value = active.core;
    uniforms.uPaths.value = active.paths;
    uniforms.uShell.value = active.shell;
    uniforms.uDisperse.value = state === 'shutting_down' ? (1 - fade) ** 1.45 : 0;
    uniforms.uSignature.value = state === 'shutting_down' ? fade ** 3 : 1;
    uniforms.uShock.value = quiet ? 0 : shock;
    uniforms.uMotion.value = Number(!quiet);
    uniforms.uSound.value = envelope;
    out.uFade.value = fade ** 1.22;
    out.uBloom.value = CONFIG.optics.bloom + Math.max(0, active.voice) * envelope * .50;
    const turn = quiet ? 0 : angle, precession = quiet ? 0 : cant;
    field.rotation.set(.165 + (quiet ? 0 : CONFIG.camera.parallax * pointer.y), -.22 + (quiet ? 0 : CONFIG.camera.parallax * pointer.x), -.13);
    core.rotation.set(.19 + turn * .72 + precession * .74, .31 + turn * .86, turn * -.41);
    orbits.rotation.set(.29 + turn * .20, .41 - turn * .28, -.12 + turn * .18 + precession);
    shell.rotation.set(.12 - turn * .077 + precession * .41, .11 + turn * .18, turn * .077);
    sparks.rotation.copy(shell.rotation);

    try {
      renderFrame();
    } catch {
      dispose('failed');
      return;
    }
    if (!rendered) { rendered = true; onStatus?.('ready'); }
    if (!quiet && requestedQuality === 'auto' && state !== 'shutting_down') {
      samples++; sampleTime += elapsed;
      if (sampleTime >= CONFIG.adaptive.window) {
        const ms = sampleTime * 1000 / samples;
        if (embedded && tier === 'low') {
          slowWindows = ms > 34 ? slowWindows + 1 : 0;
          if (slowWindows >= 2) { dispose('pressure'); return; }
        }
        if (timeline - lastTierChange > CONFIG.adaptive.cooldown) {
          if (ms > CONFIG.adaptive.slowMs && tier !== 'low') changeTier(tier === 'high' ? 'balanced' : 'low');
          else if (ms < CONFIG.adaptive.fastMs && tier === 'low') changeTier('balanced');
        }
        resetSamples();
      }
    }
    if (!quiet) queue(); else prev = 0;
  }

  function renderFrame() {
    renderer.setClearColor(0x000000, 0);
    renderer.setRenderTarget(image);
    renderer.render(scene, camera);
    screen.material = blurMaterial;
    blurMaterial.uniforms.uImage.value = image.texture;
    blurMaterial.uniforms.uShift.value.set(1.27 / blurWidth, 0);
    renderer.setRenderTarget(blurX);
    renderer.render(post, postCamera);
    blurMaterial.uniforms.uImage.value = blurX.texture;
    blurMaterial.uniforms.uShift.value.set(0, 1.27 / blurHeight);
    renderer.setRenderTarget(blurY);
    renderer.render(post, postCamera);
    screen.material = composite;
    renderer.setRenderTarget(null);
    renderer.render(post, postCamera);
  }

  function setState(value) {
    const next = typeof value === 'string' ? value.trim().toLowerCase().replace(/[ -]+/g, '_') : '';
    if (disposed || !Object.hasOwn(CONFIG.states, next) || next === state) return;
    const fromAudio = state === 'speaking' || state === 'listening';
    if (fromAudio && next !== state) amplitude = 0;
    if (next === 'initializing') active.assembly = .12;
    if (next === 'interrupted') {
      shock = 1;
      recoverTo = state === 'shutting_down' ? 'online' : state;
    }
    shutting = 0;
    state = next;
    canvas.dataset.state = next;
    onState?.(next);
    onVisibility();
  }
  function dispose(status = 'disposed') {
    if (disposed) return;
    disposed = true;
    cancel();
    observer.disconnect(); intersection.disconnect();
    systemMotion.removeEventListener('change', onMotion);
    document.removeEventListener('visibilitychange', onVisibility);
    window.removeEventListener('pagehide', onPageHide);
    window.removeEventListener('pageshow', onVisibility);
    stage.removeEventListener('pointermove', onPointer);
    stage.removeEventListener('pointerleave', leave);
    canvas.removeEventListener('webglcontextlost', onLost);
    canvas.removeEventListener('webglcontextrestored', onRestore);
    for (const { mesh } of bands) { mesh.geometry.dispose(); mesh.material.dispose(); }
    plane.dispose(); blurMaterial.dispose(); composite.dispose();
    image.dispose(); blurX.dispose(); blurY.dispose();
    renderer.dispose(); renderer.forceContextLoss();
    canvas.hidden = true;
    onStatus?.(status);
  }

  systemMotion.addEventListener('change', onMotion);
  document.addEventListener('visibilitychange', onVisibility);
  window.addEventListener('pagehide', onPageHide);
  window.addEventListener('pageshow', onVisibility);
  stage.addEventListener('pointermove', onPointer, { passive: true });
  stage.addEventListener('pointerleave', leave);
  canvas.addEventListener('webglcontextlost', onLost);
  canvas.addEventListener('webglcontextrestored', onRestore);
  observer.observe(stage); intersection.observe(stage);
  canvas.dataset.state = state;
  changeTier(tier);
  return Object.freeze({
    setIntensity(value) { intensity = clamp(value, intensity); queue(); },
    setSpeaking(enabled) { if (enabled === true) setState('speaking'); else if (enabled === false && state === 'speaking') setState('online'); },
    setListening(enabled) { if (enabled === true) setState('listening'); else if (enabled === false && state === 'listening') setState('online'); },
    setState,
    setAudioAmplitude(value) {
      amplitude = clamp(value, amplitude);
      if (!embedded || !reduce()) queue();
    },
    setReducedMotion(enabled) { if (typeof enabled === 'boolean') { manualMotion = enabled; onMotion(); } },
    setQuality(level) {
      if (disposed || (level !== 'auto' && !Object.hasOwn(CONFIG.quality, level))) return;
      requestedQuality = level;
      changeTier(level === 'auto' ? 'balanced' : level);
    },
    dispose,
  });
}
