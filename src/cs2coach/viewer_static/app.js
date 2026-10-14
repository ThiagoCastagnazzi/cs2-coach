// CS2 Coach — visualizador de demo no navegador.
// Regras de movimento: skills-design (Emil Kowalski). Teclado nunca anima; UI < 300 ms.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import * as SkeletonUtils from 'three/addons/utils/SkeletonUtils.js';
import { MeshBVH, acceleratedRaycast } from 'three-mesh-bvh';

const $ = id => document.getElementById(id);
const S = 1 / 100;                                               // 100 u do CS = 1 unidade three
const toV = (x, y, z, o = new THREE.Vector3()) => o.set(x * S, z * S, -y * S);
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
const MISSING = -32768;
const SEV_HEX = { good: '#0ca30c', warning: '#fab219', critical: '#d03b3b' };
const COL_T = new THREE.Color('#e3a53c'), COL_CT = new THREE.Color('#6aa6e8');
const fmtClock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const mk = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const params = new URLSearchParams(location.search);

async function inflate(resp) {
  const ds = resp.body.pipeThrough(new DecompressionStream('deflate'));
  return new Response(ds).arrayBuffer();
}
const setLoading = t => { $('loadingText').textContent = t; };

// ------------------------------------------------------------------ carga
setLoading('Carregando a partida…');
const meta = await (await fetch('/api/meta.json')).json();
setLoading('Carregando os movimentos…');
const frames = new Int16Array(await inflate(await fetch('/api/frames.bin')));
const P = meta.players.length, NF = meta.frames, NFLD = meta.fields.length, STEP = meta.step, T0 = meta.tick0, T1 = meta.tick1;
const FX = Object.fromEntries(meta.fields.map((f, i) => [f, i]));
$('mapName').textContent = meta.map;

// ------------------------------------------------------------------ teclas (CS-24)
const HAS_KEYS = !!meta.has_keys && FX.keys != null;
const KBIT = Object.fromEntries((meta.key_names || []).map((n, i) => [n, 1 << i]));
const keyEls = [...document.querySelectorAll('#keys [data-k]')].map(el => [el, KBIT[el.dataset.k] || 0]);
document.body.classList.toggle('has-keys', HAS_KEYS);
// CS-27: demos que não gravam `buttons` (FACEIT) trazem teclas estimadas pelo movimento; sem nenhuma, avisa
const KEYS_EST = HAS_KEYS && meta.keys_source === 'estimado';
const EST_TIP = 'Esta demo não grava os botões (ex.: FACEIT). As teclas são estimadas pela aceleração do jogador: '
  + 'W/A/S/D acertam ~90% dos ticks; Shift e M1 segurado aparecem menos do que no jogo.';
$('keysEst').hidden = !KEYS_EST; $('keysEst').title = EST_TIP;
document.body.classList.toggle('no-keys', !HAS_KEYS);
let lastKeys = -1, lastKeysPov = -1;
/** Teclas do frame que contém o tick t (OR dos ticks do frame). */
function keysAt(p, t) {
  const f = Math.max(0, Math.min(NF - 1, Math.floor((t - T0) / STEP)));
  const v = frames[(f * P + p) * NFLD + FX.keys];
  return v === MISSING ? 0 : v & 0xffff;
}
function paintKeys(p, t) {
  if (!HAS_KEYS) return;
  const v = keysAt(p, t);
  if (p !== lastKeysPov) { $('keys').setAttribute('aria-label', `Teclas de ${meta.players[p].name}`); lastKeysPov = p; }
  if (v === lastKeys) return;
  lastKeys = v;
  for (const [el, b] of keyEls) el.classList.toggle('on', (v & b) !== 0);
}

// ------------------------------------------------------------------ cena
const stage = $('stage');
const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
stage.prepend(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(74, 1, 0.02, 600);   // ~90° horizontal em 4:3, como o CS
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true; controls.dampingFactor = 0.1; controls.enabled = false;

let mapMesh = null;                                  // malha do mapa (null na nuvem de pontos): colisão da 3ª pessoa
if (meta.has_map_tex) {
  setLoading('Carregando o mapa com texturas…');
  await loadTextured();
} else if (meta.has_map_mesh) {
  setLoading('Montando o mapa…');
  await loadMesh();
} else {
  await loadCloud();
}

async function loadMesh() {
  const buf = await inflate(await fetch('/api/map.bin'));
  const dv = new DataView(buf);
  const hl = dv.getUint32(0, true);
  const h = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, hl)));
  let o = 4 + hl;
  const pos16 = new Int16Array(buf.slice(o, o + h.vertices * 6)); o += h.vertices * 6;
  const col8 = new Uint8Array(buf, o, h.vertices); o += h.vertices;
  const idx = new Uint32Array(buf.slice(o, o + h.triangles * 12));
  const pos = new Float32Array(h.vertices * 3), col = new Float32Array(h.vertices * 3);
  const pal = h.palette.map(c => new THREE.Color(c));
  const zmin = h.bounds.min[2], zr = Math.max(1, h.bounds.max[2] - zmin);
  const c = new THREE.Color();
  for (let i = 0; i < h.vertices; i++) {
    const x = pos16[i * 3], y = pos16[i * 3 + 1], z = pos16[i * 3 + 2];
    pos[i * 3] = x * S; pos[i * 3 + 1] = z * S; pos[i * 3 + 2] = -y * S;
    c.copy(pal[col8[i]] || pal[pal.length - 1]);
    const hv = Math.sin(x * 0.013) * Math.cos(y * 0.011);                 // variação sutil, quebra a cor chapada
    c.offsetHSL(0, 0, hv * 0.018 + ((z - zmin) / zr - 0.5) * 0.04);
    col[i * 3] = c.r; col[i * 3 + 1] = c.g; col[i * 3 + 2] = c.b;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('color', new THREE.BufferAttribute(col, 3));
  g.setIndex(new THREE.BufferAttribute(idx, 1));
  const mesh = new THREE.Mesh(g, new THREE.MeshLambertMaterial({ vertexColors: true, flatShading: true, side: THREE.DoubleSide }));
  scene.add(mesh); mapMesh = mesh;
  daylight();
}

function daylight() {
  scene.background = new THREE.Color('#aebfd2');
  scene.fog = new THREE.Fog('#aebfd2', 40, 140);
  scene.add(new THREE.HemisphereLight('#e9eef7', '#7a6a55', 1.7));
  const sun = new THREE.DirectionalLight('#ffe4bf', 2.4); sun.position.set(-30, 60, 25); scene.add(sun);
  const fill = new THREE.DirectionalLight('#bcd2ff', 0.5); fill.position.set(40, 20, -30); scene.add(fill);
}

// .cs2tex (CS-14): "CS2T" + u32 + header JSON + geometria zlib (int16 xyz, float32 uv, u32 índices,
// ordenada por material) + imagens WebP. Ver maptex.py.
async function loadTextured() {
  const buf = await (await fetch('/api/maptex.bin')).arrayBuffer();
  const hl = new DataView(buf).getUint32(4, true);
  const h = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, hl)));
  const o = 8 + hl, nv = h.vertices, nt = h.triangles;
  const geo = await new Response(new Blob([new Uint8Array(buf, o, h.geometry_length)]).stream()
    .pipeThrough(new DecompressionStream('deflate'))).arrayBuffer();
  const p16 = new Int16Array(geo, 0, nv * 3);
  const uv = new Float32Array(geo.slice(nv * 6, nv * 14));         // slice: o offset pode não ser múltiplo de 4
  const idx = new Uint32Array(geo.slice(nv * 14, nv * 14 + nt * 12));
  const pos = new Float32Array(nv * 3);
  for (let i = 0; i < nv; i++) { pos[i * 3] = p16[i * 3] * S; pos[i * 3 + 1] = p16[i * 3 + 2] * S; pos[i * 3 + 2] = -p16[i * 3 + 1] * S; }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
  g.setIndex(new THREE.BufferAttribute(idx, 1));
  setLoading('Carregando as texturas…');
  const maxAniso = renderer.capabilities.getMaxAnisotropy();
  const textures = await Promise.all(h.images.map(async im => {
    const bmp = await createImageBitmap(new Blob([new Uint8Array(buf, o + im.offset, im.length)], { type: im.mime }));
    const t = new THREE.Texture(bmp);
    t.flipY = false;                                                // UV no padrão glTF (origem em cima)
    t.colorSpace = THREE.SRGBColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.anisotropy = Math.min(8, maxAniso); t.needsUpdate = true;
    return t;
  }));
  const mats = h.materials.map((m, k) => {
    g.addGroup(m.start * 3, m.count * 3, k);
    return new THREE.MeshLambertMaterial({
      map: m.image >= 0 ? textures[m.image] : null, color: new THREE.Color(...m.color),
      flatShading: true, side: THREE.DoubleSide,
      alphaTest: m.alpha === 'MASK' ? m.cutoff : 0, transparent: m.alpha === 'BLEND', depthWrite: m.alpha !== 'BLEND',
    });
  });
  mapMesh = new THREE.Mesh(g, mats); scene.add(mapMesh);
  daylight();
}

