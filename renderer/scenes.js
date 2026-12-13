// Deterministic three.js scene library for the video renderer.
// The Python driver calls window.setup(spec, w, h) once per shot, then
// window.renderAt(t) for every frame and screenshots the page, so all
// animation is a pure function of t (no clocks, no Math.random()).
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

// ---------- helpers ----------
function mulberry32(a) {
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const ease = (x) => { x = Math.min(1, Math.max(0, x)); return x * x * (3 - 2 * x); };
const col = (c) => new THREE.Color(c);

const NOISE = `
float hash(vec3 p){p=fract(p*0.3183099+.1);p*=17.0;return fract(p.x*p.y*p.z*(p.x+p.y+p.z));}
float noise(vec3 x){vec3 i=floor(x);vec3 f=fract(x);f=f*f*(3.0-2.0*f);
 return mix(mix(mix(hash(i),hash(i+vec3(1,0,0)),f.x),mix(hash(i+vec3(0,1,0)),hash(i+vec3(1,1,0)),f.x),f.y),
            mix(mix(hash(i+vec3(0,0,1)),hash(i+vec3(1,0,1)),f.x),mix(hash(i+vec3(0,1,1)),hash(i+vec3(1,1,1)),f.x),f.y),f.z);}
float fbm(vec3 p){float v=0.,a=.5;for(int i=0;i<6;i++){v+=a*noise(p);p*=2.03;a*=.5;}return v;}
`;

function starField(ctx, n = 6000, r = 400, size = 1.4) {
  const g = new THREE.BufferGeometry();
  const pos = new Float32Array(n * 3), c = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    const u = ctx.rand() * 2 - 1, th = ctx.rand() * Math.PI * 2, rr = r * (0.6 + 0.4 * ctx.rand());
    const s = Math.sqrt(1 - u * u);
    pos.set([rr * s * Math.cos(th), rr * u, rr * s * Math.sin(th)], i * 3);
    const k = 0.6 + 0.4 * ctx.rand(), b = ctx.rand();
    c.set([k * (b > .8 ? 1 : .8), k * .9, k * (b < .3 ? 1 : .85)], i * 3);
  }
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('color', new THREE.BufferAttribute(c, 3));
  const m = new THREE.PointsMaterial({ size, sizeAttenuation: false, vertexColors: true, transparent: true, opacity: .9, depthWrite: false });
  const p = new THREE.Points(g, m); ctx.scene.add(p); return p;
}

