import * as THREE from 'three';

// A view cube in its own small canvas. It turns with the main camera; clicking a face, edge or corner
// asks for that view, and dragging it orbits. Axes start at the front-left-bottom corner, and the
// section plane, when on, is drawn through it.

const BAND = 0.2; // width of the edge and corner pieces, in cube units (the cube is 1 across)
const AXIS_COLORS = { x: '#d23c3c', y: '#2e9b45', z: '#2f6fd6' };
// label, outward normal, screen-up when looking at that face
const FACES = [
  ['FRONT', [0, -1, 0], [0, 0, 1]], ['BACK', [0, 1, 0], [0, 0, 1]],
  ['RIGHT', [1, 0, 0], [0, 0, 1]], ['LEFT', [-1, 0, 0], [0, 0, 1]],
  ['TOP', [0, 0, 1], [0, 1, 0]], ['BOTTOM', [0, 0, -1], [0, -1, 0]],
];
const V = (a) => new THREE.Vector3(...a);

function textTexture(text, color, size, font) {
  const c = document.createElement('canvas');
  c.width = c.height = size;
  const ctx = c.getContext('2d');
  let px = size * 0.23;
  ctx.font = `700 ${px}px ${font}`;
  const w = ctx.measureText(text).width;
  if (w > size * 0.76) { px *= (size * 0.76) / w; ctx.font = `700 ${px}px ${font}`; }
  ctx.fillStyle = color;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(text, size / 2, size / 2 + px * 0.05);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

function letterTexture(text, color) {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const ctx = c.getContext('2d');
  ctx.font = '800 44px system-ui, sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.lineWidth = 8;
  ctx.strokeStyle = 'rgba(255,255,255,.9)';
  ctx.strokeText(text, 32, 34);
  ctx.fillStyle = color;
  ctx.fillText(text, 32, 34);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export function regionName(d) {
  return [d.y < 0 ? 'Front' : d.y > 0 ? 'Back' : '', d.x < 0 ? 'Left' : d.x > 0 ? 'Right' : '',
    d.z > 0 ? 'Top' : d.z < 0 ? 'Bottom' : ''].filter(Boolean).join(' ');
}

export class NavCube {
  constructor(canvas, { onPick, onOrbit }) {
    this.canvas = canvas;
    this.onPick = onPick;
    this.onOrbit = onOrbit;
    const dark = matchMedia('(prefers-color-scheme: dark)').matches;
    this.palette = dark
      ? { face: 0x666a73, band: 0x50535b, text: '#f2f2f5', line: 0x9a9ea8, hover: 0xd9731a }
      : { face: 0xf7f8fa, band: 0xdfe2e7, text: '#3b4048', line: 0x9aa0a8, hover: 0xf2a05a };
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    this.renderer.setPixelRatio(window.devicePixelRatio);
    this.scene = new THREE.Scene();
    const s = 1.12;
    this.camera = new THREE.OrthographicCamera(-s, s, s, -s, 0.1, 20);
    this.scene.add(this.camera, new THREE.HemisphereLight(0xffffff, 0xb4bac4, 2.5));
    const sun = new THREE.DirectionalLight(0xffffff, 1.3);
    sun.position.set(-0.6, 1, 2);
    this.camera.add(sun);
    this.pieces = [];
    this.buildCube();
    this.buildAxes();
    this.buildSection();
    this.raycaster = new THREE.Raycaster();
    this.hover = null;
    this.drag = null;
    this.resize();
    window.addEventListener('resize', () => this.resize());
    canvas.addEventListener('pointermove', (e) => this.pointerMove(e));
    canvas.addEventListener('pointerdown', (e) => this.pointerDown(e));
    canvas.addEventListener('pointerup', (e) => this.pointerUp(e));
    canvas.addEventListener('pointerleave', () => { if (!this.drag) this.setHover(null); });
    canvas.addEventListener('contextmenu', (e) => e.preventDefault());
  }

  resize() {
    this.renderer.setSize(this.canvas.clientWidth, this.canvas.clientHeight, false);
  }

  buildCube() {
    const { face, band, text, line } = this.palette;
    for (const x of [-1, 0, 1]) for (const y of [-1, 0, 1]) for (const z of [-1, 0, 1]) {
      const d = [x, y, z];
      const k = d.filter(Boolean).length;
      if (!k) continue;
      const size = d.map((c) => (c ? BAND : 1 - 2 * BAND));
      const mat = new THREE.MeshLambertMaterial({ color: k === 1 ? face : band });
      const m = new THREE.Mesh(new THREE.BoxGeometry(...size), mat);
      m.position.set(...d.map((c) => c * (0.5 - BAND / 2)));
      m.userData = { dir: V(d), base: mat.color.clone() };
      this.scene.add(m);
      this.pieces.push(m);
    }
    for (const [label, n, up] of FACES) {
      const N = V(n), U = V(up);
      const R = U.clone().cross(N);
      const tex = textTexture(label, text, 256, 'system-ui, -apple-system, "Segoe UI", sans-serif');
      const m = new THREE.Mesh(new THREE.PlaneGeometry(0.8, 0.8),
        new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false }));
      m.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(R, U, N));
      m.position.copy(N).multiplyScalar(0.503);
      this.scene.add(m);
    }
    this.scene.add(new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1)),
      new THREE.LineBasicMaterial({ color: line })));
  }

  buildAxes() {
    const o = new THREE.Vector3(-0.56, -0.56, -0.56);
    const len = 1.1;
    for (const name of ['x', 'y', 'z']) {
      const dir = V([name === 'x' ? 1 : 0, name === 'y' ? 1 : 0, name === 'z' ? 1 : 0]);
      const color = AXIS_COLORS[name];
      // Drawn twice: solid where in front of the cube, faint where the cube hides it.
      for (const ghost of [true, false]) {
        const mat = new THREE.MeshBasicMaterial({ color, transparent: ghost, opacity: ghost ? 0.2 : 1, depthTest: !ghost, depthWrite: !ghost });
        const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.024, 0.024, len, 8), mat);
        shaft.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
        shaft.position.copy(o).addScaledVector(dir, len / 2);
        const head = new THREE.Mesh(new THREE.ConeGeometry(0.065, 0.17, 14), mat);
        head.quaternion.copy(shaft.quaternion);
        head.position.copy(o).addScaledVector(dir, len + 0.085);
        shaft.renderOrder = head.renderOrder = ghost ? 5 : 6;
        this.scene.add(shaft, head);
      }
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: letterTexture(name.toUpperCase(), color), depthTest: false }));
      sprite.scale.setScalar(0.26);
      sprite.position.copy(o).addScaledVector(dir, len + 0.28);
      sprite.renderOrder = 7;
      this.scene.add(sprite);
    }
  }

  buildSection() {
    const g = new THREE.Group();
    g.visible = false;
    const w = 1.32;
    this.secPlane = new THREE.Mesh(new THREE.PlaneGeometry(w, w),
      new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.32, side: THREE.DoubleSide, depthTest: false, depthWrite: false }));
    const h = w / 2;
    this.secEdge = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints([V([-h, -h, 0]), V([h, -h, 0]), V([h, h, 0]), V([-h, h, 0])]),
      new THREE.LineBasicMaterial({ depthTest: false }));
    this.secArrow = new THREE.Mesh(new THREE.ConeGeometry(0.09, 0.24, 16), new THREE.MeshBasicMaterial({ depthTest: false }));
    this.secPlane.renderOrder = 3;
    this.secEdge.renderOrder = 4;
    this.secArrow.renderOrder = 4;
    g.add(this.secPlane, this.secEdge, this.secArrow);
    this.secGroup = g;
    this.scene.add(g);
  }

  // t runs 0..1 across the model's extent; the arrow points at the side that stays.
  setSection(axis, t, flip) {
    this.secGroup.visible = !!axis;
    if (!axis) return;
    const n = V([axis === 'x' ? 1 : 0, axis === 'y' ? 1 : 0, axis === 'z' ? 1 : 0]);
    const color = new THREE.Color(AXIS_COLORS[axis]);
    this.secPlane.material.color.copy(color);
    this.secEdge.material.color.copy(color);
    this.secArrow.material.color.copy(color);
    this.secGroup.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
    this.secGroup.position.copy(n).multiplyScalar(t - 0.5);
    this.secArrow.rotation.set(flip ? -Math.PI / 2 : Math.PI / 2, 0, 0);
    this.secArrow.position.set(0, 0, flip ? -0.16 : 0.16);
  }

  pickAt(e) {
    const r = this.canvas.getBoundingClientRect();
    const v = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(v, this.camera);
    return this.raycaster.intersectObjects(this.pieces, false)[0]?.object || null;
  }

  setHover(piece) {
    if (piece === this.hover) return;
    if (this.hover) this.hover.material.color.copy(this.hover.userData.base);
    this.hover = piece;
    if (piece) piece.material.color.setHex(this.palette.hover);
    this.canvas.title = piece ? `${regionName(piece.userData.dir)} view` : '';
    this.canvas.style.cursor = this.drag?.moved > 3 ? 'grabbing' : piece ? 'pointer' : 'grab';
  }

  pointerDown(e) {
    if (e.button !== 0) return;
    this.drag = { x: e.clientX, y: e.clientY, moved: 0 };
    this.canvas.setPointerCapture(e.pointerId);
  }

  pointerMove(e) {
    const d = this.drag;
    if (!d) { this.setHover(this.pickAt(e)); return; }
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    d.moved += Math.hypot(dx, dy);
    d.x = e.clientX;
    d.y = e.clientY;
    if (d.moved > 3) {
      this.setHover(null);
      this.canvas.style.cursor = 'grabbing';
      this.onOrbit(dx, dy);
    }
  }

  pointerUp(e) {
    const d = this.drag;
    this.drag = null;
    if (!d) return;
    if (d.moved <= 3) {
      const piece = this.pickAt(e);
      if (piece) this.onPick(piece.userData.dir.clone());
    }
    this.setHover(this.pickAt(e));
  }

  render(quaternion) {
    this.camera.quaternion.copy(quaternion);
    this.camera.position.set(0, 0, 5).applyQuaternion(quaternion);
    this.renderer.render(this.scene, this.camera);
  }
}