async function loadCloud() {
  const cloud = await (await fetch('/api/cloud.json')).json();
  const bin = Uint8Array.from(atob(cloud.data), ch => ch.charCodeAt(0));
  const d = new Int16Array(await new Response(new Blob([bin]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());
  const n = cloud.n, pos = new Float32Array(n * 3), col = new Float32Array(n * 3);
  const lo = new THREE.Color('#17324f'), hi = new THREE.Color('#9cc8ff'), c = new THREE.Color();
  const zmin = cloud.bounds.min[2], zr = Math.max(1, cloud.bounds.max[2] - zmin);
  for (let i = 0; i < n; i++) {
    pos[i * 3] = d[i * 4] * S; pos[i * 3 + 1] = d[i * 4 + 2] * S; pos[i * 3 + 2] = -d[i * 4 + 1] * S;
    c.copy(lo).lerp(hi, (d[i * 4 + 2] - zmin) / zr); col.set([c.r, c.g, c.b], i * 3);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('color', new THREE.BufferAttribute(col, 3));
  scene.add(new THREE.Points(g, new THREE.PointsMaterial({ size: 0.12, vertexColors: true })));
  scene.background = new THREE.Color('#0b0c0f');
  scene.add(new THREE.AmbientLight(0xffffff, 1.2));
}

// ------------------------------------------------------------------ estado dos jogadores
function raw(f, p, k) { return frames[(f * P + p) * NFLD + k]; }
const tmp = { yaw: 0, pitch: 0 };
/** Estado interpolado do jogador p no tick t (fracionário). */
function stateAt(p, t, out) {
  const ff = (t - T0) / STEP;
  let f0 = Math.floor(ff); f0 = Math.max(0, Math.min(NF - 1, f0));
  const f1 = Math.min(NF - 1, f0 + 1), a = Math.max(0, Math.min(1, ff - f0));
  const fl0 = raw(f0, p, FX.flags);
  if (fl0 === MISSING || raw(f0, p, FX.x) === MISSING) { out.present = false; return out; }
  const alive0 = (fl0 & 1) === 1, fl1 = raw(f1, p, FX.flags);
  const ok1 = fl1 !== MISSING && (fl1 & 1) === (fl0 & 1) && raw(f1, p, FX.x) !== MISSING;
  const L = k => ok1 ? raw(f0, p, k) + (raw(f1, p, k) - raw(f0, p, k)) * a : raw(f0, p, k);
  out.present = true; out.alive = alive0; out.ct = ((fl0 >> 1) & 1) === 1; out.duck = ((fl0 >> 2) & 15) / 15;
  out.zoom = (fl0 >> 6) & 3;                             // nível de zoom da luneta (CS-62)
  out.x = L(FX.x); out.y = L(FX.y); out.z = L(FX.z); out.speed = L(FX.speed); out.hp = raw(f0, p, FX.hp);
  let y0 = raw(f0, p, FX.yaw100) / 100, y1 = ok1 ? raw(f1, p, FX.yaw100) / 100 : y0, dy = y1 - y0;
  if (dy > 180) dy -= 360; if (dy < -180) dy += 360;
  out.yaw = (y0 + dy * a) * Math.PI / 180;
  out.pitch = L(FX.pitch100) / 100 * Math.PI / 180;
  out.weapon = raw(f0, p, FX.weapon);
  return out;
}
const eyeOf = (s, o = new THREE.Vector3()) => toV(s.x, s.y, s.z + 64 - 18 * s.duck, o);
const dirOf = (s, o = new THREE.Vector3()) => o.set(Math.cos(s.pitch) * Math.cos(s.yaw), -Math.sin(s.pitch), -Math.cos(s.pitch) * Math.sin(s.yaw));

// ------------------------------------------------------------------ agentes do CS2 (CS-29)
// glTF do Source2Viewer: metros, (x, y, z) = (Y, Z, X) do CS. Na cena: 100 u = 1, então escala 1/(0,0254·100)
// e giro de +90° em Y leva (gx, gy, gz) → (gz, gy, −gx) = (X, Z, −Y), o mesmo `toV` do mapa.
const AGENT_K = 1 / (0.0254 * 100);
let agentSrc = null;
if (meta.agents) {
  setLoading('Carregando os agentes…');
  try {
    const loader = new GLTFLoader();
    const [ct, t] = await Promise.all([loader.loadAsync(meta.agents.ct), loader.loadAsync(meta.agents.t)]);
    agentSrc = { ct, t };
  } catch (e) { console.warn('Agentes indisponíveis, usando cápsulas', e); }
}
// velocidade "natural" de cada clipe (u/s): o passo acompanha a velocidade real do jogador
const CLIP_SPEED = { run: 230, walk: 120, crouch: 75 };
const DIRS = ['n', 'e', 's', 'w'];
const PITCH_BONES = ['spine_2', 'spine_3', 'neck_0'];
function makeAgent(gltf) {
  const root = SkeletonUtils.clone(gltf.scene);
  const mats = [];
  root.traverse(o => {
    if (!o.isMesh) return;
    o.frustumCulled = false;                       // o skinning move os vértices para fora da caixa original
    o.material = o.material.clone(); mats.push(o.material);
  });
  const inner = new THREE.Group(); inner.add(root);
  inner.rotation.y = Math.PI / 2; inner.scale.setScalar(AGENT_K);
  const mixer = new THREE.AnimationMixer(root);
  const actions = {};
  for (const clip of gltf.animations) { const a = mixer.clipAction(clip); a.play(); a.setEffectiveWeight(0); actions[clip.name] = a; }
  const bones = PITCH_BONES.map(n => root.getObjectByName(n)).filter(Boolean);
  return { inner, root, mixer, actions, mats, bones };
}
const _qa = new THREE.Quaternion(), _qp = new THREE.Quaternion(), _ax = new THREE.Vector3();
/** Pesos das animações: parado ↔ andando/correndo/agachado, misturando as 2 direções mais próximas. */
function poseAgent(ag, s, vx, vy, kind, dtAnim) {
  const c = Math.cos(s.yaw), sn = Math.sin(s.yaw);
  const fwd = vx * c + vy * sn, left = -vx * sn + vy * c, sp = Math.hypot(vx, vy);
  const crouch = s.duck > 0.5;
  const move = Math.min(1, sp / 40);
  const w = {};
  w[`${crouch ? 'idle_crouch' : 'idle'}_${kind}`] = 1 - move;
  if (move > 0) {
    // n = frente, s = trás, w = esquerda, e = direita
    const dirW = { n: Math.max(0, fwd), s: Math.max(0, -fwd), w: Math.max(0, left), e: Math.max(0, -left) };
    const tot = dirW.n + dirW.s + dirW.w + dirW.e || 1;
    const run = crouch ? 0 : Math.min(1, Math.max(0, (sp - 120) / 90));
    for (const d of DIRS) {
      const dw = move * dirW[d] / tot;
      if (crouch) w[`crouch_${d}_${kind}`] = dw;
      else { w[`walk_${d}_${kind}`] = dw * (1 - run); w[`run_${d}_${kind}`] = dw * run; }
    }
    const nominal = crouch ? CLIP_SPEED.crouch : CLIP_SPEED.walk + (CLIP_SPEED.run - CLIP_SPEED.walk) * run;
    ag.mixer.timeScale = Math.max(0.4, Math.min(1.6, sp / nominal));
  } else ag.mixer.timeScale = 1;
  for (const [name, a] of Object.entries(ag.actions)) a.setEffectiveWeight(w[name] || 0);
  // O mixer só regrava um osso quando o valor do clipe muda. Parado ou pausado ele não regrava a coluna, e a mira
  // somada no frame anterior ganhava mais uma volta a cada frame (o tronco girava sem parar, CS-42). Por isso a
  // coluna volta à pose do clipe antes do mixer, e a mira é aplicada sempre sobre ela.
  for (const b of ag.bones) if (b.userData.clipPose) b.quaternion.copy(b.userData.clipPose);
  ag.mixer.update(dtAnim);
  for (const b of ag.bones) (b.userData.clipPose ||= new THREE.Quaternion()).copy(b.quaternion);
  // mira para cima/baixo: dobra a coluna e o pescoço em torno do eixo "direita" do jogador
  if (ag.bones.length) {
    ag.root.updateMatrixWorld(true);
    const share = -s.pitch / ag.bones.length;          // pitch do CS: positivo = olhando para baixo
    for (const b of ag.bones) {
      b.parent.getWorldQuaternion(_qp).invert();
      _ax.set(Math.sin(s.yaw), 0, Math.cos(s.yaw)).applyQuaternion(_qp);   // eixo "direita" do jogador na cena (frente × cima)
      b.quaternion.premultiply(_qa.setFromAxisAngle(_ax.normalize(), share));
    }
  }
}

// ------------------------------------------------------------------ arma na mão (CS-30)
// Cena própria desenhada por cima da visão do jogador (não atravessa paredes). Espaço das animações de 1ª pessoa:
// metros, olho na origem, frente +Z, cima +Y. A câmera olha para −Z, então os braços giram 180° em Y.
// A arma é presa nos ossos `<esq>__*` dos braços e, a cada frame, o esqueleto dela é posto de forma que o osso
// `weapon` da arma coincida com o osso `wpn` dos braços, que o clipe anima (CS-43): é o attachment `weapon` do agente,
// o mesmo da 3ª pessoa. Assim a arma acompanha tiro, saque e recarga como no jogo, e não fica presa à mão.
const VM = meta.viewmodels;
const vmScene = new THREE.Scene();
// Posição da arma = viewmodel_presetpos do CS2 (CS-58): viewmodel_fov (horizontal em 4:3, como o fov) e os offsets
// x (direita), y (frente), z (cima) em unidades do jogo. O FOV e o holder vêm de applySetting('vmpos').
const VM_PRESETS = { 1: [60, 1, 1, -1], 2: [54, 0, 0, -1.5], 3: [68, 2.5, 0, -1.5] };   // Desktop, Couch, Classic
const vmCam = new THREE.PerspectiveCamera(54, 1, 0.01, 10);
const vmOffset = new THREE.Vector3();
vmScene.add(new THREE.HemisphereLight('#eef2f8', '#6d5f4c', 1.8));
{ const sun = new THREE.DirectionalLight('#ffe4bf', 2.2); sun.position.set(-1, 2, 1.5); vmScene.add(sun); }
const vmLoader = new GLTFLoader(), vmCache = {};
const loadVM = url => (vmCache[url] ||= vmLoader.loadAsync(url));
const _m1 = new THREE.Matrix4(), _m2 = new THREE.Matrix4();
let vm = null, vmKey = '', vmLoading = '';
async function buildViewmodel(team, wname) {
  const tv = VM[team], wd = tv.weapons[wname];
  const [arms, anims, wpn] = await Promise.all([loadVM(tv.arms), loadVM(wd.anims), loadVM(wd.mesh)]);
  const root = SkeletonUtils.clone(arms.scene);
  const holder = new THREE.Group(); holder.rotation.y = Math.PI; holder.position.copy(vmOffset); holder.add(root); vmScene.add(holder);
  // malha da arma presa nos ossos dos braços com o mesmo nome (os que faltarem continuam os da própria arma)
  const w = SkeletonUtils.clone(wpn.scene); w.updateMatrixWorld(true);
  const skel = wd.skeleton;
  const meshes = [];
  w.traverse(o => { if (o.isMesh) meshes.push(o); });
  for (const o of meshes) {
    o.frustumCulled = false;
    if (o.isSkinnedMesh && skel) {
      const bones = o.skeleton.bones.map(b => root.getObjectByName(b.name) || b);
      o.bindMode = THREE.DetachedBindMode;
      o.bind(new THREE.Skeleton(bones, o.skeleton.boneInverses), new THREE.Matrix4());
      o.removeFromParent(); vmScene.add(o); o.position.set(0, 0, 0); o.quaternion.identity(); o.scale.set(1, 1, 1);
    }
  }
  if (!skel) { holder.add(w); }                    // sem esqueleto conhecido: arma solta na origem (raro)
  root.traverse(o => { if (o.isMesh) o.frustumCulled = false; });
  const mixer = new THREE.AnimationMixer(root);
  const acts = {};
  for (const [kind, name] of Object.entries(wd.clips)) {
    const clip = anims.animations.find(c => c.name === name);
    if (!clip) continue;
    const a = mixer.clipAction(clip);
    if (kind !== 'idle') { a.setLoop(THREE.LoopOnce, 1); a.clampWhenFinished = false; }
    acts[kind] = a;
  }
  acts.idle?.play();
  mixer.addEventListener('finished', () => { acts.idle?.setEffectiveWeight(1); });
  const wbone = skel && root.getObjectByName(`${skel}__weapon`);
  return { team, wname, holder, root, meshes, mixer, acts, wpn: root.getObjectByName('wpn'), wbone };
}
function disposeViewmodel(v) { if (!v) return; vmScene.remove(v.holder); for (const o of v.meshes) o.removeFromParent(); }
function vmPlay(kind) {
  if (!vm || !vm.acts[kind]) return;
  for (const k of ['shoot', 'reload', 'draw']) if (k !== kind) vm.acts[k]?.stop();
  vm.acts.idle?.setEffectiveWeight(0);
  vm.acts[kind].reset().setEffectiveWeight(1).play();
}
/** Escolhe/atualiza a arma da visão: carrega sob demanda, saca na troca, atira e recarrega junto com a demo. */
let vmLastTick = 0, vmLastKeys = 0;
function updateViewmodel(s, dtAnim) {
  const team = s.ct ? 'ct' : 't';
  const wname = s.weapon >= 0 ? meta.weapons[s.weapon] : '';
  const key = `${team}|${wname}`;
  const ok = VM && VM[team] && VM[team].weapons[wname];
  if (key !== vmKey) {
    vmKey = key;
    disposeViewmodel(vm); vm = null;
    if (ok && vmLoading !== key) {
      vmLoading = key;
      buildViewmodel(team, wname).then(v => {
        if (vmKey !== key) { disposeViewmodel(v); return; }
        vm = v;
        if (playing) vmPlay('draw');                  // pausado/pulando na linha do tempo: já entra pronta (idle)
      }).catch(e => console.warn('Arma na mão indisponível', wname, e)).finally(() => { if (vmLoading === key) vmLoading = ''; });
    }
  }
  if (!vm) return;
  // tiros e recarga do jogador da câmera entre o frame anterior e este (só andando para frente)
  if (tick > vmLastTick && tick - vmLastTick < 64) {
    let i = upperBound(shotTicks, vmLastTick);
    while (i < shotTicks.length && shotTicks[i] <= tick) { if (meta.shots[i][1] === pov) { vmPlay('shoot'); break; } i++; }
    if (HAS_KEYS) {
      const k = keysAt(pov, tick);
      if ((k & KBIT.RELOAD) && !(vmLastKeys & KBIT.RELOAD)) vmPlay('reload');
      vmLastKeys = k;
    }
  }
  vmLastTick = tick;
  vm.mixer.update(dtAnim);
  if (vm.wbone && vm.wpn) {                       // raiz do esqueleto da arma = wpn · local(weapon)⁻¹
    vm.holder.updateMatrixWorld(true);
    const skelRoot = vm.wbone.parent;
    _m1.copy(vm.wpn.matrixWorld).multiply(_m2.copy(vm.wbone.matrix).invert());
    _m1.premultiply(_m2.copy(skelRoot.parent.matrixWorld).invert());
    _m1.decompose(skelRoot.position, skelRoot.quaternion, skelRoot.scale);
    skelRoot.updateMatrixWorld(true);
  }
}

// malhas dos jogadores
const capsule = new THREE.CapsuleGeometry(0.16, 0.42, 4, 12);
const nose = new THREE.BoxGeometry(0.22, 0.05, 0.05); nose.translate(0.16, 0, 0);
const players = meta.players.map((pl, i) => {
  const mat = new THREE.MeshLambertMaterial({ color: '#ffffff', emissive: '#000000' });
  const body = new THREE.Mesh(capsule, mat);
  const n = new THREE.Mesh(nose, new THREE.MeshBasicMaterial({ color: '#111' }));
  const grp = new THREE.Group(); grp.add(body); body.position.y = 0.36; n.position.y = 0.58; grp.add(n);
  scene.add(grp);
  const lbl = mk('div', 'lbl'); lbl.append(mk('span', null, pl.name), mk('span', 'hp'));
  $('labels').append(lbl);
  let agents = null;
  if (agentSrc) {                                    // um clone de cada time: o lado troca no intervalo
    agents = { ct: makeAgent(agentSrc.ct), t: makeAgent(agentSrc.t) };
    grp.add(agents.ct.inner, agents.t.inner);
    body.visible = n.visible = false;
  }
  return { i, grp, body, nose: n, mat, lbl, focus: pl.focus, s: {}, prev: {}, agents };
});

// traçantes dos tiros (CS-61): uma faixa por tiro com largura fixa na tela (linha do WebGL tem sempre 1 px), núcleo claro
// e brilho em volta, mais forte perto do impacto. Com profundidade (CS-60): termina na parede ou em quem levou o tiro.
const MAX_TR = 64, TR_LIFE = 16, TR_WIDTH = 7;          // TR_LIFE em ticks (~250 ms em 1×); largura em px CSS
const trGeo = new THREE.InstancedBufferGeometry();
trGeo.setAttribute('position', new THREE.Float32BufferAttribute(new Float32Array(12), 3));
trGeo.setAttribute('aCorner', new THREE.Float32BufferAttribute([0, -1, 0, 1, 1, -1, 1, 1], 2));
trGeo.setIndex([0, 2, 1, 2, 3, 1]);
const trA = new THREE.InstancedBufferAttribute(new Float32Array(MAX_TR * 3), 3), trB = new THREE.InstancedBufferAttribute(new Float32Array(MAX_TR * 3), 3);
const trC = new THREE.InstancedBufferAttribute(new Float32Array(MAX_TR * 4), 4);
for (const a of [trA, trB, trC]) a.setUsage(THREE.DynamicDrawUsage);
trGeo.setAttribute('aStart', trA); trGeo.setAttribute('aEnd', trB); trGeo.setAttribute('aColor', trC);
trGeo.instanceCount = 0;
const trUni = { uRes: { value: new THREE.Vector2(1, 1) }, uWidth: { value: TR_WIDTH }, uPR: { value: 1 } };
const tracers = new THREE.Mesh(trGeo, new THREE.ShaderMaterial({
  uniforms: trUni, transparent: true, depthWrite: false,
  vertexShader: `
    attribute vec3 aStart; attribute vec3 aEnd; attribute vec4 aColor; attribute vec2 aCorner;
    uniform vec2 uRes; uniform float uWidth;
    varying vec4 vColor; varying float vSide; varying float vAlong;
    void main() {
      vec4 a = modelViewMatrix * vec4(aStart, 1.0), b = modelViewMatrix * vec4(aEnd, 1.0);
      const float NZ = -0.02;                              // recorta no plano near (traçante saindo da própria câmera)
      if (a.z > NZ && b.z > NZ) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
      if (a.z > NZ) a = mix(a, b, (a.z - NZ) / (a.z - b.z));
      if (b.z > NZ) b = mix(b, a, (b.z - NZ) / (b.z - a.z));
      vec4 ca = projectionMatrix * a, cb = projectionMatrix * b;
      vec2 sa = ca.xy / ca.w * uRes, sb = cb.xy / cb.w * uRes;
      vec2 d = sb - sa; d = length(d) < 1e-4 ? vec2(1.0, 0.0) : normalize(d);
      vec4 c = aCorner.x < 0.5 ? ca : cb;
      c.xy += vec2(-d.y, d.x) * aCorner.y * uWidth / uRes * c.w;
      gl_Position = c;
      vColor = aColor; vSide = aCorner.y; vAlong = aCorner.x;
    }`,
  fragmentShader: `
    varying vec4 vColor; varying float vSide; varying float vAlong;
    void main() {
      float s = abs(vSide);
      float core = 1.0 - smoothstep(0.22, 0.42, s);
      float glow = (1.0 - smoothstep(0.42, 1.0, s)) * 0.5;
      float a = max(core, glow) * vColor.a * mix(0.3, 1.0, vAlong);
      gl_FragColor = vec4(mix(vColor.rgb, vec3(1.0), core * 0.55), a);
    }`,
}));
tracers.renderOrder = 5; tracers.frustumCulled = false; scene.add(tracers);
// onde o tiro pegou (CS-61): ponto na parede, "X" no corpo, "X" com anel na cabeça; tamanho fixo na tela
const MAX_IMP = 384, IMP_WALL = 128, IMP_HIT = 96, IMP_MINE = 256;   // vida em ticks: parede 2 s, acerto 1,5 s, seu tiro na parede 4 s
const impGeo = new THREE.BufferGeometry();
const impP = new THREE.BufferAttribute(new Float32Array(MAX_IMP * 3), 3), impC = new THREE.BufferAttribute(new Float32Array(MAX_IMP * 4), 4);
const impK = new THREE.BufferAttribute(new Float32Array(MAX_IMP * 2), 2);   // tipo (1 parede, 2 corpo, 3 cabeça), tamanho px
for (const a of [impP, impC, impK]) a.setUsage(THREE.DynamicDrawUsage);
impGeo.setAttribute('position', impP); impGeo.setAttribute('aColor', impC); impGeo.setAttribute('aKind', impK);
impGeo.setDrawRange(0, 0);
const impacts = new THREE.Points(impGeo, new THREE.ShaderMaterial({
  uniforms: trUni, transparent: true, depthWrite: false,
  vertexShader: `
    attribute vec4 aColor; attribute vec2 aKind; uniform float uPR;
    varying vec4 vColor; varying float vKind;
    void main() {
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      gl_PointSize = aKind.y * uPR; vColor = aColor; vKind = aKind.x;
    }`,
  fragmentShader: `
    varying vec4 vColor; varying float vKind;
    void main() {
      vec2 p = gl_PointCoord * 2.0 - 1.0; float r = length(p), a = 0.0; vec3 col = vColor.rgb;
      if (vKind < 1.5 || vKind > 3.5) {                    // parede: ponto (claro; vermelho = seu tiro) com contorno escuro
        a = 1.0 - smoothstep(0.62, 0.8, r);
        col = mix(vec3(0.05), col, 1.0 - smoothstep(0.36, 0.5, r));
      } else {                                             // acerto: X (e anel na cabeça), com contorno escuro
        float x = abs(abs(p.x) - abs(p.y)) * 0.7071, arm = step(0.28, r) * (1.0 - step(0.9, r));
        float inner = (1.0 - smoothstep(0.1, 0.16, x)) * arm, outer = (1.0 - smoothstep(0.17, 0.24, x)) * arm;
        if (vKind > 2.5) { float ring = abs(r - 0.92); inner = max(inner, 1.0 - smoothstep(0.04, 0.08, ring)); outer = max(outer, 1.0 - smoothstep(0.08, 0.12, ring)); }
        a = outer; col = mix(vec3(0.05), col, inner);
      }
      if (a < 0.01) discard;
      gl_FragColor = vec4(col, a * vColor.a);
    }`,
}));
impacts.renderOrder = 6; impacts.frustumCulled = false; scene.add(impacts);
meta.shots.sort((a, b) => a[0] - b[0]);
const shotTicks = meta.shots.map(s => s[0]);

// ------------------------------------------------------------------ granadas (CS-13)
// Tudo aqui é função do tick (não da hora do relógio): pausar/voltar mostra o estado exato
// daquele instante, e o teclado continua sem animação.
const NADE_HEX = { smoke: '#e9eef6', flash: '#fff3b0', he: '#ef5a3c', molotov: '#ff8a2a', decoy: '#a7a59c' };
const LINGER = 96;                                   // a trajetória fica 1,5 s depois de pousar e some
const nadeGroup = new THREE.Group(), fxGroup = new THREE.Group();
scene.add(nadeGroup, fxGroup);
let showNades = true;
// Trajetória = tubo fino (raio 3 u, 6 lados). Linha de 1 px some contra a areia; um tubo tem espessura real
// e, como os índices vão em ordem de segmento, setDrawRange(0, k·6·RS) desenha só até o ponto k.
const TUBE_R = 0.03, RS = 6;
function tubeGeometry(pos, n) {
  const vtx = new Float32Array(Math.max(1, n) * RS * 3), idx = [];
  const p = new THREE.Vector3(), t = new THREE.Vector3(), N = new THREE.Vector3(), B = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0);
  for (let i = 0; i < n; i++) {
    const a = Math.max(0, i - 1), b = Math.min(n - 1, i + 1);
    t.set(pos[b * 3] - pos[a * 3], pos[b * 3 + 1] - pos[a * 3 + 1], pos[b * 3 + 2] - pos[a * 3 + 2]).normalize();
    N.crossVectors(up, t); if (N.lengthSq() < 1e-6) N.set(1, 0, 0); N.normalize(); B.crossVectors(t, N);
    p.set(pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]);
    for (let j = 0; j < RS; j++) {
      const ang = j / RS * Math.PI * 2, c = Math.cos(ang) * TUBE_R, s = Math.sin(ang) * TUBE_R;
      vtx.set([p.x + N.x * c + B.x * s, p.y + N.y * c + B.y * s, p.z + N.z * c + B.z * s], (i * RS + j) * 3);
    }
  }
  for (let i = 0; i < n - 1; i++) for (let j = 0; j < RS; j++) {
    const a = i * RS + j, b = i * RS + (j + 1) % RS, c = a + RS, d = b + RS;
    idx.push(a, c, b, b, c, d);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(vtx, 3)); g.setIndex(idx);
  return g;
}
const nades = (meta.grenades || []).map(g => {
  const n = g.path.length / 3, pos = new Float32Array(n * 3), v = new THREE.Vector3();
  for (let k = 0; k < n; k++) { toV(g.path[k * 3], g.path[k * 3 + 1], g.path[k * 3 + 2], v); pos[k * 3] = v.x; pos[k * 3 + 1] = v.y; pos[k * 3 + 2] = v.z; }
  const mat = new THREE.MeshBasicMaterial({ color: NADE_HEX[g.type] || '#ffffff', transparent: true, opacity: 0.9, side: THREE.DoubleSide });
  const line = new THREE.Mesh(tubeGeometry(pos, n), mat); line.visible = false; line.frustumCulled = false; nadeGroup.add(line);
  // na visão de quem jogou, o começo do tubo sai do olho e cobre a tela: pula os primeiros 80 u
  let skip = 0; while (skip < n - 1 && Math.hypot(pos[skip * 3] - pos[0], pos[skip * 3 + 1] - pos[1], pos[skip * 3 + 2] - pos[2]) < 0.8) skip++;
  return { ...g, n, pos, line, mat, skip };
});
// projéteis em voo: um InstancedMesh (um draw call)
const MAX_BALLS = 32;
const balls = new THREE.InstancedMesh(new THREE.SphereGeometry(0.06, 10, 8), new THREE.MeshBasicMaterial(), MAX_BALLS);
balls.instanceMatrix.setUsage(THREE.DynamicDrawUsage); balls.frustumCulled = false; nadeGroup.add(balls);
for (let i = 0; i < MAX_BALLS; i++) balls.setColorAt(i, new THREE.Color('#ffffff'));   // cria instanceColor antes do 1º render
balls.count = 0;
const ballCol = Object.fromEntries(Object.entries(NADE_HEX).map(([k, c]) => [k, new THREE.Color(c)]));
// efeitos: smoke = nuvem quase opaca (raio ~144 u), fogo = disco laranja, flash/HE = estouro curto
// nuvem low-poly (combina com o mapa em flatShading): 8 "bolas" de icosaedro juntas numa geometria só.
// Raio externo 1,1 e topo em +1,1; com a escala (1,3 · 1,2) fica ~144 u de raio e ~130 u de altura.
function cloudGeometry() {
  const puffs = [[0, 0.1, 0, 0.75], [0, 0.55, 0, 0.55]];
  for (let k = 0; k < 6; k++) { const a = k / 6 * Math.PI * 2 + 0.3; puffs.push([Math.cos(a) * 0.55, k % 2 ? 0.25 : -0.1, Math.sin(a) * 0.55, 0.55]); }
  const pos = [], nor = [];
  for (const [x, y, z, r] of puffs) {
    const g = new THREE.IcosahedronGeometry(r, 1);   // não indexada: dá para concatenar direto
    g.translate(x, y, z); pos.push(...g.attributes.position.array); nor.push(...g.attributes.normal.array); g.dispose();
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  return g;
}
const NFX = {
  smoke: { geo: cloudGeometry(), r: 1.3, h: 1.2, grow: 64, fade: 128 },
  fire: { geo: new THREE.CircleGeometry(1, 40).rotateX(-Math.PI / 2), r: 1.25, grow: 40, fade: 32 },
  flash: { geo: new THREE.SphereGeometry(1, 20, 14), r: 0.8, life: 20 },
  he: { geo: new THREE.SphereGeometry(1, 20, 14), r: 1.5, life: 24 },
};
const effects = (meta.effects || []).filter(e => NFX[e.type]).map(e => {
  const f = NFX[e.type];
  const mat = e.type === 'smoke'
    ? new THREE.MeshLambertMaterial({ color: '#c3c8d0', emissive: '#4a4e55', flatShading: true, transparent: true, side: THREE.DoubleSide })
    : new THREE.MeshBasicMaterial({ color: e.type === 'fire' ? '#ff7a1a' : e.type === 'flash' ? '#ffffff' : '#ff6a3d',
        transparent: true, depthWrite: false, side: THREE.DoubleSide, polygonOffset: e.type === 'fire', polygonOffsetFactor: -2 });
  const mesh = new THREE.Mesh(f.geo, mat); mesh.visible = false;
  // smoke: centro um pouco acima do chão (a nuvem sobe ~130 u); fogo: rente ao chão
  toV(e.x, e.y, e.z + (e.type === 'smoke' ? 20 : e.type === 'fire' ? 3 : 20), mesh.position);
  mesh.renderOrder = e.type === 'smoke' ? 2 : 1;
  fxGroup.add(mesh);
  return { ...e, f, mesh, mat, t1: e.type === 'flash' || e.type === 'he' ? e.t0 + f.life : e.t1 };
});
const easeOut = k => 1 - Math.pow(1 - k, 3);
const _m4 = new THREE.Matrix4(), _q = new THREE.Quaternion(), _s3 = new THREE.Vector3(), _p3 = new THREE.Vector3();
function updateNades(t) {
  nadeGroup.visible = fxGroup.visible = showNades;
  if (!showNades) return;
  let nb = 0;
  for (const g of nades) {
    const on = t >= g.t0 && t <= g.t1 + LINGER;
    g.line.visible = on;
    if (!on) continue;
    // ponto k está no tick t0 + k*STEP (o último fica exatamente em t1)
    const ff = Math.min(g.n - 1, (Math.min(t, g.t1) - g.t0) / STEP), k = Math.floor(ff);
    const own = cam === 'pov' && g.p === pov, from = own ? g.skip : 0;
    g.line.geometry.setDrawRange(from * 6 * RS, Math.max(0, Math.min(g.n - 1, k) - from) * 6 * RS);
    g.mat.opacity = t <= g.t1 ? 0.9 : 0.9 * (1 - (t - g.t1) / LINGER);
    if (t <= g.t1 && nb < MAX_BALLS && !(own && k < g.skip)) {
      const a = Math.min(1, ff - k), k1 = Math.min(g.n - 1, k + 1), P = g.pos;
      _p3.set(P[k * 3] + (P[k1 * 3] - P[k * 3]) * a, P[k * 3 + 1] + (P[k1 * 3 + 1] - P[k * 3 + 1]) * a, P[k * 3 + 2] + (P[k1 * 3 + 2] - P[k * 3 + 2]) * a);
      balls.setMatrixAt(nb, _m4.compose(_p3, _q, _s3.set(1, 1, 1)));
      balls.setColorAt(nb, ballCol[g.type] || ballCol.decoy); nb++;
    }
  }
  balls.count = nb; balls.instanceMatrix.needsUpdate = true; if (balls.instanceColor) balls.instanceColor.needsUpdate = true;
  for (const e of effects) {
    const on = t >= e.t0 && t <= e.t1;
    e.mesh.visible = on;
    if (!on) continue;
    const age = t - e.t0, left = e.t1 - t, f = e.f;
    if (f.life) {                                        // flash / HE: estoura e some
      const k = age / f.life, r = f.r * (0.25 + 0.75 * easeOut(k));
      e.mesh.scale.setScalar(r); e.mat.opacity = 0.85 * (1 - k);
    } else {
      const g = REDUCED ? 1 : 0.35 + 0.65 * easeOut(Math.min(1, age / f.grow));
      const fade = Math.min(1, left / f.fade);
      if (e.type === 'smoke') { e.mesh.scale.set(f.r * g, f.h * g, f.r * g); e.mat.opacity = 0.93 * fade; e.mat.depthWrite = fade > 0.9; }
      else { e.mesh.scale.setScalar(f.r * g); e.mat.opacity = (0.68 + (REDUCED ? 0 : 0.1 * Math.sin(t * 0.7))) * fade; }
    }
  }
}

// ------------------------------------------------------------------ estado da UI
const focusIdx = meta.focus.length ? meta.focus[0] : 0;
let lastAnimTick = 0, vmOn = false;
let tick = T0, playing = false, rate = 1, cam = 'pov', pov = focusIdx, xray = false, lastNow = 0;
let playerReady = false;   // CS-54: só refaz painel/linha do tempo depois que tudo foi montado
const CAMS = ['pov', 'third', 'duel', 'free', 'fly', 'top', 'map'];
let activeMistake = null, mistakeReached = false;
const mistakes = meta.mistakes;
const rounds = meta.rounds;

const startTick = +(params.get('tick') || 0) || (rounds.length ? rounds[0].start : T0);
tick = Math.max(T0, Math.min(T1, startTick));
if (params.get('player')) { const k = meta.players.findIndex(p => p.key === params.get('player')); if (k >= 0) pov = k; }
if (CAMS.includes(params.get('cam'))) cam = params.get('cam');

// seletor de jogador
meta.players.forEach((pl, i) => {
  const o = mk('option', null, (pl.focus ? '★ ' : '') + pl.name); o.value = i; $('povSel').append(o);
});
$('povSel').value = pov;
$('povSel').addEventListener('change', e => setPov(+e.target.value));
/** Troca o jogador da câmera (sem animação: vem de clique na lista, seletor ou tecla). */
function setPov(i) {
  if (i == null || i < 0 || i >= P) return;
  const changed = i !== pov;
  pov = i; $('povSel').value = i;
  if (cam !== 'pov') frameCamera(false);
  paintRoster(true);
  if (changed && playerReady) refreshPlayer();          // painel e linha do tempo seguem quem você vê (CS-54)
}

// ------------------------------------------------------------------ lista de jogadores (CS-33)
// 1–5 = TR, 6–0 = CT (como o espectador do CS2), na ordem do placar; o lado vem do tick atual.
const killsSorted = [...meta.kills].sort((a, b) => a.t - b.t);
const rosterRows = meta.players.map((pl, i) => {
  const b = mk('button', 'rrow press' + (pl.focus ? ' focus' : '')); b.type = 'button';
  const kb = mk('kbd'), nm = mk('span', 'nm', pl.name), wp = mk('span', 'wp'), hp = mk('span', 'hp num'), kd = mk('span', 'kd num'), bar = mk('i', 'hpbar');
  nm.title = pl.name;
  b.append(kb, nm, wp, kd, hp, bar);
  b.addEventListener('click', () => setPov(i));
  return { i, b, kb, wp, hp, kd, bar, last: '' };
});
let slots = [], slotKey = '';                       // slots[k] = índice do jogador na tecla k (0 = tecla 1)
function paintRoster(force = false) {
  const T = [], CT = [];
  for (const pl of players) { const s = pl.s; if (s.present) (s.ct ? CT : T).push(pl.i); }
  const key = T.join(',') + '|' + CT.join(',');
  if (key !== slotKey) {
    slotKey = key;
    slots = [...T.slice(0, 5), ...Array(Math.max(0, 5 - T.length)).fill(-1), ...CT.slice(0, 5)];
    $('rgT').replaceChildren($('rgT').firstElementChild, ...T.map(i => rosterRows[i].b));
    $('rgCT').replaceChildren($('rgCT').firstElementChild, ...CT.map(i => rosterRows[i].b));
    for (const r of rosterRows) { const k = slots.indexOf(r.i); r.kb.textContent = k < 0 ? '' : String((k + 1) % 10); }
    force = true;
  }
  const kills = new Int16Array(P), deaths = new Int16Array(P);
  for (const k of killsSorted) { if (k.t > tick) break; if (k.a >= 0 && k.a !== k.v) kills[k.a]++; if (k.v >= 0) deaths[k.v]++; }
  let aT = 0, aCT = 0;
  for (const r of rosterRows) {
    const s = players[r.i].s;
    if (!s.present) continue;
    const alive = s.alive && s.hp > 0;
    if (alive) s.ct ? aCT++ : aT++;
    const w = alive && s.weapon >= 0 ? meta.weapons[s.weapon] : '';
    const sig = `${s.ct}|${alive}|${s.hp}|${w}|${kills[r.i]}|${deaths[r.i]}|${r.i === pov}`;
    if (sig === r.last && !force) continue;
    r.last = sig;
    r.b.className = 'rrow press ' + (s.ct ? 'ct' : 't') + (alive ? '' : ' dead') + (players[r.i].focus ? ' focus' : '');
    r.b.setAttribute('aria-current', r.i === pov);
    r.wp.textContent = w;
    r.hp.textContent = alive ? String(s.hp) : 'morto';
    r.kd.textContent = `${kills[r.i]}/${deaths[r.i]}`; r.kd.title = `${kills[r.i]} abates, ${deaths[r.i]} mortes`;
    if (r.i === pov) $('hudKD').textContent = r.kd.textContent;
    r.bar.style.transform = `scaleX(${Math.max(0, Math.min(1, s.hp / 100))})`;
    r.b.setAttribute('aria-label', `${meta.players[r.i].name}, ${alive ? s.hp + ' de vida' : 'morto'}${w ? ', ' + w : ''}`);
  }
  $('rcT').textContent = `${aT} vivos`; $('rcCT').textContent = `${aCT} vivos`;
  paintPips('pipsT', T.length, aT); paintPips('pipsCT', CT.length, aCT);
}
// placar (CS-59): um tracinho por jogador do lado, apagado = morto
const pipKeys = {};
function paintPips(id, n, alive) {
  const k = `${n}/${alive}`; if (pipKeys[id] === k) return; pipKeys[id] = k;
  $(id).replaceChildren(...Array.from({ length: n }, (_, j) => mk('i', j < alive ? null : 'dead')));
  $(id).parentElement.title = `${id === 'pipsT' ? 'TR' : 'CT'}: ${alive} de ${n} vivos`;
}
/** Q/R: anterior/próximo jogador vivo na ordem das teclas. */
function cyclePov(dir) {
  const order = slots.filter(i => i >= 0);
  if (!order.length) return;
  let k = order.indexOf(pov);
  for (let n = 0; n < order.length; n++) {
    k = (k + dir + order.length) % order.length;
    const s = players[order[k]].s;
    if (s.present && s.alive) return setPov(order[k]);
  }
}
let rosterOn = !matchMedia('(max-width: 760px)').matches;
function setRoster(v) { rosterOn = v; document.body.classList.toggle('roster-off', !v); document.body.classList.toggle('roster-on', v); }
setRoster(rosterOn);

// ------------------------------------------------------------------ configurações (CS-34)
// Salvas no navegador. localStorage pode faltar (aba anônima, bloqueado): aí vale só nesta sessão.
const PHONE = matchMedia('(max-width: 760px)').matches;
const SETTINGS_KEY = 'cs2coach.settings.v1';
const SET_DEFAULTS = { labels: true, tracers: true, keys: true, speedo: true, crosshair: true, roster: !PHONE, radar: !PHONE, fov: 90, follow: 'killer', vmpos: '2' };
const SET_ITEMS = [
  ['roster', 'Lista de jogadores', 'L'],
  ['radar', 'Radar (minimapa)', 'M'],
  ['labels', 'Nomes sobre os jogadores'],
  ['tracers', 'Traçantes dos tiros'],
  ['keys', 'Teclas pressionadas'],
  ['speedo', 'Medidor de velocidade'],
  ['crosshair', 'Mira na visão do jogador'],
];
let settings = { ...SET_DEFAULTS };
try { Object.assign(settings, JSON.parse(localStorage.getItem(SETTINGS_KEY) || '{}')); } catch { /* sem storage */ }
function saveSettings() { try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings)); } catch { /* sem storage */ } }
const swEls = {};
for (const [key, label, hint] of SET_ITEMS) {
  const b = mk('button', 'sw press'); b.type = 'button'; b.setAttribute('role', 'switch');
  const tx = mk('span', null, label); if (hint) tx.append(mk('small', null, `Atalho: ${hint}`));
  b.append(tx, mk('span', 'tr2'));
  b.addEventListener('click', () => setSetting(key, !settings[key]));
  $('setList').append(b); swEls[key] = b;
}
/** FOV do CS2 é horizontal em 4:3 (90°); o three usa o vertical. */
const vfovOf = h => 2 * Math.atan(Math.tan(h * Math.PI / 360) * 3 / 4) * 180 / Math.PI;
function applySetting(key) {
  const v = settings[key];
  if (swEls[key]) swEls[key].setAttribute('aria-checked', !!v);
  if (key === 'roster') setRoster(!!v);
  else if (key === 'labels') document.body.classList.toggle('labels-off', !v);
  else if (key === 'radar') { document.body.classList.toggle('radar-on', !!v); if (v) buildRadarBg(); }
  else if (key === 'tracers') tracers.visible = impacts.visible = !!v;
  else if (key === 'keys') document.body.classList.toggle('keys-off', !v);
  else if (key === 'speedo') document.body.classList.toggle('speedo-off', !v);
  else if (key === 'crosshair') document.body.classList.toggle('xhair-off', !v);
  else if (key === 'follow') {
    document.querySelectorAll('#followSeg button').forEach(b => b.setAttribute('aria-pressed', b.dataset.v === v));
  }
  else if (key === 'vmpos') {
    const [f, x, y, z] = VM_PRESETS[v] || VM_PRESETS[2];
    vmCam.fov = vfovOf(f); vmCam.updateProjectionMatrix();
    vmOffset.set(x, z, -y).multiplyScalar(0.0254);       // câmera olha para −Z: frente do jogo = −Z, em metros
    if (vm) vm.holder.position.copy(vmOffset);
    document.querySelectorAll('#vmSeg button').forEach(b => b.setAttribute('aria-pressed', b.dataset.v === String(v)));
  }
  else if (key === 'fov') {
    camera.fov = vfovOf(+v); camera.updateProjectionMatrix(); scopeKey = 'fov';   // com scope, o laço volta o zoom
    $('fovIn').value = v; $('fovOut').textContent = `${v}°`;
  }
}
function setSetting(key, v) { settings[key] = v; applySetting(key); saveSettings(); }
$('fovIn').addEventListener('input', e => setSetting('fov', +e.target.value));
document.querySelectorAll('#followSeg button').forEach(b => b.addEventListener('click', () => setSetting('follow', b.dataset.v)));
document.querySelectorAll('#vmSeg button').forEach(b => b.addEventListener('click', () => setSetting('vmpos', b.dataset.v)));
function toggleSettings(v = !$('settings').classList.contains('on')) {
  $('settings').classList.toggle('on', v); $('setBtn').setAttribute('aria-expanded', v);
}
$('setBtn').addEventListener('click', e => { e.stopPropagation(); toggleSettings(); });
addEventListener('pointerdown', e => { if ($('settings').classList.contains('on') && !e.target.closest('#settings, #setBtn')) toggleSettings(false); });