function nebula(ctx, hueA, hueB, strength = 0.55) {
  const m = new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false,
    uniforms: { a: { value: col(hueA) }, b: { value: col(hueB) }, s: { value: strength }, t: { value: 0 } },
    vertexShader: `varying vec3 vP; void main(){vP=normalize(position);gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader: NOISE + `uniform vec3 a,b;uniform float s,t;varying vec3 vP;
      void main(){float n=fbm(vP*2.5+vec3(t*.01,0.,0.));float m=fbm(vP*5.+n*2.);
      vec3 c=mix(a,b,m)*pow(n,2.6)*s*2.2; gl_FragColor=vec4(c,1.);}`
  });
  const mesh = new THREE.Mesh(new THREE.SphereGeometry(600, 48, 32), m);
  ctx.scene.add(mesh); return m;
}

function glowSprite(color, size) {
  const c = document.createElement('canvas'); c.width = c.height = 128;
  const g = c.getContext('2d'), gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(.25, 'rgba(255,255,255,.5)'); gr.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), color: col(color), blending: THREE.AdditiveBlending, depthWrite: false, transparent: true }));
  s.scale.set(size, size, 1); return s;
}

// Generic camera choreography: every shot keeps moving (a retention rule:
// static frames lose viewers), but always slowly and with easing.
function cameraRig(ctx, kind, base, target = new THREE.Vector3()) {
  const cam = ctx.camera, d = ctx.dur;
  return (t) => {
    const k = ease(t / d), p = base.clone();
    switch (kind) {
      case 'dolly_in': p.multiplyScalar(1 - 0.28 * k); break;
      case 'push_out': p.multiplyScalar(0.75 + 0.35 * k); break;
      case 'orbit': p.applyAxisAngle(new THREE.Vector3(0, 1, 0), 0.6 * k - 0.3); break;
      case 'rise': p.y += base.length() * 0.35 * (k - 0.5); break;
      case 'static': break;
      default: p.x += base.length() * 0.12 * (k - 0.5); p.multiplyScalar(1 - 0.1 * k); // drift
    }
    cam.position.copy(p); cam.lookAt(target);
  };
}

// ---------- scene builders: (ctx, P) -> update(t) ----------
const S = {};

S.starfield = (ctx, P) => { // warp / travel through space
  nebula(ctx, P.color || '#1b2a6b', ctx.accent, 0.4);
  const n = 5000, L = 400, g = new THREE.BufferGeometry(), base = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) base.set([(ctx.rand() - .5) * 160, (ctx.rand() - .5) * 90, -ctx.rand() * L], i * 3);
  const pos = new Float32Array(base); g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  const pts = new THREE.Points(g, new THREE.PointsMaterial({ size: 2.2 * ctx.H / 1080, sizeAttenuation: false, color: 0xdde8ff, transparent: true, depthWrite: false }));
  ctx.scene.add(pts); ctx.camera.position.set(0, 0, 10);
  const speed = P.speed ?? 60;
  return (t) => {
    for (let i = 0; i < n; i++) pos[i * 3 + 2] = ((base[i * 3 + 2] + t * speed) % L + L) % L - L + 10 - 1;
    g.attributes.position.needsUpdate = true;
    ctx.camera.rotation.z = Math.sin(t * .2) * .05;
  };
};

S.planet = (ctx, P) => {
  const style = P.style || 'rocky'; // rocky | earth | gas | lava | ice | mars
  const pal = {
    rocky: ['#3b3029', '#8a7560', '#c9b79c'], earth: ['#0b2a5b', '#2f6b34', '#e8e8e0'], gas: ['#7a4b2a', '#d9a066', '#f3e2c0'],
    lava: ['#1a0500', '#ff3d00', '#ffd27a'], ice: ['#20406a', '#9cc7e8', '#ffffff'], mars: ['#4a1a0c', '#b2492a', '#e6a06a'],
  }[style] || ['#333', '#777', '#ccc'];
  starField(ctx); nebula(ctx, '#0a1030', ctx.accent, 0.25);
  const R = 10, light = new THREE.Vector3(...(P.light || [-1, 0.4, 0.8])).normalize();
  const mat = new THREE.ShaderMaterial({
    uniforms: { t: { value: 0 }, c0: { value: col(pal[0]) }, c1: { value: col(pal[1]) }, c2: { value: col(pal[2]) }, L: { value: light },
                gas: { value: style === 'gas' ? 1 : 0 }, earth: { value: style === 'earth' ? 1 : 0 }, lava: { value: style === 'lava' ? 1 : 0 } },
    vertexShader: `varying vec3 vN,vP,vW;void main(){vP=position;vN=normalize(normalMatrix*normal);vW=(modelMatrix*vec4(position,1.)).xyz;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader: NOISE + `uniform float t,gas,earth,lava;uniform vec3 c0,c1,c2,L;varying vec3 vN,vP,vW;
      void main(){vec3 p=normalize(vP);float n;
        if(gas>.5){n=fbm(vec3(p.y*9.,p.x*.6+t*.02,p.z*.6))*.6+.4*sin(p.y*22.+fbm(p*3.)*4.);}
        else n=fbm(p*2.2+fbm(p*4.)*.6);
        vec3 c=n<.45?mix(c0,c1,n/.45):mix(c1,c2,(n-.45)/.55);
        if(earth>.5){c=n<.5?mix(vec3(.02,.1,.3),vec3(.05,.25,.5),n*2.):mix(c1,c2*.7,(n-.5)*2.);
          float cl=smoothstep(.55,.75,fbm(p*3.+vec3(t*.03,0.,0.)));c=mix(c,vec3(1.),cl*.85);
          if(abs(p.y)>.82)c=mix(c,vec3(.95),.9);}
        float d=max(dot(normalize(vN),normalize((viewMatrix*vec4(L,0.)).xyz)),0.);
        vec3 col=c*(.03+d*.85);
        if(lava>.5){col+=vec3(1.,.3,.05)*pow(smoothstep(.55,.35,n),3.)*1.6;}
        gl_FragColor=vec4(col,1.);}`
  });
  const planet = new THREE.Mesh(new THREE.SphereGeometry(R, 128, 96), mat);
  planet.rotation.z = 0.35; ctx.scene.add(planet);
  const atm = new THREE.Mesh(new THREE.SphereGeometry(R * 1.06, 96, 64), new THREE.ShaderMaterial({
    side: THREE.BackSide, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false,
    uniforms: { c: { value: col(P.atmosphere || (style === 'earth' ? '#4aa8ff' : style === 'lava' ? '#ff5a1f' : ctx.accent)) } },
    vertexShader: `varying vec3 vN;void main(){vN=normalize(normalMatrix*normal);gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader: `uniform vec3 c;varying vec3 vN;void main(){float i=pow(.72-dot(vN,vec3(0,0,1.)),3.);gl_FragColor=vec4(c,1.)*i*1.4;}`
  }));
  ctx.scene.add(atm);
  if (P.rings) {
    const rg = new THREE.RingGeometry(R * 1.4, R * 2.3, 256, 1);
    const rm = new THREE.ShaderMaterial({ side: THREE.DoubleSide, transparent: true, depthWrite: false,
      uniforms: { c: { value: col(pal[2]) } },
      vertexShader: `varying vec2 vU;void main(){vU=position.xy;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
      fragmentShader: NOISE + `uniform vec3 c;varying vec2 vU;void main(){float r=length(vU);float b=noise(vec3(r*3.,0.,0.))*.7+.3*sin(r*9.);
        gl_FragColor=vec4(c*(.4+b),.35+.4*b);}` });
    const ring = new THREE.Mesh(rg, rm); ring.rotation.x = -Math.PI / 2.3; ring.rotation.y = .2; ctx.scene.add(ring);
  }
  const rig = cameraRig(ctx, P.camera || 'dolly_in', new THREE.Vector3(...(P.cam || [8, 3, 34])));
  return (t) => { mat.uniforms.t.value = t; planet.rotation.y = t * (P.spin ?? 0.06); rig(t); };
};