// atalhos: uma lista só, usada na ajuda (?)
const SHORTCUTS = [
  ['Espaço', 'Tocar / pausar'], ['← →', 'Voltar / avançar 5 s'], ['Shift + ← →', 'Um frame'],
  ['[ ]', 'Round anterior / próximo'], ['E', 'Próximo erro (Shift+E: anterior)'],
  ['1 – 5', 'Ver por um TR'], ['6 – 0', 'Ver por um CT'], ['Q / R', 'Jogador vivo anterior / próximo'],
  ['C', 'Trocar a câmera (Shift+C: volta)'], ['W A S D', 'Voo: andar (arrastar = olhar)'], ['E / Q', 'Voo: subir / descer'],
  ['Shift', 'Voo: mais rápido (roda: velocidade)'], ['L', 'Mostrar / esconder a lista de jogadores'],
  ['V', 'Visão do adversário (janela no canto)'], ['M', 'Radar'], ['X', 'Raio-X'], ['G', 'Granadas'], ['?', 'Esta ajuda'], ['Esc', 'Fechar painel, cartão ou ajuda'],
];
$('helpGrid').replaceChildren(...SHORTCUTS.map(([k, d]) => { const r = mk('div'); r.append(mk('span', null, d), mk('kbd', null, k)); return r; }));
function toggleHelp(v = !$('help').classList.contains('on')) { $('help').classList.toggle('on', v); if (v) { toggleSettings(false); $('helpClose').focus(); } }
$('helpBtn').addEventListener('click', () => toggleHelp(true));
$('helpClose').addEventListener('click', () => toggleHelp(false));
$('help').addEventListener('click', e => { if (e.target === $('help')) toggleHelp(false); });