S.star = (ctx, P) => { // the Sun / a star surface
  starField(ctx, 3000);
  const m = new THREE.ShaderMaterial({ uniforms: { t: { value: 0 }, c: { value: col(P.color || '#ff8a1f') } },
    vertexShader: `varying vec3 vP,vN;void main(){vP=position;vN=normalize(normalMatrix*normal);gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader: NOISE + `uniform float t;uniform vec3 c;varying vec3 vP,vN;void main(){vec3 p=normalize(vP)*4.;
      float n=fbm(p+fbm(p+vec3(t*.15))*1.5);float limb=pow(max(dot(vN,vec3(0,0,1)),0.),.4);
      gl_FragColor=vec4((c*(.25+n*.75)+vec3(1.,.8,.4)*pow(n,4.)*.9)*limb,1.);}` });
  const s = new THREE.Mesh(new THREE.SphereGeometry(10, 128, 96), m); ctx.scene.add(s);
  const g = glowSprite(P.color || '#ff8a1f', 40); g.material.opacity = .45; ctx.scene.add(g);
  const rig = cameraRig(ctx, P.camera || 'dolly_in', new THREE.Vector3(0, 2, 36));
  return (t) => { m.uniforms.t.value = t; s.rotation.y = t * .03; rig(t); };
};

S.black_hole = (ctx, P) => {
  starField(ctx, 8000); nebula(ctx, '#140822', '#3a1a5a', 0.35);
  const hole = new THREE.Mesh(new THREE.SphereGeometry(4, 64, 48), new THREE.MeshBasicMaterial({ color: 0x000000 }));
  ctx.scene.add(hole);
  const diskMat = (inner, outer) => new THREE.ShaderMaterial({
    side: THREE.DoubleSide, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false,
    uniforms: { t: { value: 0 }, c: { value: col(P.color || '#ff9a3c') }, ri: { value: inner }, ro: { value: outer } },
    vertexShader: `varying vec2 vU;void main(){vU=position.xy;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader: NOISE + `uniform float t,ri,ro;uniform vec3 c;varying vec2 vU;void main(){float r=length(vU);float a=atan(vU.y,vU.x);
      float x=(r-ri)/(ro-ri);float sw=a+ t*2.2/(r*.25+.2) ;
      float n=fbm(vec3(cos(sw)*2.,sin(sw)*2.,r*1.2));float i=pow(1.-x,2.2)*smoothstep(0.,.06,x)*(.35+n*1.3);
      vec3 col=mix(c,vec3(1.,.95,.85),pow(1.-x,6.));gl_FragColor=vec4(col*i*2.,i);}` });
  const d1 = diskMat(4.6, 16), disk = new THREE.Mesh(new THREE.RingGeometry(4.6, 16, 256, 8), d1);
  disk.rotation.x = -Math.PI / 2 + 0.12; ctx.scene.add(disk);
  // fake gravitational lensing: the far side of the disk bent over the top, as a ring facing the camera
  const d2 = diskMat(4.3, 7.5), halo = new THREE.Mesh(new THREE.RingGeometry(4.3, 7.5, 256, 4), d2); ctx.scene.add(halo);
  const photon = new THREE.Mesh(new THREE.RingGeometry(4.05, 4.25, 256, 1), new THREE.MeshBasicMaterial({ color: 0xfff1d6, side: THREE.DoubleSide }));
  ctx.scene.add(photon);
  const rig = cameraRig(ctx, P.camera || 'dolly_in', new THREE.Vector3(0, 3.2, 30));
  return (t) => { d1.uniforms.t.value = d2.uniforms.t.value = t; rig(t); halo.lookAt(ctx.camera.position); photon.lookAt(ctx.camera.position); };
};

S.galaxy = (ctx, P) => {
  starField(ctx, 4000);
  const n = P.count || 90000, arms = P.arms || 4, g = new THREE.BufferGeometry();
  const pos = new Float32Array(n * 3), c = new Float32Array(n * 3), rad = new Float32Array(n);
  const inner = col(P.core || '#ffd9a0'), outer = col(P.color || '#5a8cff');
  for (let i = 0; i < n; i++) {
    const r = Math.pow(ctx.rand(), 1.6) * 30, arm = (i % arms) / arms * Math.PI * 2, spin = r * 0.32;
    const sp = Math.pow(ctx.rand(), 3) * (ctx.rand() < .5 ? 1 : -1) * (1 + r * .12) * 1.5;
    const a = arm + spin;
    pos.set([Math.cos(a) * r + sp, (ctx.rand() - .5) * (2.2 - r * .05) * Math.pow(ctx.rand(), 2), Math.sin(a) * r + sp * ctx.rand()], i * 3);
    const m = inner.clone().lerp(outer, r / 30); c.set([m.r, m.g, m.b], i * 3); rad[i] = r;
  }
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('color', new THREE.BufferAttribute(c, 3));
  g.setAttribute('rad', new THREE.BufferAttribute(rad, 1));
  const m = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, vertexColors: true,
    uniforms: { t: { value: 0 }, px: { value: ctx.H / 1080 } },
    vertexShader: `attribute float rad;uniform float t,px;varying vec3 vC;void main(){vC=color;float a=t*.35/(rad*.15+1.);
      vec3 p=vec3(position.x*cos(a)-position.z*sin(a),position.y,position.x*sin(a)+position.z*cos(a));
      vec4 mv=modelViewMatrix*vec4(p,1.);gl_PointSize=px*2.2*(60./-mv.z);gl_Position=projectionMatrix*mv;}`,
    fragmentShader: `varying vec3 vC;void main(){float d=length(gl_PointCoord-.5);if(d>.5)discard;gl_FragColor=vec4(vC,(1.-d*2.)*.55);}` });
  const gal = new THREE.Points(g, m); gal.rotation.x = 0.35; ctx.scene.add(gal);
  const core = glowSprite(P.core || '#ffd9a0', 22); ctx.scene.add(core);
  const rig = cameraRig(ctx, P.camera || 'orbit', new THREE.Vector3(0, 22, 46));
  return (t) => { m.uniforms.t.value = t; rig(t); };
};