// ------------------------------------------------------------------ abrir outra demo (CS-40)
// O servidor prepara a demo em segundo plano (mesmo caminho do `cs2coach view`) e troca os arquivos; a página só
// acompanha o /api/status e recarrega quando estiver pronta.
function toggleDemos(v = !$('demos').classList.contains('on')) {
  $('demos').classList.toggle('on', v); $('demosBtn').setAttribute('aria-expanded', v);
  if (v) { toggleSettings(false); loadDemoList(); }
}
async function loadDemoList() {
  const ul = $('demoList');
  try {
    const d = await (await fetch('/api/demos')).json();
    ul.replaceChildren(...d.demos.map(x => {
      const li = mk('li'), b = mk('button', 'drow press'); b.type = 'button';
      b.append(mk('span', 'nm', x.name), mk('span', 'mt', `${x.mb.toLocaleString('pt-BR')} MB · ${x.date}`));
      b.title = x.name;
      if (x.current) { b.setAttribute('aria-current', 'true'); b.append(mk('span', 'cur', 'aberta')); }
      else b.addEventListener('click', () => openDemo(x.name));
      li.append(b); return li;
    }));
    if (!d.demos.length) ul.append(mk('li', 'empty', 'Nenhuma .dem na pasta demos.'));
  } catch { ul.replaceChildren(mk('li', 'empty', 'Não consegui listar as demos.')); }
}
async function openDemo(name) {
  toggleDemos(false); setPlaying(false);
  const ld = $('loading'); ld.classList.remove('off'); setLoading(`Abrindo ${name}…`);
  let r;
  try { r = await fetch('/api/open', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) }); }
  catch { ld.classList.add('off'); toast('Não consegui falar com o visualizador'); return; }
  if (!r.ok) { ld.classList.add('off'); toast((await r.json().catch(() => ({}))).error || 'Não deu para abrir essa demo'); return; }
  for (;;) {
    await new Promise(res => setTimeout(res, 400));
    let st; try { st = await (await fetch('/api/status')).json(); } catch { continue; }
    if (st.status === 'ready') { location.href = '/'; return; }
    if (st.status === 'error') { ld.classList.add('off'); toast(`Erro ao abrir: ${st.error}`); return; }
    if (st.step) setLoading(`${name}: ${st.step}`);
  }
}
$('demosBtn').addEventListener('click', e => { e.stopPropagation(); toggleDemos(); });
$('openDemos').addEventListener('click', () => toggleDemos(true));
addEventListener('pointerdown', e => { if ($('demos').classList.contains('on') && !e.target.closest('#demos, #demosBtn, #openDemos')) toggleDemos(false); });
fetch('/api/demos').then(r => r.json()).then(d => {
  const ok = d.can_open && d.demos.length > 1;
  $('demosBtn').hidden = !ok; $('openDemos').hidden = !ok;
}).catch(() => {});
// menu "Mais" do celular: velocidade, câmeras, raio-X e granadas saem da barra
function toggleMore(v = !document.body.classList.contains('more-on')) {
  document.body.classList.toggle('more-on', v); $('moreBtn').setAttribute('aria-expanded', v);
}
$('moreBtn').addEventListener('click', e => { e.stopPropagation(); toggleMore(); });
addEventListener('pointerdown', e => { if (document.body.classList.contains('more-on') && !e.target.closest('#more, #moreBtn')) toggleMore(false); });

let toastTimer = 0;
function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('on'), 2200); }
/** Link para este tick/jogador/câmera (abre neste PC enquanto a mesma demo estiver aberta no visualizador). */
function momentUrl() {
  const q = new URLSearchParams({ tick: String(Math.round(tick)), player: meta.players[pov].key, cam });
  return `${location.origin}/?${q}`;
}
async function copyText(txt) {
  try { await navigator.clipboard.writeText(txt); return true; } catch { /* sem permissão: cai no método antigo */ }
  const ta = mk('textarea'); ta.value = txt; ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.append(ta); ta.select();
  let ok = false; try { ok = document.execCommand('copy'); } catch { ok = false; }
  ta.remove(); return ok;
}
$('copyLink').addEventListener('click', async () => {
  const url = momentUrl();
  history.replaceState(null, '', url);                 // a barra de endereço também fica com o momento
  toast(await copyText(url) ? 'Link do momento copiado' : 'Não deu para copiar: o link está na barra de endereço');
});

// ------------------------------------------------------------------ rounds / placar
function roundAt(t) {
  let r = null;
  for (const rd of rounds) if (t >= rd.start - 64 * 20) r = rd;   // inclui o freeze time anterior
  return r || rounds[0];
}
function sideOfFocus(t) {
  const s = stateAt(focusIdx, t, {});
  return s.present ? (s.ct ? 3 : 2) : 0;
}
const roundSide = rounds.map(r => sideOfFocus(r.start + 32));
function score(t) {
  let us = 0, them = 0;
  rounds.forEach((r, k) => { if (r.end > 0 && r.end <= t && r.winner) { (r.winner === roundSide[k] ? us++ : them++); } });
  return [us, them];
}
const roundsEl = $('rounds');
// abates e morte do jogador analisado em cada round (CS-39): do início do round (com o freeze) até o próximo
function roundOfTick(t) { let n = null; for (const r of rounds) if (t >= r.start - 64 * 20) n = r.n; return n; }
const roundStats = new Map(rounds.map(r => [r.n, { k: 0, died: false }]));
for (const kk of meta.kills) {
  const st = roundStats.get(roundOfTick(kk.t)); if (!st) continue;
  if (kk.a === focusIdx && kk.v !== focusIdx) st.k++;
  if (kk.v === focusIdx) st.died = true;
}
const roundBtns = rounds.map((r, k) => {
  const st = roundStats.get(r.n);
  const b = mk('button', 'rb press' + (st.died ? ' died' : '')); b.type = 'button';
  b.append(mk('span', 'n', String(r.n)));
  if (st.k) b.append(mk('span', 'kk2', `${st.k}K`));
  if (r.winner) b.style.setProperty('--w', r.winner === roundSide[k] ? 'var(--good)' : 'var(--critical)');
  b.title = `Round ${r.n}` + (r.winner ? (r.winner === roundSide[k] ? ' · vitória' : ' · derrota') : '')
    + (st.k ? ` · ${st.k} ${st.k === 1 ? 'abate' : 'abates'}` : '') + (st.died ? ' · você morreu' : ' · sobreviveu');
  if (mistakes.some(m => m.round === r.n && m.sev !== 'good')) b.append(mk('span', 'e'));
  b.addEventListener('click', () => { clearMistake(); seek(r.start); });
  roundsEl.append(b); return b;
});

// ------------------------------------------------------------------ timeline
const tl = $('timeline');
const pct = t => (t - T0) / (T1 - T0) * 100;
rounds.forEach(r => { if (r.end > r.start) { const s = mk('div', 'seg'); s.style.left = pct(r.start) + '%'; s.style.width = (pct(r.end) - pct(r.start)) + '%'; $('segs').append(s); } });
// marcas (CS-39): seus abates (brancos), suas mortes (vermelhas) e a bomba; o texto vai para o tooltip
const pname = i => meta.players[i]?.name || 'mundo';
function roundClock(t) {
  const rd = roundAt(t); if (!rd) return '';
  const el = (t - rd.start) / 64;
  return `Round ${rd.n} · ${el < 0 ? 'freeze ' + fmtClock(-el) : fmtClock(Math.max(0, 115 - el))}`;
}
const tlEvents = [];
const BOMB_TXT = { planted: 'Bomba plantada', defused: 'Bomba desarmada', exploded: 'Bomba explodiu' };
// marcas do jogador da câmera (CS-54): abates/mortes, erros e duelos dele; a bomba vale para todos
function buildMarks() {
  const me = pov;
  $('marks').replaceChildren(); tlEvents.length = 0;
  meta.kills.forEach(k => {
    if (k.v !== me && k.a !== me) return;
    const m = mk('div', 'mk' + (k.v === me ? ' death' : ' kill')); m.style.left = pct(k.t) + '%'; $('marks').append(m);
    tlEvents.push({ t: k.t, text: `${pname(k.a)} matou ${pname(k.v)} · ${k.w}${k.hs ? ' (HS)' : ''}` });
  });
  (meta.bombs || []).forEach(bb => {
    const m = mk('div', 'bm ' + bb.type); m.style.left = pct(bb.t) + '%'; $('marks').append(m);
    tlEvents.push({ t: bb.t, text: BOMB_TXT[bb.type] + (bb.type !== 'exploded' && bb.p >= 0 ? ` por ${pname(bb.p)}` : '') });
  });
  mistakes.filter(m => m.sev !== 'good' && m.p === me).forEach(m => {
    const b = mk('button', 'err'); b.type = 'button'; b.style.left = pct(m.t) + '%'; b.style.background = SEV_HEX[m.sev];
    b.title = `R${m.round} · ${m.label} · ${m.weapon}`; b.setAttribute('aria-label', b.title);
    tlEvents.push({ t: m.t, text: `${m.label} · ${m.weapon} · ${m.hit ? `acertou ${m.dmg}` : 'errou'}` });
    b.addEventListener('pointerdown', e => e.stopPropagation());
    b.addEventListener('click', e => { e.stopPropagation(); playMistake(m); });
    $('marks').append(b);
  });
  myDuels.forEach(d => {
    const res = duelResult(d), bar = mk('div', 'dl ' + res);
    bar.style.left = pct(d.t0) + '%'; bar.style.width = Math.max(0, pct(d.t1) - pct(d.t0)) + '%';
    $('marks').append(bar);
    tlEvents.push({ t: d.t0, text: `Duelo vs ${pname(duelOpp(d))} · ${DUEL_TXT[res].toLowerCase()} · ${duelSeen(d)}` });
  });
  tlEvents.sort((a, b) => a.t - b.t);
}
function tlTick(e) { const r = tl.getBoundingClientRect(); return T0 + Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * (T1 - T0); }
// tooltip da linha do tempo (só com mouse): evento a até 6 px do cursor, senão o relógio do round naquele ponto
tl.addEventListener('pointermove', e => {
  if (e.pointerType !== 'mouse') return;
  const r = tl.getBoundingClientRect(), t = tlTick(e), px = (T1 - T0) / r.width;
  let ev = null, bd = 6 * px;
  for (const x of tlEvents) { const d = Math.abs(x.t - t); if (d < bd) { bd = d; ev = x; } }
  const tip = $('tlTip');
  tip.replaceChildren(mk('b', null, roundClock(ev ? ev.t : t)), ...(ev ? [mk('span', null, ev.text)] : []));
  tip.style.left = `${Math.max(90, Math.min(r.width - 90, e.clientX - r.left))}px`;
  tip.classList.add('on');
});
tl.addEventListener('pointerleave', () => $('tlTip').classList.remove('on'));
tl.addEventListener('pointerdown', e => {
  tl.setPointerCapture(e.pointerId); clearMistake(); seek(tlTick(e));
  const mv = ev => seek(tlTick(ev));
  const up = () => { tl.removeEventListener('pointermove', mv); tl.removeEventListener('pointerup', up); };
  tl.addEventListener('pointermove', mv); tl.addEventListener('pointerup', up);
});

// ------------------------------------------------------------------ controles
// pular na linha do tempo cancela a troca automática de câmera que estava agendada (CS-35): senão, ao pular para
// frente, a troca de uma morte anterior disparava no lugar novo
function seek(t) { tick = Math.max(T0, Math.min(T1, t)); followPending = null; if (activeMistake && tick < activeMistake.t) mistakeReached = false; }
function setPlaying(v) { playing = v; $('playIcon').setAttribute('href', v ? '#i-pause' : '#i-play'); $('play').setAttribute('aria-label', v ? 'Pausar' : 'Reproduzir'); }
$('play').addEventListener('click', () => { if (tick >= T1) seek(T0); hideCard(); setPlaying(!playing); });
$('back5').addEventListener('click', () => seek(tick - 320));
$('fwd5').addEventListener('click', () => seek(tick + 320));
function roundIndex(t) { let k = 0; rounds.forEach((r, i) => { if (t >= r.start - 1) k = i; }); return k; }
$('prevRound').addEventListener('click', () => { clearMistake(); const k = roundIndex(tick); seek(rounds[Math.max(0, tick - rounds[k].start > 64 * 3 ? k : k - 1)].start); });
$('nextRound').addEventListener('click', () => { clearMistake(); const k = roundIndex(tick); seek(rounds[Math.min(rounds.length - 1, k + 1)].start); });
function setRate(r) { rate = r; document.querySelectorAll('#rates button').forEach(b => b.setAttribute('aria-pressed', +b.dataset.rate === r)); paintMoreLbl(); }
// o botão do menu de velocidade/câmera mostra as duas escolhas atuais (CS-59)
function paintMoreLbl() {
  const r = document.querySelector('#rates button[aria-pressed="true"]'), c = document.querySelector('#cams button[aria-pressed="true"]');
  $('moreLbl').textContent = `${r ? r.textContent : rate + '×'} · ${c ? c.textContent : ''}`;
}
document.querySelectorAll('#rates button').forEach(b => b.addEventListener('click', () => setRate(+b.dataset.rate)));
function setCam(c, animate = true) {
  const prev = cam;
  cam = c; document.querySelectorAll('#cams button').forEach(b => b.setAttribute('aria-pressed', b.dataset.cam === c)); paintMoreLbl();
  document.body.classList.toggle('pov', c === 'pov');
  document.body.classList.toggle('tp', c === 'third' || c === 'duel');   // HUD e medidor também fora do olho
  controls.enabled = c === 'free' || c === 'map';
  // mapa inteiro: arrastar move (não gira), roda dá zoom
  controls.enableRotate = c !== 'map';
  controls.mouseButtons.LEFT = c === 'map' ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE;
  controls.touches.ONE = c === 'map' ? THREE.TOUCH.PAN : THREE.TOUCH.ROTATE;
  flyKeys.clear();
  if (c === 'free' || c === 'top') frameCamera(animate);
  else if (c === 'map') frameMap(animate);
  else if (c === 'fly') startFly(prev);
  else if (c === 'third' || c === 'duel') ensureBVH();
}
document.querySelectorAll('#cams button').forEach(b => b.addEventListener('click', () => setCam(b.dataset.cam)));
$('xray').addEventListener('click', () => setXray(!xray));
function setNades(v) { showNades = v; $('nades').setAttribute('aria-pressed', v); }
$('nades').addEventListener('click', () => setNades(!showNades));
$('nades').hidden = !nades.length && !effects.length;
function setXray(v) {
  xray = v; $('xray').setAttribute('aria-pressed', v);
  players.forEach(p => {
    const ms = p.agents ? [...p.agents.ct.mats, ...p.agents.t.mats] : [p.mat];
    for (const m of ms) { m.depthTest = !v; m.transparent = v; m.opacity = v ? 0.9 : 1; m.needsUpdate = true; }
    p.body.renderOrder = v ? 10 : 0;
    if (p.agents) for (const a of [p.agents.ct, p.agents.t]) a.root.traverse(o => { if (o.isMesh) o.renderOrder = v ? 10 : 0; });
  });
}

// câmera livre / de cima: enquadra o jogador escolhido
let fly = null;
function flyTo(target, pos, animate) {
  if (!animate || REDUCED) { controls.target.copy(target); camera.position.copy(pos); fly = null; return; }
  fly = { t0: performance.now(), ms: 450, fT: controls.target.clone(), tT: target, fC: camera.position.clone(), tC: pos };
}
function frameCamera(animate) {
  const s = stateAt(pov, tick, {}); if (!s.present) return;
  const p = toV(s.x, s.y, s.z);
  const d = new THREE.Vector3(Math.cos(s.yaw), 0, -Math.sin(s.yaw));
  const target = p.clone().add(new THREE.Vector3(0, 0.5, 0));
  // de cima com o norte do CS (+Y) para cima na tela: o deslocamento mínimo em +z orienta o lookAt
  const pos = cam === 'top' ? p.clone().add(new THREE.Vector3(0, 22, 0.01)) : p.clone().addScaledVector(d, -6).add(new THREE.Vector3(0, 3.5, 0));
  flyTo(target, pos, animate);
}

// ------------------------------------------------------------------ câmeras novas (CS-36)
// Mapa inteiro: caixa das posições dos jogadores vivos (amostra a cada 8 frames), norte para cima.
let mapBox = null;
function computeMapBox() {
  const b = new THREE.Box3(), v = new THREE.Vector3();
  for (let f = 0; f < NF; f += 8) for (let p = 0; p < P; p++) {
    const fl = raw(f, p, FX.flags), x = raw(f, p, FX.x);
    if (fl === MISSING || x === MISSING || !(fl & 1)) continue;
    b.expandByPoint(toV(x, raw(f, p, FX.y), raw(f, p, FX.z), v));
  }
  return b.isEmpty() ? new THREE.Box3(new THREE.Vector3(-20, 0, -20), new THREE.Vector3(20, 2, 20)) : b;
}
function frameMap(animate) {
  mapBox ||= computeMapBox();
  const c = mapBox.getCenter(new THREE.Vector3()), size = mapBox.getSize(new THREE.Vector3());
  const vf = camera.fov * Math.PI / 180, hf = 2 * Math.atan(Math.tan(vf / 2) * camera.aspect);
  const h = Math.max(size.z / 2 / Math.tan(vf / 2), size.x / 2 / Math.tan(hf / 2)) * 1.08 + mapBox.max.y - c.y;
  flyTo(c, c.clone().add(new THREE.Vector3(0, h, 0.01)), animate);
}
// Voo (noclip): WASD anda para onde a câmera olha, E/Q sobe/desce, Shift ×3, arrastar olha, roda muda a velocidade.
const flyKeys = new Set();
let flyYaw = 0, flyPitch = 0, flySpeed = 6;           // 6 unidades/s = 600 u/s
function startFly(prev) {
  if (prev === 'pov' || prev === 'third') {          // continua de onde o jogador estava, olhando para onde ele olhava
    const s = stateAt(pov, tick, {}); if (s.present) { eyeOf(s, camera.position); camera.lookAt(v1.copy(camera.position).add(dirOf(s, v2))); }
  }
  const d = camera.getWorldDirection(new THREE.Vector3());
  flyYaw = Math.atan2(-d.x, -d.z); flyPitch = Math.asin(Math.max(-1, Math.min(1, d.y)));
  fly = null;
}
const flyDir = (o = new THREE.Vector3()) => o.set(-Math.sin(flyYaw) * Math.cos(flyPitch), Math.sin(flyPitch), -Math.cos(flyYaw) * Math.cos(flyPitch));
function stepFly(dt) {
  const f = flyDir(v1), r = v2.set(Math.cos(flyYaw), 0, -Math.sin(flyYaw)), m = new THREE.Vector3();
  if (flyKeys.has('w')) m.add(f); if (flyKeys.has('s')) m.sub(f);
  if (flyKeys.has('d')) m.add(r); if (flyKeys.has('a')) m.sub(r);
  if (flyKeys.has('e')) m.y += 1; if (flyKeys.has('q')) m.y -= 1;
  if (m.lengthSq() > 0) camera.position.addScaledVector(m.normalize(), flySpeed * (flyKeys.has('shift') ? 3 : 1) * dt);
  camera.lookAt(v1.copy(camera.position).add(flyDir(v2)));
}
{
  const cv = renderer.domElement; let last = null;
  cv.addEventListener('pointerdown', e => { if (cam === 'fly') { last = [e.clientX, e.clientY]; cv.setPointerCapture(e.pointerId); } });
  cv.addEventListener('pointermove', e => {
    if (cam !== 'fly' || !last || !e.buttons) return;
    flyYaw -= (e.clientX - last[0]) * 0.004; flyPitch = Math.max(-1.5, Math.min(1.5, flyPitch - (e.clientY - last[1]) * 0.004));
    last = [e.clientX, e.clientY];
  });
  addEventListener('pointerup', () => { last = null; });
  cv.addEventListener('wheel', e => { if (cam !== 'fly') return; e.preventDefault(); flySpeed = Math.max(1, Math.min(40, flySpeed * (e.deltaY > 0 ? 0.85 : 1.18))); }, { passive: false });
  addEventListener('keyup', e => flyKeys.delete(e.key.toLowerCase()));
  addEventListener('blur', () => flyKeys.clear());
}
// 3ª pessoa: atrás do ombro direito, seguindo a mira; o raio olho→câmera para antes da parede (BVH do mapa).
let bvhReady = false;
const rc = new THREE.Raycaster(); rc.firstHitOnly = true;
function ensureBVH(quiet = false) {
  if (bvhReady || !mapMesh) return;
  bvhReady = true;
  if (!quiet) toast('Preparando a câmera de 3ª pessoa…');
  setTimeout(() => {
    const t0 = performance.now();
    mapMesh.geometry.boundsTree = new MeshBVH(mapMesh.geometry, { indirect: true });   // indirect: não reordena o índice (grupos de material)
    mapMesh.raycast = acceleratedRaycast;
    console.info(`BVH do mapa: ${Math.round(performance.now() - t0)} ms`);
  }, 30);
}
// geometria de cada tiro, guardada por índice em meta.shots (CS-60/61): começa um pouco à frente e à direita do olho (a
// arma) e termina na vítima (projeção do peito, ou da cabeça no headshot, no tick anterior: no tiro que mata ela já
// aparece morta) ou na primeira parede; sem mapa, 3000 u. kind: 0 nada, 1 parede, 2 corpo, 3 cabeça
const TR_MAX = 30, trLen = new Map(), _trS = {}, _trV = new THREE.Vector3(), _trE = new THREE.Vector3(), _trD = new THREE.Vector3();
function shotGeom(i) {
  const got = trLen.get(i); if (got !== undefined) return got;
  const [st, sp, victim, head] = meta.shots[i];
  if (sp < 0) { trLen.set(i, null); return null; }
  const s = stateAt(sp, st, _trS);
  if (!s.present) return null;
  const e = eyeOf(s, _trE), d = dirOf(s, _trD), yaw = s.yaw;
  let len = TR_MAX, kind = 0;
  const sv = victim >= 0 ? stateAt(victim, st - 1, _trS) : null;
  if (sv && sv.present) {
    eyeOf(sv, _trV); if (!head) _trV.y -= 0.18;
    const t = _trV.sub(e).dot(d); if (t > 0) { len = Math.min(len, t); kind = head ? 3 : 2; }
  } else if (mapMesh) {
    if (!mapMesh.geometry.boundsTree) return null;      // BVH ainda sendo montada: tenta de novo no próximo quadro
    rc.set(e, d); rc.far = len;
    const hit = rc.intersectObject(mapMesh, false)[0];
    if (hit) { len = hit.distance; kind = 1; }
  }
  const off = Math.min(0.3, len * 0.5), back = kind === 1 ? 0.02 : kind ? 0.25 : 0;   // parede: rente; corpo: na frente
  const g = { len, kind, team: s.ct ? 1 : 0,
    a: [e.x + d.x * off + Math.sin(yaw) * 0.05, e.y + d.y * off - 0.05, e.z + d.z * off + Math.cos(yaw) * 0.05],
    b: [e.x + d.x * len, e.y + d.y * len, e.z + d.z * len],
    p: [e.x + d.x * (len - back), e.y + d.y * (len - back), e.z + d.z * (len - back)] };
  trLen.set(i, g);
  return g;
}
const TP_BACK = 1.5, TP_RIGHT = 0.32, TP_UP = 0.18;
const _tpE = new THREE.Vector3(), _tpD = new THREE.Vector3(), _tpR = new THREE.Vector3(), _tpW = new THREE.Vector3();
function placeThird(s) {
  eyeOf(s, _tpE); dirOf(s, _tpD);
  _tpR.set(Math.sin(s.yaw), 0, Math.cos(s.yaw));                  // direita do jogador na cena
  _tpW.copy(_tpE).addScaledVector(_tpR, TP_RIGHT).addScaledVector(_tpD, -TP_BACK); _tpW.y += TP_UP;
  if (mapMesh && mapMesh.geometry.boundsTree) {
    const dir = v1.copy(_tpW).sub(_tpE), len = dir.length(); dir.normalize();
    rc.set(_tpE, dir); rc.far = len + 0.2;
    const hit = rc.intersectObject(mapMesh, false)[0];
    if (hit) _tpW.copy(_tpE).addScaledVector(dir, Math.max(0.1, hit.distance - 0.18));
  }
  camera.position.copy(_tpW);
  camera.lookAt(v2.copy(_tpE).addScaledVector(_tpD, 6));
}

// ------------------------------------------------------------------ erros
const errBtn = $('errBtn'), panel = $('panel'), list = $('list');
let mine = [];                                         // erros do jogador da câmera (CS-54), em refreshPlayer
const isMe = i => meta.focus.includes(i);
const shortName = i => { const n = pname(i); return n.length > 12 ? n.slice(0, 11) + '…' : n; };
let tab = 'worst', panelMode = 'errors';
// o mesmo painel mostra "Meus erros" ou "Meus duelos" (CS-51); o botão do modo aberto fecha
function togglePanel(v = !panel.classList.contains('on'), mode = panelMode) {
  panelMode = mode;
  panel.classList.toggle('on', v); panel.classList.toggle('duels', mode === 'duels'); document.body.classList.toggle('panel-on', v);
  panel.setAttribute('aria-label', mode === 'duels' ? 'Meus duelos' : 'Meus erros');
  errBtn.setAttribute('aria-pressed', v && (mode === 'errors' || !duelPillShown())); duelBtn.setAttribute('aria-pressed', v && mode === 'duels');
  document.querySelectorAll('#panelModes .mode').forEach(b => b.setAttribute('aria-pressed', b.dataset.mode === mode));
  if (v) (mode === 'duels' ? renderDuels : renderList)();
}
const panelOpen = mode => panel.classList.contains('on') && panelMode === mode;
// sem o botão "Duelos" no topo (celular), "Erros" só abre/fecha e a troca é pelo seletor dentro do painel
const duelPillShown = () => !!duelBtn && duelBtn.offsetParent !== null;
errBtn.addEventListener('click', () => (duelPillShown() ? togglePanel(!panelOpen('errors'), 'errors') : togglePanel()));
document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => {
  tab = t.dataset.tab; document.querySelectorAll('.tab').forEach(x => x.setAttribute('aria-selected', x === t)); renderList(); list.scrollTop = 0;
}));
function currentList() {
  if (tab === 'worst') {
    const w = mine.filter(m => m.worst);
    return w.sort((a, b) => (b.died - a.died) || (b.speed / b.acc - a.speed / a.acc));
  }
  if (tab === 'bad') return mine.filter(m => m.sev !== 'good');
  return mine;
}
function renderList() {
  $('panelTitle').textContent = isMe(pov) ? 'Meus erros' : `Erros de ${pname(pov)}`;
  const items = currentList();
  $('panelSub').textContent = tab === 'worst' ? 'Primeiros tiros imprecisos que erraram. Os que custaram a vida primeiro.'
    : tab === 'bad' ? 'Todos os primeiros tiros com movimento ou parada lenta.' : 'Todos os seus primeiros tiros, em ordem.';
  timeRows.length = 0;
  list.replaceChildren(...items.map(m => {
    const li = mk('li'), b = mk('button', 'row press'); b.type = 'button';
    if (activeMistake === m) b.setAttribute('aria-current', 'true');
    const t1 = mk('span', 't1'), d = mk('span', 'd'); d.style.background = SEV_HEX[m.sev]; t1.append(d, mk('span', 'x', m.label));
    addTimeRow(b, t1, m.t - PRE, m.t + 32, m.round);
    const mm = mk('span', 'm'); mm.append(t1, mk('span', 't2', `${m.weapon} · ${m.hit ? `acertou ${m.dmg}` : 'errou'}`));
    const s = mk('span', 's', `${m.speed}/${m.acc}`); if (m.died) s.append(mk('i', null, 'morreu'));
    b.append(mk('span', 'rnd', 'R' + m.round), mm, s);
    b.addEventListener('click', () => playMistake(m));
    li.append(b); return li;
  }));
  if (!items.length) list.append(mk('li', 'empty', 'Nada aqui. Bom sinal.'));
  listKey = null; listTimed = tab !== 'worst';         // "Para rever" é por gravidade: marca, mas não rola
}

const PRE = 160;                    // começa 2,5 s antes do tiro
function playMistake(m, { via = 'pointer' } = {}) {
  activeMistake = m; activeDuel = null; mistakeReached = false; hideCard();
  if (innerWidth < 760) togglePanel(false);            // no celular o painel cobriria o replay
  setPov(m.p);                                          // mantém a câmera em que você está (CS-55)
  seek(m.t - PRE); setPlaying(true);                     // na velocidade que você escolheu (CS-57)
  if (panelOpen('errors')) renderList();
  roundBtns.forEach((b, k) => b.setAttribute('aria-current', rounds[k].n === m.round));
}
function clearMistake() { activeMistake = null; activeDuel = null; hideCard(); }

// ------------------------------------------------------------------ duelos (CS-51)
// meta.duels vem do prepare quando o mapa (.cs2map) existe; jogadores por índice, first/winner = −1 quando não há
const duelBtn = $('duelBtn');
let myDuels = [];                                      // duelos do jogador da câmera (CS-54), em refreshPlayer
let activeDuel = null;
duelBtn.hidden = !meta.duels;
$('panelModes').hidden = !meta.duels;
document.querySelectorAll('#panelModes .mode').forEach(b => b.addEventListener('click', () => { togglePanel(true, b.dataset.mode); list.scrollTop = 0; }));
duelBtn.addEventListener('click', () => togglePanel(!panelOpen('duels'), 'duels'));
const duelOwner = d => (d.a === pov || d.b === pov ? pov : isMe(d.a) ? d.a : isMe(d.b) ? d.b : d.a);
const duelOpp = d => (d.a === duelOwner(d) ? d.b : d.a);
const duelResult = d => (d.winner === duelOwner(d) ? 'win' : d.winner >= 0 ? 'loss' : 'none');
const DUEL_TXT = { win: 'Venceu', loss: 'Perdeu', none: 'Sem abate' };
const fmtPct = v => (v == null ? '—' : `${Math.round(v)}%`);
function duelSeen(d) {
  if (d.first === duelOwner(d)) return isMe(d.first) ? 'você viu primeiro' : `${pname(d.first)} viu primeiro`;
  return d.first >= 0 ? `${pname(d.first)} viu primeiro` : 'ninguém mirava';
}
function renderDuels() {
  $('panelTitle').textContent = isMe(pov) ? 'Meus duelos' : `Duelos de ${pname(pov)}`;
  const sum = meta.duel_summary || {}, s = (sum.players || {})[meta.players[pov].key], m = sum.match;
  $('panelSub').textContent = s ? `${s.duels} duelos · venceu ${fmtPct(s.win_pct)} dos decididos · viu primeiro em ${fmtPct(s.seen_first_pct)}`
    + ` · vendo primeiro venceu ${fmtPct(s.win_pct_seen_first)}${m ? ` (partida: ${fmtPct(m.win_pct_seen_first)})` : ''}` : '';
  timeRows.length = 0;
  list.replaceChildren(...myDuels.map(d => {
    const li = mk('li'), b = mk('button', 'row press'); b.type = 'button';
    if (activeDuel === d) b.setAttribute('aria-current', 'true');
    const res = duelResult(d), t1 = mk('span', 't1'), dot = mk('span', 'd');
    dot.style.background = res === 'win' ? 'var(--good)' : res === 'loss' ? 'var(--critical)' : 'var(--ink-3)';
    t1.append(dot, mk('span', 'x', `vs ${pname(duelOpp(d))}`));
    addTimeRow(b, t1, d.t0 - 64, d.t1, d.round);
    const mm = mk('span', 'm'); mm.append(t1, mk('span', 't2', `${duelSeen(d)} · ${d.dist} u`));
    b.append(mk('span', 'rnd', 'R' + d.round), mm, mk('span', 's ' + res, DUEL_TXT[res]));
    b.addEventListener('click', () => playDuel(d));
    li.append(b); return li;
  }));
  if (!myDuels.length) list.append(mk('li', 'empty', 'Nenhum duelo com o inimigo à vista.'));
  listKey = null; listTimed = true;
}

// ---- a lista acompanha a demo (CS-56): já foi / agora / próximo, selo do round atual e rolagem sozinha
// "agora" = a janela que o "rever" mostra (erro: 2,5 s antes do tiro até 0,5 s depois; duelo: 1 s antes até o fim)
const timeRows = [];
let listKey = null, listTimed = true, listUserAt = -1e9;
function addTimeRow(b, t1, t0, t1Tick, round) {
  const tag = mk('span', 'tag'); t1.append(tag);
  timeRows.push({ b, tag, t0, t1: t1Tick, round });
}
// quem rola a lista com o mouse/dedo/teclado manda: a rolagem automática espera 4 s
for (const ev of ['wheel', 'touchmove', 'pointerdown', 'keydown']) list.addEventListener(ev, () => { listUserAt = performance.now(); }, { passive: true });
function paintListTime() {
  if (!panel.classList.contains('on') || !timeRows.length) return;
  const rd = roundAt(tick), rn = rd ? rd.n : -1;
  let next = null, nextT = Infinity, firstNow = null;
  const now = [];
  for (const r of timeRows) {
    if (tick >= r.t0 && tick <= r.t1) { now.push(r); if (!firstNow || r.t0 < firstNow.t0) firstNow = r; }
    else if (r.t0 > tick && r.t0 < nextT) { next = r; nextT = r.t0; }
  }
  const key = `${rn}|${now.map(r => r.t0).join(',')}|${next ? next.t0 : ''}`;
  if (key === listKey) return;
  const first = listKey === null; listKey = key;
  for (const r of timeRows) {
    const st = now.includes(r) ? 'now' : r === next ? 'next' : tick > r.t1 ? 'past' : '';
    r.b.classList.toggle('past', st === 'past'); r.b.classList.toggle('now', st === 'now');
    r.tag.className = 'tag ' + st; r.tag.textContent = st === 'now' ? 'agora' : st === 'next' ? 'próximo' : '';
    r.b.querySelector('.rnd').classList.toggle('cur', r.round === rn);
  }
  const target = firstNow || next || timeRows[timeRows.length - 1];
  if (!listTimed || performance.now() - listUserAt < 4000) return;
  // o alvo fica a ~1/4 da altura, com os anteriores (já foram) ainda à vista em cima
  const li = target.b.parentElement, lr = list.getBoundingClientRect(), r = li.getBoundingClientRect();
  const top = Math.max(0, list.scrollTop + r.top - lr.top - list.clientHeight * 0.25);
  if (Math.abs(top - list.scrollTop) > 2) list.scrollTo({ top, behavior: first || REDUCED ? 'auto' : 'smooth' });
}
// volta 1 s antes de os dois se verem, na câmera em que você já está (CS-55: a câmera só muda pelos botões de baixo;
// a Duelo fica com esse adversário), na velocidade que você escolheu (CS-57)
function playDuel(d) {
  clearMistake(); activeDuel = d;
  if (innerWidth < 760) togglePanel(false);
  setPov(duelOwner(d));
  seek(d.t0 - 64); setPlaying(true);
  if (panelOpen('duels')) renderDuels();
}
// ---- cartão Coach (CS-59): o erro ou duelo de agora (ou o próximo) do jogador da câmera, com Rever e Próximo.
// "Agora" = a mesma janela da lista (CS-56). Só mexe no DOM quando o item muda.
const coachEl = $('coach');
let coachList = [], coachKey = null, coachMain = null, coachAfter = null;
function buildCoachList() {
  coachList = [
    ...mine.filter(m => m.sev !== 'good').map(m => ({ m, t0: m.t - PRE, t1: m.t + 32, round: m.round })),
    ...myDuels.map(d => ({ d, t0: d.t0 - 64, t1: d.t1, round: d.round })),
  ].sort((a, b) => a.t0 - b.t0);
  coachKey = null;
}
const capFirst = s => s.charAt(0).toUpperCase() + s.slice(1);
const coachLine = it => `R${it.round} · ${it.m ? it.m.label : `vs ${pname(duelOpp(it.d))}`}`;
const playItem = it => { if (it) (it.m ? playMistake(it.m) : playDuel(it.d)); };
function paintCoach() {
  let cur = -1, k = 0;
  for (; k < coachList.length; k++) {
    const it = coachList[k];
    if (it.t0 > tick) break;                              // em ordem de início: daqui para frente é futuro
    if (tick <= it.t1) cur = k;                           // vários ao mesmo tempo: vale o que começou por último
  }
  const mi = cur >= 0 ? cur : k, main = coachList[mi] || null, after = coachList[mi + 1] || null;
  const key = `${pov}|${mi}|${cur >= 0}|${coachList.length}`;
  if (key === coachKey) return;
  coachKey = key; coachMain = main; coachAfter = after;
  coachEl.classList.toggle('empty', !main);
  if (!main) return;
  const now = cur >= 0, tag = $('coTag');
  tag.className = 'tag ' + (now ? 'now' : 'next'); tag.textContent = now ? 'agora' : 'próximo';
  if (main.m) {
    const m = main.m;
    $('coMeta').textContent = `R${m.round} · erro`;
    $('coRes').textContent = m.hit ? `acertou ${m.dmg}` : 'errou'; $('coRes').className = 'cres ' + (m.hit ? 'win' : 'loss');
    $('coTitle').textContent = m.label;
    $('coSub').textContent = `${m.weapon} · ${m.speed}/${m.acc} u/s${m.died ? ' · morreu' : ''}`;
  } else {
    const d = main.d, res = duelResult(d);
    $('coMeta').textContent = `R${d.round} · duelo`;
    $('coRes').textContent = DUEL_TXT[res]; $('coRes').className = 'cres ' + res;
    $('coTitle').textContent = `vs ${pname(duelOpp(d))}`;
    $('coSub').textContent = `${capFirst(duelSeen(d))} · ${d.dist} u`;
  }
  $('coNextLine').hidden = !after; $('coNext').disabled = !after;
  if (after) { $('coNextLine').querySelector('.tag').textContent = now ? 'próximo' : 'depois'; $('coNextTxt').textContent = coachLine(after); }
}
$('coPlay').addEventListener('click', () => playItem(coachMain));
$('coNext').addEventListener('click', () => playItem(coachAfter));
$('panelClose').addEventListener('click', () => togglePanel(false));