S.atom = (ctx, P) => {
  nebula(ctx, '#06121f', ctx.accent, 0.25); starField(ctx, 1500);
  const grp = new THREE.Group(); ctx.scene.add(grp);
  const nuc = P.nucleons || 12;
  for (let i = 0; i < nuc; i++) {
    const s = new THREE.Mesh(new THREE.SphereGeometry(.55, 32, 24), new THREE.MeshStandardMaterial({ color: i % 2 ? 0xff4d6d : 0x8fa3b8, emissive: i % 2 ? 0x400010 : 0x101820, roughness: .35 }));
    const v = new THREE.Vector3(ctx.rand() - .5, ctx.rand() - .5, ctx.rand() - .5).normalize().multiplyScalar(Math.cbrt(ctx.rand()) * 1.1);
    s.position.copy(v); grp.add(s);
  }
  ctx.scene.add(new THREE.AmbientLight(0x404060, 1.2)); const dl = new THREE.PointLight(0xffffff, 300); dl.position.set(5, 8, 10); ctx.scene.add(dl);
  const orbits = [];
  for (let k = 0; k < (P.shells || 3); k++) {
    const r = 5 + k * 2.2, o = new THREE.Group(); o.rotation.set(k * 1.1, k * .7, 0);
    const curve = new THREE.EllipseCurve(0, 0, r, r * .55); const pts = curve.getPoints(200).map(p => new THREE.Vector3(p.x, p.y, 0));
    o.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: ctx.accent, transparent: true, opacity: .45 })));
    const e = glowSprite(ctx.accent, 1.6); o.add(e); grp.add(o); orbits.push({ e, r, ph: k * 2.1, sp: 1.6 - k * .3 });
  }
  const rig = cameraRig(ctx, P.camera || 'orbit', new THREE.Vector3(0, 2, 22));
  return (t) => { for (const o of orbits) { const a = o.ph + t * o.sp; o.e.position.set(Math.cos(a) * o.r, Math.sin(a) * o.r * .55, 0); } grp.rotation.y = t * .1; rig(t); };
};