// ---- fantasma do tiro certo (CS-46): você parando com counter-strafe, simulado no Python (ghost.py)
const GHOST_HEX = '#a9d4ff';
let ghostOn = true, ghostObj = null;
const _gsv = {};
function ghostSentence(m) {
  const g = m && m.ghost; if (!g || g.ok == null) return '';
  const from = g.from === 'viu' ? 'de quando você viu o adversário' : g.from === 'parada' ? 'de quando você começou a parar' : 'de 250 ms antes do clique';
  const okMs = msOf(g.ok - g.t0), click = msOf(m.t - g.t0), gap = click - okMs;
  let t = `Com counter-strafe a partir ${from}, você estaria preciso em ${okMs} ms (${gap >= 0 ? `${gap} ms antes do seu clique` : `${-gap} ms depois do seu clique`}).`;
  if (g.opp_shot != null) { const os = msOf(g.opp_shot - g.t0); t += os >= 0 ? ` O adversário atirou em ${os} ms.` : ` O adversário já tinha atirado ${-os} ms antes.`; }
  return t;
}
$('mcGhostBtn').addEventListener('click', () => { ghostOn = !ghostOn; $('mcGhostBtn').setAttribute('aria-pressed', ghostOn); });
function makeGhost(team) {
  const grp = new THREE.Group(); let ag = null;
  const src = agentSrc && agentSrc[team];
  if (src) {
    ag = makeAgent(src); grp.add(ag.inner);
    for (const mt of ag.mats) { mt.transparent = true; mt.opacity = 0.4; mt.depthWrite = false; mt.color.set(GHOST_HEX); mt.emissive?.set('#1d3a5c'); }
  } else {
    const b = new THREE.Mesh(capsule, new THREE.MeshLambertMaterial({ color: GHOST_HEX, transparent: true, opacity: 0.35, depthWrite: false }));
    b.position.y = 0.36; grp.add(b);
  }
  grp.visible = false; scene.add(grp);
  return { grp, ag };
}
// no caminho simulado, virado para onde o jogador de verdade olhava; só nas câmeras de fora (na visão do próprio
// jogador ele ficaria em volta da câmera)
function paintGhost(dtAnim) {
  const m = activeMistake, g = m && m.ghost;
  const show = ghostOn && g && g.ok != null && !(cam === 'pov' && pov === m.p) && tick >= g.t0 && tick <= g.t0 + g.x.length - 1;
  if (!show) { if (ghostObj) ghostObj.ct.grp.visible = ghostObj.t.grp.visible = false; return; }
  ghostObj ||= { ct: makeGhost('ct'), t: makeGhost('t') };
  const s = stateAt(m.p, tick, _gsv);
  const k = Math.max(0, Math.min(g.x.length - 1, tick - g.t0)), i0 = Math.floor(k), i1 = Math.min(i0 + 1, g.x.length - 1), f = k - i0;
  const x = g.x[i0] + (g.x[i1] - g.x[i0]) * f, y = g.y[i0] + (g.y[i1] - g.y[i0]) * f;
  const gh = s.ct ? ghostObj.ct : ghostObj.t; (s.ct ? ghostObj.t : ghostObj.ct).grp.visible = false;
  toV(x, y, g.z, gh.grp.position); gh.grp.rotation.y = s.yaw;
  // colado na câmera (3ª pessoa logo atrás de onde ele teria parado) ele vira um borrão na tela: esconde
  gh.grp.visible = camera.position.distanceTo(v1.copy(gh.grp.position).setY(gh.grp.position.y + 0.4)) > 0.8;
  if (gh.ag) {
    const wname = s.weapon >= 0 ? meta.weapons[s.weapon] : '';
    poseAgent(gh.ag, s, (g.x[i1] - g.x[i0]) * 64, (g.y[i1] - g.y[i0]) * 64, (meta.weapon_kind || {})[wname] || 'rifle', dtAnim);
  }
}

// ---- quem viu primeiro, reação, exposição e mira (CS-45): frase no cartão do erro e barrinha na câmera Duelo
const duelOf = m => (m && m.duel != null && meta.duels ? meta.duels[m.duel] : null);
const msOf = ticks => Math.round(ticks * 1000 / 64);
function duelSentence(d, me) {
  const s = d.a === me ? 'a' : 'b', o = s === 'a' ? 'b' : 'a', opp = pname(d[o]);
  const mine = d[s + '_saw'], his = d[o + '_saw'], out = [];
  if (mine != null && his != null) {
    const dt = msOf(mine - his);
    out.push(dt > 0 ? `${opp} te viu ${dt} ms antes de você vê-lo.` : dt < 0 ? `Você viu ${opp} ${-dt} ms antes de ele te ver.`
      : `Vocês apareceram um para o outro no mesmo instante.`);
  } else if (his != null) out.push(`${opp} te viu, e você não chegou a olhar para ele.`);
  else if (mine != null) out.push(`Você viu ${opp} antes de ele olhar para você.`);
  const react = d[s + '_react'], exp = d[s + '_exp'];
  if (react != null) {
    let t = react >= 0 ? `Você reagiu em ${react} ms` : `Você atirou ${-react} ms antes de ele aparecer na sua tela`;
    t += exp != null && exp > 0 ? ` e ficou exposto ${exp} ms antes de atirar.` : '.';
    out.push(t);
  }
  const yaw = d[s + '_yaw'], pitch = d[s + '_pitch'];
  if (yaw != null && pitch != null) {
    const tot = Math.round(Math.hypot(yaw, pitch));
    let t = `Sua mira estava a ${tot}° da cabeça dele (${Math.round(yaw)}° de lado, ${Math.round(Math.abs(pitch))}° ${pitch > 0 ? 'abaixo' : 'acima'}).`;
    const oy = d[o + '_yaw'], op = d[o + '_pitch'];
    if (mine != null && mine === his && oy != null && op != null) t += ` A dele estava a ${Math.round(Math.hypot(oy, op))}° de você.`;
    out.push(t);
  }
  return out.join(' ');
}
function duelContext() {
  if (activeDuel) return [activeDuel, duelOwner(activeDuel)];
  const d = duelOf(activeMistake);
  return d ? [d, activeMistake.p] : null;
}
let dbarKey = '', dbarLo = 0, dbarHi = 1;
// em qualquer câmera (CS-53), enquanto há um duelo em foco e o tempo está perto dele
function paintDuelBar() {
  const ctx = duelContext();
  if (!ctx) { $('dbar').hidden = true; document.body.classList.remove('dbar-on'); dbarKey = ''; return; }
  const [d, me] = ctx, s = d.a === me ? 'a' : 'b', o = s === 'a' ? 'b' : 'a';
  const key = `${d.t0}|${d.a}|${d.b}|${me}`;
  if (key !== dbarKey) {
    dbarKey = key;
    const nm = i => { const n = pname(i); return n.length > 14 ? n.slice(0, 13) + '…' : n; };
    let ev = [];
    if (d[s + '_saw'] != null && d[s + '_saw'] === d[o + '_saw']) ev.push({ t: d[s + '_saw'], c: 'both', x: 'se viram' });
    else {
      if (d[o + '_saw'] != null) ev.push({ t: d[o + '_saw'], c: 'opp', x: `${nm(d[o])} viu` });
      if (d[s + '_saw'] != null) ev.push({ t: d[s + '_saw'], c: 'me', x: `${nm(d[s])} viu` });
    }
    if (d[s + '_shot'] != null) ev.push({ t: d[s + '_shot'], c: 'me', x: `${nm(d[s])} atirou` });
    if (d[o + '_shot'] != null) ev.push({ t: d[o + '_shot'], c: 'opp', x: `${nm(d[o])} atirou` });
    ev.sort((p, q) => p.t - q.t);
    const ts = ev.map(e => e.t).concat([d.t0]);
    dbarLo = Math.min(...ts) - 24; dbarHi = Math.max(Math.max(...ts) + 24, dbarLo + 96);
    const track = $('dbarTrack');
    track.querySelectorAll('.dbar-mk').forEach(e => e.remove());
    ev.forEach((e, i) => {
      const x = (e.t - dbarLo) / (dbarHi - dbarLo);
      const k = mk('div', `dbar-mk ${e.c}${i % 2 ? ' up' : ''}${x < 0.18 ? ' l' : x > 0.82 ? ' r' : ''}`);
      k.style.left = `${x * 100}%`;
      k.append(mk('span', null, e.x)); track.append(k);
    });
  }
  const near = tick >= dbarLo - 128 && tick <= dbarHi + 192;          // 2 s antes até 3 s depois
  $('dbar').hidden = !near; document.body.classList.toggle('dbar-on', near);
  $('dbarHead').style.left = `${Math.max(0, Math.min(1, (tick - dbarLo) / (dbarHi - dbarLo))) * 100}%`;
}
// troca de jogador da câmera (CS-54): erros, duelos, contagens, rótulos dos botões, linha do tempo e o painel aberto
function refreshPlayer() {
  mine = mistakes.filter(m => m.p === pov);
  myDuels = (meta.duels || []).filter(d => d.a === pov || d.b === pov);
  $('errCount').textContent = mine.filter(m => m.sev === 'critical').length;
  $('duelCount').textContent = myDuels.length;
  errBtn.querySelector('.long').textContent = isMe(pov) ? 'Meus erros' : `Erros de ${shortName(pov)}`;
  duelBtn.querySelector('.long').textContent = isMe(pov) ? 'Meus duelos' : `Duelos de ${shortName(pov)}`;
  buildMarks(); buildCoachList();
  if (panel.classList.contains('on')) { (panelMode === 'duels' ? renderDuels : renderList)(); list.scrollTop = 0; }
}
function hideCard() { $('mcard').classList.remove('on'); document.body.classList.remove('card-on'); }
function showCard(m) {
  const sev = $('mcSev'); sev.className = 'sev ' + m.sev; sev.textContent = m.label;
  $('mcTitle').textContent = `Round ${m.round} · ${m.weapon} · ${m.hit ? `acertou ${m.dmg}${m.hs ? ' (HS)' : ''}` : 'errou'}`;
  let txt;
  if (m.cat === 'EM_MOVIMENTO') txt = `Você atirou a ${m.speed} u/s. Com ${m.weapon}, o tiro só é preciso abaixo de ${m.acc} u/s. Pare (counter-strafe) antes de clicar.`;
  else if (m.cat === 'ATIROU_CEDO') txt = `Você estava parando, mas clicou a ${m.speed} u/s, antes de chegar em ${m.acc} u/s. Espere ~1 tick a mais: parar → clicar.`;
  else if (m.cat === 'NO_AR') txt = `Tiro no ar: a imprecisão é máxima. Fora de jump-spots com AWP/scout, quase nunca compensa.`;
  else if (m.cat === 'PAROU_DEVAGAR') txt = `Você só soltou a tecla: levou ${m.stop_ms ?? '—'} ms para parar. Com counter-strafe (tecla oposta) leva ~60 ms.`;
  else txt = `Tiro preciso (${m.speed} u/s, limite ${m.acc}).` + (m.stop_ms != null ? ` Parada em ${m.stop_ms} ms.` : '');
  if (m.keys && m.sev !== 'good') {
    const held = ['W', 'A', 'S', 'D'].filter(k => m.keys[m.keys.length - 1] & KBIT[k]);
    if (held.length) txt += ` No clique você ${KEYS_EST ? 'provavelmente ' : ''}ainda segurava ${held.join(' + ')}.`;
  }
  if (m.died) txt += ' Você morreu nos 2 s seguintes.';
  $('mcText').textContent = txt;
  const dd = duelOf(m);                                   // o duelo em que o tiro caiu (CS-45)
  $('mcDuel').hidden = !dd; if (dd) $('mcDuel').textContent = duelSentence(dd, m.p);
  const gs = ghostSentence(m);                            // o fantasma do counter-strafe (CS-46)
  $('mcGhost').hidden = !gs; $('mcGhost').textContent = gs; $('mcGhostBtn').hidden = !gs;
  drawSpark(m);
  drawKeyLanes(m);
  $('mcard').classList.add('on'); document.body.classList.add('card-on');
}
// mini-gráfico: velocidade nos 750 ms antes do tiro vs limite de precisão
// GUT = margem esquerda dos rótulos das faixas de teclas (mesmo eixo X nos dois gráficos)
const GUT = 40;
function drawSpark(m) {
  const NS = 'http://www.w3.org/2000/svg', W = 400, H = 64, pad = 4;
  const gut = m.keys ? GUT : pad;
  const pts = []; for (let t = m.t - 48; t <= m.t; t += STEP) { const s = stateAt(m.p, t, {}); if (s.present) pts.push([t, s.speed]); }
  const ymax = Math.max(m.max || 250, ...pts.map(p => p[1])) * 1.05;
  const X = t => gut + (t - (m.t - 48)) / 48 * (W - gut - pad), Y = v => H - pad - v / ymax * (H - pad * 2);
  const svg = document.createElementNS(NS, 'svg'); svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.setAttribute('width', '100%');
  svg.setAttribute('role', 'img'); svg.setAttribute('aria-label', `Velocidade antes do tiro; limite ${m.acc} u/s`);
  const add = (tag, a) => { const e = document.createElementNS(NS, tag); for (const k in a) e.setAttribute(k, a[k]); svg.append(e); return e; };
  add('rect', { x: gut, y: pad, width: W - gut - pad, height: Math.max(0, Y(m.acc) - pad), fill: '#d03b3b', opacity: 0.1 });
  add('line', { x1: gut, x2: W - pad, y1: Y(m.acc), y2: Y(m.acc), stroke: '#b9b8b1', 'stroke-dasharray': '3 3' });
  if (pts.length) add('path', { d: pts.map((p, i) => `${i ? 'L' : 'M'}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(''), fill: 'none', stroke: '#3987e5', 'stroke-width': 2, 'stroke-linejoin': 'round' });
  const g = m.ghost;                                      // fantasma (CS-46): velocidade simulada, tracejada
  if (g) {
    const gp = []; for (let t = Math.max(g.t0, m.t - 48); t <= m.t; t++) gp.push([t, g.v[Math.min(g.v.length - 1, t - g.t0)]]);
    if (gp.length > 1) add('path', { d: gp.map((p, i) => `${i ? 'L' : 'M'}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(''), fill: 'none', stroke: GHOST_HEX, 'stroke-width': 1.6, 'stroke-dasharray': '4 3' });
    if (g.ok != null && g.ok >= m.t - 48 && g.ok <= m.t) add('circle', { cx: X(g.ok), cy: Y(g.v[g.ok - g.t0]), r: 3.5, fill: GHOST_HEX, stroke: '#141518', 'stroke-width': 1.5 });
  }
  add('circle', { cx: X(m.t), cy: Y(m.speed), r: 4, fill: SEV_HEX[m.sev], stroke: '#141518', 'stroke-width': 2 });
  if (m.keys) { const v = add('text', { x: gut - 6, y: pad + 8, fill: '#85847e', 'font-size': 10, 'text-anchor': 'end', 'font-family': 'ui-monospace, monospace' }); v.textContent = 'u/s'; }
  const lb = add('text', { x: gut + 2, y: Y(m.acc) - 4, fill: '#b9b8b1', 'font-size': 10, 'font-family': 'ui-monospace, monospace' }); lb.textContent = `limite ${m.acc} u/s`;
  const l2 = add('text', { x: W - pad, y: H - 2, fill: '#85847e', 'font-size': 10, 'text-anchor': 'end', 'font-family': 'ui-monospace, monospace' }); l2.textContent = 'tiro';
  const l3 = add('text', { x: gut, y: H - 2, fill: '#85847e', 'font-size': 10, 'font-family': 'ui-monospace, monospace' }); l3.textContent = '-750 ms';
  $('mcSpark').replaceChildren(svg);
}
// faixas de teclas tick a tick nos mesmos 750 ms (A/D trocando = counter-strafe)
function drawKeyLanes(m) {
  const box = $('mcKeys');
  if (!m.keys) { box.hidden = true; box.replaceChildren(); return; }
  const NS = 'http://www.w3.org/2000/svg', W = 400, pad = 4, LH = 7, GAP = 3, n = m.keys.length;
  const lanes = [['W', '#b9b8b1'], ['A', '#3987e5'], ['S', '#b9b8b1'], ['D', '#3987e5'],
                 ['WALK', '#fab219', 'SHIFT'], ['DUCK', '#85847e', 'CTRL'], ['JUMP', '#b9b8b1', 'PULO'], ['FIRE', '#d03b3b', 'M1']]
    .filter(([k], i) => i < 4 || k === 'FIRE' || m.keys.some(v => v & KBIT[k]));
  const H = lanes.length * (LH + GAP) + 2;
  const X = i => GUT + i / (n - 1) * (W - GUT - pad), cw = (W - GUT - pad) / (n - 1);
  const svg = document.createElementNS(NS, 'svg'); svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.setAttribute('width', '100%');
  const held = lanes.map(([k, , lab]) => (lab || k) + ' ' + m.keys.filter(v => v & KBIT[k]).length).join(', ');
  svg.setAttribute('role', 'img'); svg.setAttribute('aria-label', `Teclas nos 750 ms antes do tiro (ticks apertados): ${held}`);
  const add = (tag, a) => { const e = document.createElementNS(NS, tag); for (const k in a) e.setAttribute(k, a[k]); svg.append(e); return e; };
  lanes.forEach(([k, col, lab], li) => {
    const y = 1 + li * (LH + GAP);
    const t = add('text', { x: GUT - 6, y: y + LH - 0.5, fill: '#85847e', 'font-size': 9, 'text-anchor': 'end', 'font-family': 'ui-monospace, monospace' });
    t.textContent = lab || k;
    add('rect', { x: GUT, y, width: W - GUT - pad, height: LH, rx: 2, fill: 'rgba(255,255,255,0.05)' });
    // junta ticks seguidos num retângulo só
    for (let i = 0; i < n; i++) {
      if (!(m.keys[i] & KBIT[k])) continue;
      let j = i; while (j + 1 < n && (m.keys[j + 1] & KBIT[k])) j++;
      const x0 = Math.max(GUT, X(i) - cw / 2), x1 = Math.min(W - pad, X(j) + cw / 2);
      add('rect', { x: x0, y, width: Math.max(2, x1 - x0), height: LH, rx: 2, fill: col });
      i = j;
    }
  });
  add('line', { x1: X(n - 1), x2: X(n - 1), y1: 0, y2: H, stroke: SEV_HEX[m.sev], 'stroke-width': 1.5 });
  box.replaceChildren(svg);
  if (KEYS_EST) { const note = mk('p', 'est-note', 'Teclas estimadas pelo movimento: esta demo não grava os botões.'); note.title = EST_TIP; box.append(note); }
  box.hidden = false;
}
function nextMistake(dir = 1, via = 'pointer') {
  const items = currentList().length ? currentList() : mine;
  if (!items.length) return;
  let k = activeMistake ? items.indexOf(activeMistake) : -1;
  k = (k + dir + items.length) % items.length;
  playMistake(items[k], { via });
}
$('mcNext').addEventListener('click', () => nextMistake(1));
$('mcAgain').addEventListener('click', () => activeMistake && playMistake(activeMistake));
$('mcOutside').addEventListener('click', () => { hideCard(); setCam('duel'); });
$('mcPip').addEventListener('click', () => setPip(!pipOn));
$('pipClose').addEventListener('click', () => setPip(false));
$('mcClose').addEventListener('click', () => { hideCard(); setPlaying(true); activeMistake = null; });