S.dna = (ctx, P) => {
  nebula(ctx, '#040d18', ctx.accent, 0.3);
  const grp = new THREE.Group(); ctx.scene.add(grp);
  const N = 70, a = col(ctx.accent), b = col(P.color2 || ctx.accent2);
  const sg = new THREE.SphereGeometry(.32, 20, 14);
  for (let i = 0; i < N; i++) {
    const y = (i - N / 2) * .55, ang = i * .32;
    const p1 = new THREE.Vector3(Math.cos(ang) * 3, y, Math.sin(ang) * 3), p2 = p1.clone().set(-p1.x, y, -p1.z);
    for (const [p, c] of [[p1, a], [p2, b]]) { const m = new THREE.Mesh(sg, new THREE.MeshBasicMaterial({ color: c })); m.position.copy(p); grp.add(m); }
    if (i % 2 === 0) grp.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([p1, p2]), new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: .35 })));
  }
  grp.rotation.z = P.tilt ?? .5;
  const dust = starField(ctx, 1200, 60, 1.2);
  const rig = cameraRig(ctx, P.camera || 'drift', new THREE.Vector3(0, 0, 18));
  return (t) => { grp.rotation.y = t * .5; dust.rotation.y = t * .02; rig(t); };
};

S.neural = (ctx, P) => { // brain / network / AI / connections
  nebula(ctx, '#05070f', ctx.accent, 0.25);
  const n = P.nodes || 220, nodes = [];
  for (let i = 0; i < n; i++) nodes.push(new THREE.Vector3(ctx.rand() - .5, ctx.rand() - .5, ctx.rand() - .5).multiplyScalar(30).multiply(new THREE.Vector3(1.4, .8, 1)));
  const ng = new THREE.BufferGeometry().setFromPoints(nodes);
  ctx.scene.add(new THREE.Points(ng, new THREE.PointsMaterial({ color: ctx.accent, size: 4, sizeAttenuation: false })));
  const edges = [], lp = [];
  nodes.forEach((p, i) => {
    const near = nodes.map((q, j) => [q.distanceTo(p), j]).filter(x => x[1] > i).sort((x, y) => x[0] - y[0]).slice(0, 3);
    for (const [, j] of near) { edges.push([p, nodes[j]]); lp.push(p, nodes[j]); }
  });
  ctx.scene.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(lp), new THREE.LineBasicMaterial({ color: ctx.accent, transparent: true, opacity: .18 })));
  const pulses = [], pg = new THREE.BufferGeometry(), pp = new Float32Array(edges.length * 3);
  pg.setAttribute('position', new THREE.BufferAttribute(pp, 3));
  ctx.scene.add(new THREE.Points(pg, new THREE.PointsMaterial({ color: ctx.accent2, size: 5, sizeAttenuation: false, blending: THREE.AdditiveBlending, transparent: true })));
  edges.forEach(() => pulses.push({ ph: ctx.rand(), sp: .3 + ctx.rand() * .8 }));
  const rig = cameraRig(ctx, P.camera || 'orbit', new THREE.Vector3(0, 4, 42));
  const tmp = new THREE.Vector3();
  return (t) => { edges.forEach(([a, b], i) => { const k = (pulses[i].ph + t * pulses[i].sp) % 1; tmp.lerpVectors(a, b, k); pp.set([tmp.x, tmp.y, tmp.z], i * 3); });
    pg.attributes.position.needsUpdate = true; rig(t); };
};

S.wave = (ctx, P) => { // interference / quantum / light / sound / ocean
  const N = 220, g = new THREE.PlaneGeometry(60, 60, N, N); g.rotateX(-Math.PI / 2);
  const m = new THREE.ShaderMaterial({ transparent: true, blending: THREE.AdditiveBlending, depthWrite: false,
    uniforms: { t: { value: 0 }, a: { value: col(ctx.accent) }, b: { value: col(ctx.accent2) }, two: { value: P.sources === 1 ? 0 : 1 } },
    vertexShader: `uniform float t,two;varying float h;void main(){vec3 p=position;float d1=length(p.xz-vec2(-7.,0.)),d2=length(p.xz-vec2(7.,0.));
      h=sin(d1*1.1-t*3.)/(1.+d1*.08)+two*sin(d2*1.1-t*3.)/(1.+d2*.08);p.y+=h*1.4;vec4 mv=modelViewMatrix*vec4(p,1.);
      gl_PointSize=1.6*(40./-mv.z);gl_Position=projectionMatrix*mv;}`,
    fragmentShader: `uniform vec3 a,b;varying float h;void main(){gl_FragColor=vec4(mix(a,b,clamp(h*.5+.5,0.,1.))*(.04+abs(h)*.16),1.);}` });
  ctx.scene.add(new THREE.Points(g, m)); starField(ctx, 1500);
  const rig = cameraRig(ctx, P.camera || 'drift', new THREE.Vector3(0, 16, 34));
  return (t) => { m.uniforms.t.value = t; rig(t); };
};

S.cells = (ctx, P) => { // microbes, cells, viruses, biology
  ctx.scene.background = col(P.bg || '#020a0c');
  const n = P.count || 60, geo = new THREE.SphereGeometry(1, 48, 32);
  const mat = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    uniforms: { c: { value: col(P.color || ctx.accent) } },
    vertexShader: `varying vec3 vN,vV;void main(){vN=normalize(normalMatrix*normal);vec4 mv=modelViewMatrix*instanceMatrix*vec4(position,1.);vV=normalize(-mv.xyz);gl_Position=projectionMatrix*mv;}`,
    fragmentShader: `uniform vec3 c;varying vec3 vN,vV;void main(){float f=pow(1.-abs(dot(vN,vV)),2.5);gl_FragColor=vec4(c*(f*1.4+.06),1.);}` });
  const inst = new THREE.InstancedMesh(geo, mat, n); ctx.scene.add(inst);
  const items = [...Array(n)].map(() => ({ p: new THREE.Vector3((ctx.rand() - .5) * 60, (ctx.rand() - .5) * 34, -ctx.rand() * 50), s: .8 + ctx.rand() * 2.8, ph: ctx.rand() * 6 }));
  const nuclei = new THREE.InstancedMesh(new THREE.SphereGeometry(.35, 24, 16), new THREE.MeshBasicMaterial({ color: col(ctx.accent2) }), n); ctx.scene.add(nuclei);
  const M = new THREE.Matrix4(), Q = new THREE.Quaternion(), V = new THREE.Vector3();
  const rig = cameraRig(ctx, P.camera || 'dolly_in', new THREE.Vector3(0, 0, 30));
  return (t) => { items.forEach((it, i) => { V.set(it.p.x + Math.sin(t * .3 + it.ph) * 1.5, it.p.y + Math.cos(t * .25 + it.ph) * 1.2, it.p.z);
      const sx = it.s * (1 + .06 * Math.sin(t * 1.3 + it.ph)); M.compose(V, Q, new THREE.Vector3(sx, it.s, it.s)); inst.setMatrixAt(i, M);
      M.compose(V, Q, new THREE.Vector3(it.s, it.s, it.s)); nuclei.setMatrixAt(i, M); });
    inst.instanceMatrix.needsUpdate = nuclei.instanceMatrix.needsUpdate = true; rig(t); };
};

S.comparison = (ctx, P) => { // scale comparison: A vs B
  starField(ctx, 3000);
  const ratio = Math.max(1, P.ratio || 4), ra = 2, rb = Math.min(ra * ratio, 60);
  const mk = (r, c) => new THREE.Mesh(new THREE.SphereGeometry(r, 96, 64), new THREE.MeshStandardMaterial({ color: col(c), roughness: .8, emissive: col(c).multiplyScalar(.03) }));
  const A = mk(ra, P.color_a || ctx.accent), B = mk(rb, P.color_b || ctx.accent2);
  A.position.set(-ra - 1, 0, 0); B.position.set(rb + 1, 0, 0); ctx.scene.add(A, B);
  ctx.scene.add(new THREE.AmbientLight(0xffffff, .25)); const l = new THREE.DirectionalLight(0xffffff, 1.6); l.position.set(-1, 1, 2); ctx.scene.add(l);
  ctx.tags.push({ el: ctx.tag(P.label_a || 'A'), obj: A, off: ra }, { el: ctx.tag(P.label_b || 'B'), obj: B, off: rb });
  const fit = Math.max(1, 1.6 / ctx.camera.aspect); // vertical frames need to pull back further
  return (t) => { const k = ease(t / ctx.dur); const span = (ra * 2 + 4 + (rb * 2) * k) * fit;
    ctx.camera.position.set(-ra + rb * k, 0.3 * span / fit, 1.1 * span + 6); ctx.camera.lookAt(-ra + rb * k * .9, 0, 0); };
};