// ------------------------------------------------------------------ teclado (nunca anima)
addEventListener('keydown', e => {
  if ((e.target.closest?.('input, select, textarea') && e.key !== 'Escape') || e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key;
  if (cam === 'fly' && 'wasdeq'.includes(k.toLowerCase()) && k.length === 1) { flyKeys.add(k.toLowerCase()); return; }
  if (cam === 'fly' && k === 'Shift') { flyKeys.add('shift'); return; }
  if (k === ' ') { e.preventDefault(); $('play').click(); }
  else if (k === 'ArrowLeft') { e.preventDefault(); seek(tick - (e.shiftKey ? STEP : 320)); }
  else if (k === 'ArrowRight') { e.preventDefault(); seek(tick + (e.shiftKey ? STEP : 320)); }
  else if (k === '[') $('prevRound').click();
  else if (k === ']') $('nextRound').click();
  else if (k === 'e' || k === 'E') nextMistake(e.shiftKey ? -1 : 1, 'keyboard');
  else if (/^[0-9]$/.test(k)) setPov(slots[(+k + 9) % 10]);            // 1–5 TR, 6–0 CT
  else if (k === 'q' || k === 'Q') cyclePov(-1);
  else if (k === 'r' || k === 'R') cyclePov(1);
  else if (k === 'c' || k === 'C') setCam(CAMS[(CAMS.indexOf(cam) + (e.shiftKey ? CAMS.length - 1 : 1)) % CAMS.length], false);
  else if (k === 'l' || k === 'L') setSetting('roster', !rosterOn);   // Tab fica para navegar com o teclado
  else if (k === '?') toggleHelp();
  else if (k === 'v' || k === 'V') setPip(!pipOn);
  else if (k === 'm' || k === 'M') setSetting('radar', !settings.radar);
  else if (k === 'x' || k === 'X') setXray(!xray);
  else if (k === 'g' || k === 'G') setNades(!showNades);
  else if (k === 'Escape') {
    if ($('help').classList.contains('on')) toggleHelp(false);
    else if ($('demos').classList.contains('on')) toggleDemos(false);
    else if (document.body.classList.contains('more-on')) toggleMore(false);
    else if ($('settings').classList.contains('on')) toggleSettings(false);
    else if (pipOn) setPip(false);
    else { hideCard(); togglePanel(false); }
  }
});

// ------------------------------------------------------------------ duelo e visão do adversário (CS-37)
// Adversário: no erro aberto, o `opp` dele (vítima do dano ou inimigo mais perto da mira, calculado no Python);
// fora disso, o inimigo vivo mais perto da mira do jogador da câmera (≤ 60°), revisto a cada 0,5 s para não piscar.
let oppCache = { i: -1, at: -1e9 };
const isAliveIdx = i => i >= 0 && players[i].s.present && players[i].s.alive;
function currentOpponent(ps) {
  if (activeDuel && (pov === activeDuel.a || pov === activeDuel.b) && tick >= activeDuel.t0 - 128 && tick <= activeDuel.t1 + 64)
    return pov === activeDuel.a ? activeDuel.b : activeDuel.a;
  if (activeMistake && activeMistake.p === pov && activeMistake.opp >= 0 && tick <= activeMistake.t + 64) return activeMistake.opp;
  if (isAliveIdx(oppCache.i) && players[oppCache.i].s.ct !== ps.ct && Math.abs(tick - oppCache.at) < 32) return oppCache.i;
  const eye = eyeOf(ps, new THREE.Vector3()), aim = dirOf(ps, new THREE.Vector3()), v = new THREE.Vector3();
  let best = -1, bestCos = Math.cos(60 * Math.PI / 180), near = -1, nd = Infinity;
  for (const pl of players) {
    const s = pl.s; if (pl.i === pov || !s.present || !s.alive || s.ct === ps.ct) continue;
    eyeOf(s, v).sub(eye); const d = v.length(); if (d < 1e-3) continue;
    const c = v.dot(aim) / d;
    if (c > bestCos) { bestCos = c; best = pl.i; }
    if (d < nd) { nd = d; near = pl.i; }
  }
  oppCache = { i: best >= 0 ? best : near, at: tick };
  return oppCache.i;
}
// Câmera de duelo: atrás e acima do jogador, apontada para entre ele e o adversário — os dois no mesmo quadro,
// você em primeiro plano. (De lado não funciona em duelo longo: para caber os dois a câmera ia parar dentro de parede.)
const _dA = new THREE.Vector3(), _dB = new THREE.Vector3(), _dT = new THREE.Vector3(), _dW = new THREE.Vector3();
function freeDist(from, dir, max) {
  if (!mapMesh || !mapMesh.geometry.boundsTree) return max;
  rc.set(from, dir); rc.far = max;
  const h = rc.intersectObject(mapMesh, false)[0];
  return h ? h.distance : max;
}
function placeDuel(ps) {
  const o = currentOpponent(ps);
  if (o < 0) { placeThird(ps); return; }
  eyeOf(ps, _dA); eyeOf(players[o].s, _dB);
  const ab = v1.copy(_dB).sub(_dA); ab.y = 0;
  const len = ab.length(); if (len < 1e-3) { placeThird(ps); return; }
  ab.divideScalar(len);
  const side = v2.set(-ab.z, 0, ab.x);                           // à direita do jogador, olhando para o adversário
  const back = Math.min(3.2, 1.4 + len * 0.08), up = Math.min(2.2, 0.9 + len * 0.05);
  const dir = _dW.copy(ab).multiplyScalar(-back).addScaledVector(side, 0.45); dir.y = up;
  const want = dir.length(); dir.divideScalar(want);
  camera.position.copy(_dA).addScaledVector(dir, Math.max(0.3, freeDist(_dA, dir, want) - 0.15));
  camera.lookAt(_dT.copy(_dA).lerp(_dB, 0.55));
}
// Visão do adversário: segunda câmera desenhada num canto (viewport/scissor no mesmo renderer).
const pipCam = new THREE.PerspectiveCamera(74, 16 / 9, 0.02, 600);
let pipOn = false, pipIdx = -1;
function setPip(v) {
  pipOn = v; $('pip').classList.toggle('on', v); $('mcPip').setAttribute('aria-pressed', v);
}
function pipRect() {
  const r = $('pip').getBoundingClientRect(), sr = stage.getBoundingClientRect();
  return { x: r.left - sr.left, y: sr.bottom - r.bottom, w: r.width, h: r.height };
}
function renderPip() {
  if (!pipOn || pipIdx < 0) return;
  const s = players[pipIdx].s; if (!s.present) return;
  const { x, y, w, h } = pipRect(); if (w < 10 || h < 10) return;
  eyeOf(s, pipCam.position); pipCam.lookAt(v1.copy(pipCam.position).add(dirOf(s, v2)));
  pipCam.fov = camera.fov; pipCam.aspect = w / h; pipCam.updateProjectionMatrix();
  const g = players[pipIdx].grp, was = g.visible; g.visible = false;     // não ver o próprio corpo por dentro
  renderer.setScissorTest(true); renderer.setScissor(x, y, w, h); renderer.setViewport(x, y, w, h);
  renderer.render(scene, pipCam);
  renderer.setScissorTest(false); renderer.setViewport(0, 0, stage.clientWidth, stage.clientHeight);
  g.visible = was;
}

// ------------------------------------------------------------------ radar 2D (CS-38)
// Fundo = o próprio mapa visto de cima por uma câmera ortográfica, renderizado uma vez para uma textura e copiado
// para um canvas 2D. A câmera fica 1,6 (160 u) acima do jogador mais alto da partida: telhados acima disso não entram,
// então dá para ver os corredores. Pontos, mira, smokes e fogo são desenhados por cima a cada frame (canvas 2D).
const RADAR_PX = 512;
let radarBg = null, radarView = null;          // radarView: centro/meia-largura na cena (x, z) do quadrado do radar
function buildRadarBg() {
  if (radarBg) return;
  mapBox ||= computeMapBox();
  const c = mapBox.getCenter(new THREE.Vector3()), sz = mapBox.getSize(new THREE.Vector3());
  const half = Math.max(sz.x, sz.z) / 2 * 1.08;
  radarView = { cx: c.x, cz: c.z, half };
  const top = mapBox.max.y + 1.6;
  const oc = new THREE.OrthographicCamera(-half, half, half, -half, 0.01, top - mapBox.min.y + 30);
  oc.up.set(0, 0, -1); oc.position.set(c.x, top, c.z); oc.lookAt(c.x, mapBox.min.y - 10, c.z);
  const rt = new THREE.WebGLRenderTarget(RADAR_PX, RADAR_PX, { colorSpace: THREE.SRGBColorSpace });
  const hidden = [];
  for (const o of [nadeGroup, fxGroup, tracers, impacts, ...players.map(p => p.grp)]) { hidden.push([o, o.visible]); o.visible = false; }
  const fog = scene.fog, bg = scene.background, cc = renderer.getClearColor(new THREE.Color()), ca = renderer.getClearAlpha();
  scene.fog = null; scene.background = null; renderer.setClearColor(0x000000, 0);      // sem céu: onde não há mapa fica transparente
  renderer.setRenderTarget(rt); renderer.render(scene, oc); renderer.setRenderTarget(null);
  scene.fog = fog; scene.background = bg; renderer.setClearColor(cc, ca); for (const [o, v] of hidden) o.visible = v;
  const px = new Uint8Array(RADAR_PX * RADAR_PX * 4);
  renderer.readRenderTargetPixels(rt, 0, 0, RADAR_PX, RADAR_PX, px);
  rt.dispose();
  const img = new ImageData(RADAR_PX, RADAR_PX);
  for (let y = 0; y < RADAR_PX; y++) img.data.set(px.subarray((RADAR_PX - 1 - y) * RADAR_PX * 4, (RADAR_PX - y) * RADAR_PX * 4), y * RADAR_PX * 4);   // WebGL lê de baixo para cima
  const raw0 = document.createElement('canvas'); raw0.width = raw0.height = RADAR_PX; raw0.getContext('2d').putImageData(img, 0, 0);
  radarBg = document.createElement('canvas'); radarBg.width = radarBg.height = RADAR_PX;
  const g = radarBg.getContext('2d');
  g.fillStyle = '#101114'; g.fillRect(0, 0, RADAR_PX, RADAR_PX);
  g.filter = 'saturate(0.55) brightness(0.72) contrast(1.1)'; g.drawImage(raw0, 0, 0); g.filter = 'none';
}
/** Cena (x, z) → pixel do radar (0..1 do lado). */
function radarUV(x, z) { const v = radarView; return [(x - (v.cx - v.half)) / (2 * v.half), (z - (v.cz - v.half)) / (2 * v.half)]; }
const radarCv = $('radar'), rctx = radarCv.getContext('2d');
let radarDots = [];
function drawRadar() {
  if (!settings.radar || !radarBg) return;
  const dpr = Math.min(devicePixelRatio || 1, 2), W = radarCv.clientWidth;
  if (radarCv.width !== Math.round(W * dpr)) { radarCv.width = radarCv.height = Math.round(W * dpr); }
  const R = radarCv.width, k = R;
  rctx.drawImage(radarBg, 0, 0, R, R);
  // smokes e fogo ativos
  if (showNades) for (const e of effects) {
    if (e.type !== 'smoke' && e.type !== 'fire' || tick < e.t0 || tick > e.t1) continue;
    const [u, w] = radarUV(e.mesh.position.x, e.mesh.position.z), r = (e.type === 'smoke' ? 1.44 : 1.25) / (2 * radarView.half) * k;
    rctx.beginPath(); rctx.arc(u * k, w * k, r, 0, Math.PI * 2);
    rctx.fillStyle = e.type === 'smoke' ? 'rgba(220,224,230,0.55)' : 'rgba(255,122,26,0.45)'; rctx.fill();
  }
  // jogadores: mortos com X, vivos com ponto + traço da mira; mais claro = mais alto (andares)
  const yr = Math.max(0.5, mapBox.max.y - mapBox.min.y);
  radarDots = [];
  const order = [...players].sort((a, b) => (a.i === pov) - (b.i === pov));   // o da câmera por cima
  for (const pl of order) {
    const s = pl.s; if (!s.present) continue;
    const [u, w] = radarUV(s.x * S, -s.y * S), x = u * k, y = w * k;
    const col = s.ct ? '#6aa6e8' : '#e3a53c', d = 4.2 * dpr;
    if (!s.alive) {
      rctx.strokeStyle = 'rgba(239,139,139,0.8)'; rctx.lineWidth = 1.6 * dpr; rctx.beginPath();
      rctx.moveTo(x - 3 * dpr, y - 3 * dpr); rctx.lineTo(x + 3 * dpr, y + 3 * dpr); rctx.moveTo(x + 3 * dpr, y - 3 * dpr); rctx.lineTo(x - 3 * dpr, y + 3 * dpr); rctx.stroke();
      continue;
    }
    const h = Math.max(0, Math.min(1, (s.z * S - mapBox.min.y) / yr));
    rctx.strokeStyle = col; rctx.lineWidth = 1.6 * dpr; rctx.beginPath();
    rctx.moveTo(x, y); rctx.lineTo(x + Math.cos(s.yaw) * 11 * dpr, y - Math.sin(s.yaw) * 11 * dpr); rctx.stroke();
    rctx.beginPath(); rctx.arc(x, y, d, 0, Math.PI * 2); rctx.fillStyle = col; rctx.fill();
    rctx.lineWidth = (pl.i === pov ? 2.2 : 1.2) * dpr;
    rctx.strokeStyle = pl.i === pov ? '#ffffff' : `rgba(${Math.round(40 + 215 * h)},${Math.round(40 + 215 * h)},${Math.round(40 + 215 * h)},0.9)`;
    rctx.stroke();
    radarDots.push([pl.i, x / dpr, y / dpr]);
  }
}
radarCv.addEventListener('click', e => {
  if (!radarView) return;
  const r = radarCv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  let best = -1, bd = 10;
  for (const [i, dx, dy] of radarDots) { const d = Math.hypot(dx - x, dy - y); if (d < bd) { bd = d; best = i; } }
  if (best >= 0) { setPov(best); return; }
  // fundo: leva a câmera "Órbita" para aquele ponto do mapa
  const sx = radarView.cx - radarView.half + x / r.width * 2 * radarView.half, sz = radarView.cz - radarView.half + y / r.height * 2 * radarView.half;
  const target = new THREE.Vector3(sx, (mapBox.min.y + mapBox.max.y) / 2, sz);
  if (cam !== 'free') setCam('free', false);
  flyTo(target, target.clone().add(new THREE.Vector3(0, 9, 7)), true);
});

// ------------------------------------------------------------------ seguir ao morrer (CS-35)
// Só tocando para frente e fora do "Meus erros". A troca vem 1,5 s depois da morte (dá para ver a morte);
// voltar na linha do tempo ou trocar de jogador à mão cancela.
const FOLLOW_DELAY = 96;
let followPending = null, prevPovAlive = null, prevPov = -1, prevTickF = 0;
function checkFollow(ps) {
  const alive = ps.present && ps.alive;
  if (pov !== prevPov || tick < prevTickF) { followPending = null; prevPovAlive = alive; prevPov = pov; prevTickF = tick; return; }
  if (playing && !activeMistake && !activeDuel && settings.follow !== 'stay' && prevPovAlive && ps.present && !ps.alive) {
    const k = killsSorted.findLast?.(e => e.v === pov && e.t <= tick + 1) ?? [...killsSorted].reverse().find(e => e.v === pov && e.t <= tick + 1);
    followPending = { at: (k ? k.t : tick) + FOLLOW_DELAY, killer: k && k.a !== pov ? k.a : -1, team: ps.ct };
  }
  if (followPending && (tick < followPending.at - FOLLOW_DELAY - 2)) followPending = null;
  if (followPending && playing && tick >= followPending.at) {
    const f = followPending; followPending = null;
    const isAlive = i => i >= 0 && players[i].s.present && players[i].s.alive;
    let next = settings.follow === 'killer' && isAlive(f.killer) ? f.killer : -1;
    if (next < 0) next = slots.find(i => i >= 0 && i !== pov && isAlive(i) && players[i].s.ct === f.team) ?? -1;
    if (next >= 0) { setPov(next); prevPov = pov; }
  }
  prevPovAlive = alive; prevTickF = tick;
}

// ------------------------------------------------------------------ clicar no jogador para ver (CS-35)
// O mais perto do clique (até 40 px) do segmento pé→cabeça projetado na tela; arrastar a câmera não conta.
const PICK_PX = 40;
function pickPlayer(cx, cy) {
  let best = -1, bd = PICK_PX;
  for (const pl of players) {
    const sc = pl.scr; if (!sc || !sc.vis) continue;
    const dx = sc.hx - sc.fx, dy = sc.hy - sc.fy, L2 = dx * dx + dy * dy || 1;
    const u = Math.max(0, Math.min(1, ((cx - sc.fx) * dx + (cy - sc.fy) * dy) / L2));
    const d = Math.hypot(cx - (sc.fx + dx * u), cy - (sc.fy + dy * u));
    if (d < bd) { bd = d; best = pl.i; }
  }
  return best;
}
{
  const cv = renderer.domElement; let down = null;
  const local = e => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  cv.addEventListener('pointerdown', e => { down = local(e); });
  cv.addEventListener('pointerup', e => {
    if (!down) return; const [x, y] = local(e), moved = Math.hypot(x - down[0], y - down[1]); down = null;
    if (moved > 5) return;
    const i = pickPlayer(x, y);
    if (i >= 0 && i !== pov) setPov(i);
  });
  if (matchMedia('(hover: hover) and (pointer: fine)').matches) {
    cv.addEventListener('pointermove', e => { if (e.buttons) return; const [x, y] = local(e); cv.style.cursor = pickPlayer(x, y) >= 0 ? 'pointer' : ''; });
  }
}

// ------------------------------------------------------------------ quadro a quadro
const sv = {}, v1 = new THREE.Vector3(), v2 = new THREE.Vector3();
let lastKfKey = '', lastSec = -1;
function update() {
  // jogadores
  let aliveT = 0, aliveCT = 0;
  const W = stage.clientWidth, H = stage.clientHeight;
  const dtAnim = Math.max(0, Math.min(0.25, (tick - lastAnimTick) / 64)); lastAnimTick = tick;
  for (const pl of players) {
    const s = stateAt(pl.i, tick, pl.s);
    const show = s.present && s.alive;
    if (show) { s.ct ? aliveCT++ : aliveT++; }
    const hidePov = cam === 'pov' && pl.i === pov;
    pl.grp.visible = show && !hidePov;
    if (show) {
      toV(s.x, s.y, s.z, pl.grp.position);
      pl.grp.rotation.y = s.yaw;
      pl.body.scale.y = 1 - 0.25 * s.duck; pl.body.position.y = 0.36 * (1 - 0.25 * s.duck);
      pl.mat.color.copy(s.ct ? COL_CT : COL_T);
      pl.mat.emissive.set(pl.i === pov ? '#3b3b3b' : '#000000');
      if (pl.agents && !hidePov) {
        const on = s.ct ? pl.agents.ct : pl.agents.t, off = s.ct ? pl.agents.t : pl.agents.ct;
        on.inner.visible = true; off.inner.visible = false;
        const p0 = stateAt(pl.i, tick - 4, pl.prev);          // direção do movimento: posição 4 ticks antes
        let vx = 0, vy = 0;
        if (p0.present && p0.alive) {
          const dx = s.x - p0.x, dy = s.y - p0.y, d = Math.hypot(dx, dy);
          if (d > 0.5) { vx = dx / d * s.speed; vy = dy / d * s.speed; }
        }
        const wname = s.weapon >= 0 ? meta.weapons[s.weapon] : '';
        poseAgent(on, s, vx, vy, (meta.weapon_kind || {})[wname] || 'rifle', dtAnim);
        const em = pl.i === pov ? 0.18 : 0;
        if (on.lastEm !== em) { for (const m of on.mats) m.emissive?.setScalar(em); on.lastEm = em; }
      }
    }
    // rótulo (e posição na tela para o clique, CS-35)
    pl.scr = pl.scr || {}; pl.scr.vis = false;
    if (show && !hidePov && !(cam === 'third' && pl.i === pov)) {
      toV(s.x, s.y, s.z, v2).project(camera);
      pl.scr.fx = (v2.x * 0.5 + 0.5) * W; pl.scr.fy = (-v2.y * 0.5 + 0.5) * H;
      eyeOf(s, v1).y += 0.2; v1.project(camera);
      pl.scr.hx = (v1.x * 0.5 + 0.5) * W; pl.scr.hy = (-v1.y * 0.5 + 0.5) * H;
      pl.scr.vis = v1.z < 1 && v2.z < 1 && Math.abs(v1.x) < 1.05 && Math.abs(v1.y) < 1.05;
      const vis = v1.z < 1 && Math.abs(v1.x) < 1.1 && Math.abs(v1.y) < 1.1;
      const dist = camera.position.distanceTo(eyeOf(s, v2));
      if (vis && (xray || dist < 35 || cam !== 'pov')) {
        pl.lbl.style.display = 'block';
        pl.lbl.style.transform = `translate(${(v1.x * 0.5 + 0.5) * W}px, ${(-v1.y * 0.5 + 0.5) * H}px) translate(-50%, -100%)`;
        pl.lbl.className = 'lbl ' + (s.ct ? 'ct' : 't') + (pl.focus ? ' focus' : '');
        pl.lbl.lastChild.textContent = s.hp > 0 ? String(s.hp) : '';
      } else pl.lbl.style.display = 'none';
    } else pl.lbl.style.display = 'none';
  }
  // câmera
  let ps = stateAt(pov, tick, sv);
  checkFollow(ps);
  ps = stateAt(pov, tick, sv);                          // pode ter trocado de jogador agora
  if (cam === 'pov' && ps.present) {
    eyeOf(ps, camera.position);
    camera.lookAt(v1.copy(camera.position).add(dirOf(ps, v2)));
  } else if (cam === 'third' && ps.present) {
    placeThird(ps);
  } else if (cam === 'duel' && ps.present) {
    placeDuel(ps);
  } else if (cam === 'top' && ps.present && !fly) {
    const p = toV(ps.x, ps.y, ps.z, v1);
    controls.target.copy(p); camera.position.set(p.x, p.y + 22, p.z + 0.01);
  }
  // visão do adversário (CS-37)
  if (pipOn) {
    const o = ps.present ? currentOpponent(ps) : -1;
    if (o !== pipIdx) { pipIdx = o; $('pipName').textContent = o >= 0 ? `Visão de ${meta.players[o].name}` : 'Sem adversário à vista'; }
  }
  // arma na mão (só na visão do jogador, vivo)
  const zf = scopeFov(ps); paintScope(zf);
  vmOn = !!VM && cam === 'pov' && ps.present && ps.alive && !zf;
  if (vmOn) updateViewmodel(ps, dtAnim);
  paintDuelBar();
  paintListTime();
  paintCoach();
  paintGhost(dtAnim);
  // HUD
  if (ps.present) paintKeys(pov, tick);
  if (ps.present) {
    $('hudName').textContent = meta.players[pov].name;
    $('hudHp').textContent = ps.alive ? ps.hp : 'morto';
    const wname = ps.weapon >= 0 ? meta.weapons[ps.weapon] : '';
    $('hudW').textContent = wname;
    const vmax = meta.weapon_max_speed[wname] || 250, lim = Math.floor(vmax * meta.accurate_ratio);
    const spd = Math.round(ps.speed), bad = spd > lim;
    $('spVal').textContent = `${spd} u/s`; $('spVal').className = 'val ' + (bad ? 'bad' : 'ok');
    $('spFill').style.transform = `scaleX(${Math.min(1, spd / 260)})`; $('spFill').className = 'fill' + (bad ? ' bad' : '');
    $('spMark').style.left = `${lim / 260 * 100}%`; $('spLim').textContent = `preciso até ${lim}`; $('spMax').textContent = '260';
  }
  paintShots();
  updateNades(tick);
  // placar e relógio
  const rd = roundAt(tick);
  const [us, them] = score(tick);
  const side = rd ? roundSide[rounds.indexOf(rd)] : 0;   // lado do ★ neste round (2 = TR, 3 = CT)
  $('scT').textContent = side === 2 ? us : them; $('scCT').textContent = side === 2 ? them : us;
  $('scTBox').classList.toggle('me', side === 2); $('scCTBox').classList.toggle('me', side === 3);
  if (rd) {
    $('roundLbl').textContent = `Round ${rd.n} de ${rounds.length}`;
    const el = (tick - rd.start) / 64;
    $('clock').textContent = el < 0 ? fmtClock(-el) : fmtClock(Math.max(0, 115 - el));
    roundBtns.forEach((b, k) => { const cur = rounds[k] === rd; if ((b.getAttribute('aria-current') === 'true') !== cur) b.setAttribute('aria-current', cur); });
  }
  const sec = Math.floor((tick - T0) / 64);
  if (sec !== lastSec) { lastSec = sec; $('tclock').textContent = `${fmtClock(sec)} / ${fmtClock((T1 - T0) / 64)}`; }
  // kill feed (últimos 5 s)
  const kf = meta.kills.filter(k => k.t <= tick && k.t > tick - 320).slice(-5);
  const key = kf.map(k => k.t).join(',');
  if (key !== lastKfKey) {
    lastKfKey = key;
    $('killfeed').replaceChildren(...kf.map(k => {
      const a = meta.players[k.a], v = meta.players[k.v];
      const sa = k.a >= 0 ? stateAt(k.a, k.t - 1, {}) : null, svv = k.v >= 0 ? stateAt(k.v, k.t - 1, {}) : null;
      const row = mk('div', 'kf glass' + (meta.focus.includes(k.a) || meta.focus.includes(k.v) ? ' me' : ''));
      row.append(mk('span', sa?.ct ? 'ct' : 't', a ? a.name : 'mundo'), mk('span', 'w', k.w + (k.hs ? ' ◎' : '')), mk('span', svv?.ct ? 'ct' : 't', v ? v.name : '?'));
      return row;
    }));
  }
  paintRoster();
  drawRadar();
  // timeline
  $('prog').style.transform = `scaleX(${(tick - T0) / (T1 - T0)})`;
  $('head').style.left = pct(tick) + '%';
}
function upperBound(a, x) { let lo = 0, hi = a.length; while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] <= x) lo = m + 1; else hi = m; } return lo; }