S.timeline = (ctx, P) => {
  nebula(ctx, '#070b18', ctx.accent, .25); starField(ctx, 1500);
  const ev = P.events || [{ label: 'THEN' }, { label: 'NOW' }], gap = 14, L = (ev.length - 1) * gap;
  ctx.scene.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(-8, 0, 0), new THREE.Vector3(L + 8, 0, 0)]), new THREE.LineBasicMaterial({ color: ctx.accent })));
  ev.forEach((e, i) => { const s = glowSprite(ctx.accent, 3); s.position.set(i * gap, 0, 0); ctx.scene.add(s); ctx.tags.push({ el: ctx.tag(e.label), obj: s, off: 0.6 }); });
  return (t) => { const x = L * ease(t / ctx.dur); ctx.camera.position.set(x - 4, 5, 20); ctx.camera.lookAt(x + 2, 0, 0); };
};

S.particles = (ctx, P) => { // abstract backdrop: big_number / chapter / quote / generic
  nebula(ctx, P.color || '#08132a', ctx.accent, 0.45);
  const dust = starField(ctx, 9000, 200, 1.6);
  const g = glowSprite(ctx.accent, 60); g.position.set(0, 0, -80); g.material.opacity = .25; ctx.scene.add(g);
  ctx.camera.position.set(0, 0, 30);
  return (t) => { dust.rotation.y = t * .015; dust.rotation.x = t * .006; ctx.camera.position.z = 30 - t * .8; };
};

S.image = (ctx, P) => { // AI-generated still, animated as 2.5D: slow push + parallax dust
  const tex = ctx.texture; tex.colorSpace = THREE.SRGBColorSpace;
  const asp = tex.image.width / tex.image.height, h = 2 * 20 * Math.tan(THREE.MathUtils.degToRad(ctx.camera.fov / 2));
  let w = h * ctx.camera.aspect, hh = w / asp; if (hh < h) { hh = h; w = h * asp; }
  const plane = new THREE.Mesh(new THREE.PlaneGeometry(w * 1.15, hh * 1.15), new THREE.MeshBasicMaterial({ map: tex, toneMapped: false }));
  plane.position.z = -20; ctx.scene.add(plane);
  const dust = starField(ctx, 600, 12, 2); dust.material.opacity = .5;
  const dir = P.pan || 'in';
  return (t) => { const k = ease(t / ctx.dur);
    plane.scale.setScalar(dir === 'out' ? 1.12 - .12 * k : 1 + .12 * k);
    plane.position.x = dir === 'left' ? 2 - 4 * k : dir === 'right' ? -2 + 4 * k : 0;
    dust.rotation.y = t * .03; ctx.camera.position.set(0, 0, 0); ctx.camera.lookAt(0, 0, -1); };
};

// Scene code written by Claude for one shot (agent/scenegen.py). The code is the body of
// function (THREE, ctx, P, H) and must return update(t). H = the helpers above.
const H = { ease, col, glowSprite, starField, nebula, cameraRig, NOISE, mulberry32 };
let lastError = null;
S.custom = (ctx, P) => {
  const make = new Function('THREE', 'ctx', 'P', 'H', '"use strict";\n' + P.code);
  const upd = make(THREE, ctx, P, H);
  if (typeof upd !== 'function') throw new Error('scene code must return a function update(t)');
  return upd;
};