// traçantes (TR_LIFE ticks) e marcas de impacto (até 2 s) dos tiros até o tick atual; o jogador da câmera em amarelo,
// os outros na cor do time (CS-61)
const TR_COL = { pov: [1, 0.86, 0.32], t: [1, 0.78, 0.5], ct: [0.62, 0.8, 1] };
// 4 = tiro do jogador da câmera que parou no mapa (CS-63): bolinha vermelha por 4 s; no jogador continua o X
const IMP_COL = { 1: [0.96, 0.94, 0.86], 2: [1, 0.42, 0.24], 3: [1, 0.16, 0.16], 4: [1, 0.12, 0.12] };
const IMP_LIFE = { 1: IMP_WALL, 2: IMP_HIT, 3: IMP_HIT, 4: IMP_MINE }, IMP_SIZE = { 1: 11, 2: 18, 3: 22, 4: 12 };
function paintShots() {
  let n = 0, m = 0;
  for (let i = upperBound(shotTicks, tick) - 1; i >= 0 && shotTicks[i] > tick - IMP_MINE; i--) {
    const age = tick - shotTicks[i], mine = meta.shots[i][1] === pov;
    if (age >= IMP_WALL && !mine) continue;
    if (age < TR_LIFE && n < MAX_TR) {
      const g = shotGeom(i);
      if (g) {
        const c = meta.shots[i][1] === pov ? TR_COL.pov : g.team ? TR_COL.ct : TR_COL.t;
        trA.array.set(g.a, n * 3); trB.array.set(g.b, n * 3); trC.array.set([...c, 1 - age / TR_LIFE], n * 4); n++;
      }
    }
    if (m < MAX_IMP) {
      const g = trLen.get(i) || (age < TR_LIFE ? null : shotGeom(i));
      const k = g && g.kind === 1 && mine ? 4 : g ? g.kind : 0;
      if (k && age < IMP_LIFE[k]) {
        const fade = Math.min(1, (IMP_LIFE[k] - age) / 32);
        const pop = (k === 2 || k === 3) && age < 8 ? 1.5 - age / 16 : 1;      // acerto aparece maior e encolhe (~120 ms)
        impP.array.set(g.p, m * 3); impC.array.set([...IMP_COL[k], fade], m * 4);
        impK.array.set([k, IMP_SIZE[k] * pop], m * 2); m++;
      }
    }
  }
  trGeo.instanceCount = n;
  for (const a of [trA, trB, trC]) { a.clearUpdateRanges(); a.addUpdateRange(0, n * a.itemSize); a.needsUpdate = true; }
  impGeo.setDrawRange(0, m);
  for (const a of [impP, impC, impK]) { a.clearUpdateRanges(); a.addUpdateRange(0, m * a.itemSize); a.needsUpdate = true; }
}

// scope (CS-62): FOV de cada nível de zoom (horizontal em 4:3, como o fov) das armas com luneta; com um nível só é a
// luneta da AUG / SG 553 (ponto vermelho). Só na Visão, com o jogador vivo mirando; sem arma na mão e sem a mira normal
const SCOPE = { 'AWP': [40, 10], 'SSG 08': [40, 15], 'G3SG1': [40, 15], 'SCAR-20': [40, 15], 'AUG': [45], 'SG 553': [45] };
let scopeKey = '';
function scopeFov(ps) {
  const zl = ps.present && ps.alive && ps.zoom > 0 && ps.weapon >= 0 ? SCOPE[meta.weapons[ps.weapon]] : null;
  return cam === 'pov' && zl ? [zl[Math.min(ps.zoom, zl.length) - 1], zl.length] : null;
}
function paintScope(z) {
  const k = z ? z.join('|') : '';
  if (k === scopeKey) return;
  scopeKey = k;
  camera.fov = vfovOf(z ? z[0] : +settings.fov); camera.updateProjectionMatrix();
  document.body.classList.toggle('scoped', !!z); $('scope').classList.toggle('dot', !!z && z[1] === 1);
}

// ------------------------------------------------------------------ laço
function resize() {
  const w = stage.clientWidth, h = stage.clientHeight;
  renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix();
  vmCam.aspect = w / h; vmCam.updateProjectionMatrix();
  renderer.getDrawingBufferSize(trUni.uRes.value); trUni.uRes.value.multiplyScalar(0.5);   // meia tela em px do buffer
  trUni.uPR.value = renderer.getPixelRatio(); trUni.uWidth.value = TR_WIDTH * renderer.getPixelRatio();
}
new ResizeObserver(resize).observe(stage); resize();
const barEl = $('bar');
new ResizeObserver(() => document.body.style.setProperty('--dock', barEl.offsetHeight + 'px')).observe(barEl);
const ease = t => t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
function loop(now) {
  requestAnimationFrame(loop);
  const dt = lastNow ? Math.min(0.1, (now - lastNow) / 1000) : 0; lastNow = now;
  if (playing) {
    tick += dt * 64 * rate;                               // a velocidade só muda pelos botões (CS-57)
    if (activeMistake && !mistakeReached && tick >= activeMistake.t) {
      tick = activeMistake.t; mistakeReached = true; setPlaying(false); showCard(activeMistake);
    }
    if (tick >= T1) { tick = T1; setPlaying(false); }
  }
  if (fly) {
    const k = Math.min(1, (now - fly.t0) / fly.ms), e = ease(k);
    controls.target.lerpVectors(fly.fT, fly.tT, e); camera.position.lerpVectors(fly.fC, fly.tC, e);
    if (k >= 1) fly = null;
  }
  if (cam === 'free' || cam === 'map') controls.update();
  if (cam === 'fly') stepFly(dt);
  update();
  if (cam === 'top') camera.lookAt(controls.target);   // de cima: sem OrbitControls, orienta à mão
  renderer.render(scene, camera);
  if (vmOn && vm) {                                   // arma na mão por cima, com o próprio z-buffer
    renderer.autoClear = false; renderer.clearDepth(); renderer.render(vmScene, vmCam); renderer.autoClear = true;
  }
  renderPip();
}

// gancho para testes automáticos e para depurar no console
window.cs2coach = { seek, get tick() { return tick; }, get active() { return activeMistake; }, playMistake, get mistakes() { return mine; },
  grenades: nades, effects, setNades, setPip, get pipIdx() { return pipIdx; }, screenOf: i => ({ ...players[i].scr }), setSetting, get settings() { return settings; }, momentUrl, setPov, get pov() { return pov; }, get cam() { return cam; }, setCam, get slots() { return slots; }, tracerLens: () => [...trLen.entries()].filter(([, g]) => g).map(([i, g]) => [i, g.len, g.kind]),
  camFov: () => camera.fov,
  // primeiro (jogador, tick) com cada nível de zoom numa arma de 2 níveis (testes do scope, CS-62)
  findScoped: () => { const out = {}, s = {}; for (let f = 0; f < NF; f++) for (let p = 0; p < P; p++) { const t = T0 + f * STEP;
    stateAt(p, t, s); const zl = s.present && s.alive && s.weapon >= 0 && SCOPE[meta.weapons[s.weapon]];
    if (zl && zl.length === 2 && s.zoom && !out[s.zoom]) out[s.zoom] = [p, t + 8]; } return out; } };

for (const k of Object.keys(SET_DEFAULTS)) applySetting(k);
refreshPlayer(); playerReady = true;
ensureBVH(true);                                         // traçantes param na parede (CS-60); a 3ª pessoa usa a mesma
setCam(cam, false);
$('loading').classList.add('off');
if (params.get('errors') === '1') togglePanel(true);
requestAnimationFrame(loop);