// ---------- overlay (DOM text, captured with the canvas) ----------
function buildOverlay(ov, root) {
  root.innerHTML = '';
  if (!ov || !ov.text) return () => {};
  const el = document.createElement('div');
  const style = ov.style || 'label';
  if (style === 'chapter') el.innerHTML = `<div class="chapter"><div class="n">${ov.sub || ''}</div><div class="t">${ov.text}</div><div class="bar"></div></div>`;
  else if (style === 'big') el.innerHTML = `<div class="big"><span class="num">${ov.text}</span>${ov.sub ? `<small>${ov.sub}</small>` : ''}</div>`;
  else el.innerHTML = `<div class="label">${ov.text}</div>`;
  root.appendChild(el);
  const at = ov.at ?? 0.3, num = el.querySelector('.num'), bar = el.querySelector('.bar');
  const m = style === 'big' && /^([^\d]*)([\d.,]+)(.*)$/.exec(ov.text);
  return (t) => {
    const k = ease((t - at) / 0.35);
    el.style.opacity = k; el.firstChild.style.transform = (style === 'label' ? `translateX(${(1 - k) * -40}px)` : `translateY(-50%) scale(${0.9 + 0.1 * k})`);
    if (bar) bar.style.width = `${ease((t - at - .2) / .6) * 30}%`;
    if (m && ov.count !== false) {
      const target = parseFloat(m[2].replace(/,/g, '')), dec = (m[2].split('.')[1] || '').length;
      const v = target * ease((t - at) / 1.2);
      num.textContent = m[1] + (m[2].includes(',') ? Math.round(v).toLocaleString('en-US') : v.toFixed(dec)) + m[3];
    }
  };
}

// ---------- driver API ----------
let st = null;
window.setup = async (spec, W, H) => {
  if (st) { st.renderer.dispose(); st.renderer.domElement.remove(); }
  document.documentElement.style.setProperty('--u', `${Math.min(W, H) / 1080}px`);
  document.body.classList.toggle('vertical', H > W);
  if (spec.accent) document.documentElement.style.setProperty('--accent', spec.accent);
  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(1); renderer.setSize(W, H); renderer.toneMapping = THREE.ACESFilmicToneMapping;
  document.body.prepend(renderer.domElement);
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(spec.fov || 45, W / H, 0.1, 3000);
  const ovRoot = document.getElementById('ovc');
  const P = spec.params || {};
  const ctx = { scene, camera, W, H, dur: spec.duration || 6, rand: mulberry32(spec.seed || 1),
    accent: spec.accent || '#3ee0ff', accent2: spec.accent2 || '#ffb13b', tags: [],
    tag: (txt) => { const d = document.createElement('div'); d.className = 'tag'; d.textContent = txt; ovRoot.appendChild(d); return d; } };
  if (spec.type === 'image') ctx.texture = await new THREE.TextureLoader().loadAsync(P.src);
  const overlayUpd = buildOverlay(spec.overlay, ovRoot);
  const build = S[spec.type] || S.particles;
  let upd;
  lastError = null;
  try { upd = build(ctx, P); }
  catch (e) {  // broken generated code: report it, and still render something
    lastError = 'setup: ' + (e && e.stack || e);
    if (spec.strict) throw e;
    while (scene.children.length) scene.remove(scene.children[0]);
    ovRoot.querySelectorAll('.tag').forEach((el) => el.remove()); ctx.tags.length = 0;
    upd = S.particles(ctx, P);
  }
  if (spec.type === 'custom') {
    const inner = upd;
    upd = (t) => { try { inner(t); } catch (e) { lastError = 't=' + t.toFixed(2) + ': ' + (e && e.stack || e); if (spec.strict) throw e; } };
  }
  const composer = new EffectComposer(renderer);
  composer.addPass(new RenderPass(scene, camera));
  composer.addPass(new UnrealBloomPass(new THREE.Vector2(W, H), spec.bloom ?? 0.75, 0.5, 0.55));
  composer.addPass(new OutputPass());
  if (document.fonts) await document.fonts.ready;
  st = { renderer, composer, upd, overlayUpd, ctx };
  return Object.keys(S);
};
const V = new THREE.Vector3();
window.renderAt = (t) => {
  st.upd(t); st.overlayUpd(t);
  st.ctx.camera.updateMatrixWorld();
  for (const g of st.ctx.tags) { g.obj.getWorldPosition(V); V.y += g.off; V.project(st.ctx.camera);
    g.el.style.left = `${(V.x * .5 + .5) * st.ctx.W}px`; g.el.style.top = `${(-V.y * .5 + .5) * st.ctx.H}px`; }
  document.getElementById('grain').style.transform = `translate(${(t * 997 % 50) - 25}px, ${(t * 613 % 50) - 25}px)`;
  st.composer.render();
  return true;
};
window.sceneError = () => lastError;
window.sceneTypes = Object.keys(S);
window.ready = true;
