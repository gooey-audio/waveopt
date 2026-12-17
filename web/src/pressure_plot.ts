// Directivity balloon about the guide's +Z axis. The outer mic track is at
// physical scale. Radius on the balloon encodes level, not distance.
import * as THREE from "three";
import { LineSegments2 } from "three/examples/jsm/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/examples/jsm/lines/LineSegmentsGeometry.js";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { mergeVertices } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { beamEdges, normalize, type FreqRow } from "./bem/convergence";
import { ARC_DISTANCE_M } from "./bem/pipeline";

export function pressureSlice(row: FreqRow, angles: number[], plane: "h" | "v") {
  const spl = plane === "h" ? row.spl_h : row.spl_v;
  const db = normalize(spl, angles);
  const [positive, negative] = beamEdges(db, angles);
  return { spl, db, step: angles[1] - angles[0], edges: [-negative, positive] };
}

type Slice = ReturnType<typeof pressureSlice>;
export interface Pattern { h: Slice; v: Slice }

// Reserve headroom for off-axis peaks. Keep the scale fixed across the sweep.
export const LEVELS = [-24, -18, -12, -6, 0, 6];
const colors = ["#454caa", "#3987e5", "#29d4d0", "#eee45e", "#ff7640", "#ff407c"].map(c => new THREE.Color(c));
const level = (db: number) => THREE.MathUtils.clamp(THREE.MathUtils.inverseLerp(LEVELS[0], LEVELS.at(-1)!, db), 0, 1);
export function pressureColor(db: number) {
  const x = level(db) * (colors.length - 1);
  const i = Math.min(colors.length - 2, Math.floor(x));
  return "#" + new THREE.Color().lerpColors(colors[i], colors[i + 1], x - i).getHexString();
}

const rad = THREE.MathUtils.degToRad;
const CAMERA_RADII = 4.15;
const EPS = 1e-7;

/** Unit direction from the mouth. Azimuth turns toward +X, elevation toward +Y. */
export function micDirection(azimuth: number, elevation: number) {
  const a = rad(azimuth), e = rad(elevation);
  return new THREE.Vector3(Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e));
}

// The solve samples each meridian uniformly from -180° to +180°. At a
// constant off-axis angle blend the two adjacent signed half-arcs in dB.
// Squared direction cosines preserve both cuts and meet smoothly at each.
function sample({ db, step }: Slice, angle: number) {
  const i = THREE.MathUtils.clamp((db.length - 1) / 2 + angle / step, 0, db.length - 1);
  if (Math.abs(i - Math.round(i)) < EPS) return db[Math.round(i)];
  const j = Math.floor(i), t = i - j;
  const a = db[j], b = db[j + 1];
  // Match the linear beam-edge calculation at -6 dB. Elsewhere use
  // monotone Hermite interpolation to round lobes without inventing peaks.
  if ((a + 6) * (b + 6) <= 0) return THREE.MathUtils.lerp(a, b, t);
  const slope = (p: number, q: number) => p * q > 0 ? 2 * p * q / (p + q) : 0;
  const m0 = slope(a - (db[j - 1] ?? db.at(-2)!), b - a);
  const m1 = slope(b - a, (db[j + 2] ?? db[1]) - b);
  return a + (b - a) * t * t * (3 - 2 * t) + t * (1 - t) * ((1 - t) * m0 - t * m1);
}

export function directionalLevel({ h, v }: Pattern, { x, y, z }: THREE.Vector3) {
  const theta = THREE.MathUtils.radToDeg(Math.atan2(Math.hypot(x, y), z));
  const horizontal = sample(h, x < 0 ? -theta : theta);
  if (Math.abs(y) < EPS) return horizontal;
  const vertical = sample(v, y < 0 ? -theta : theta);
  if (Math.abs(x) < EPS) return vertical;
  return THREE.MathUtils.lerp(horizontal, vertical, y * y / (x * x + y * y));
}

export function micReading(pattern: Pattern, direction: THREE.Vector3) {
  const db = directionalLevel(pattern, direction);
  const { x, y } = direction;
  const axis = Math.abs(y) < EPS ? pattern.h : pattern.v;
  const index = THREE.MathUtils.radToDeg(Math.atan2(Math.hypot(x, y), direction.z)) / axis.step;
  const estimated = (Math.abs(x) >= EPS && Math.abs(y) >= EPS) || Math.abs(index - Math.round(index)) > EPS;
  return { db, spl: axis.spl[(axis.spl.length - 1) / 2] + db, estimated };
}

const vertexShader = `
  attribute float db;
  varying float vDb;
  varying vec3 vDirection;
  varying vec3 vNormal;
  varying vec3 vEye;
  void main() {
    vDb = db;
    vDirection = normalize(position);
    vNormal = normalMatrix * normal;
    vec4 view = modelViewMatrix * vec4(position, 1.);
    vEye = -view.xyz;
    gl_Position = projectionMatrix * view;
  }
`;

// Draw angular grid and -6 dB contour in screen pixels. No bitmap is
// stretched across the plot as the user zooms or changes the viewport.
const fragmentShader = `
  varying float vDb;
  varying vec3 vDirection;
  varying vec3 vNormal;
  varying vec3 vEye;
  uniform vec3 palette[6];
  uniform float pixelRatio;

  float gridLine(float t) {
    float d = sin(3.14159265 * t);
    float width = max(fwidth(d) * pixelRatio, .00001);
    return (1. - smoothstep(.0, .85, abs(d) / width)) * (1. - smoothstep(.4, 1., width));
  }
  void main() {
    vec3 d = normalize(vDirection);
    vec3 n = normalize(vNormal);
    vec3 eye = normalize(vEye);
    float t = clamp((vDb + 24.) / 6., 0., 5.);
    int i = min(int(floor(t)), 4);
    vec3 color = mix(palette[i], palette[i+1], t - float(i));
    float light = dot(n, normalize(vec3(-.45, .8, .55)));
    float rim = pow(1. - max(0., dot(n, eye)), 3.);
    color *= .78 + .32 * light;
    color += .12 * rim;
    float longitude = atan(d.y, d.x) * 12. / 3.14159265;
    float latitude = acos(clamp(d.z, -1., 1.)) * 12. / 3.14159265;
    float grid = max(gridLine(latitude), gridLine(longitude) * smoothstep(.05, .25, length(d.xy)));
    color = mix(color, vec3(.02), .35 * grid);
    float edge = 1. - smoothstep(.5, 1.25, abs(vDb + 6.) / max(.00001, pixelRatio * fwidth(vDb)));
    color = mix(color, vec3(1.), edge);
    gl_FragColor = vec4(color, .79 + .16 * max(edge, rim));
    #include <colorspace_fragment>
  }
`;

export class PressurePlot extends THREE.Group {
  private pixelRatio = { value: 1 };
  private mic = new THREE.Group();
  private surface: THREE.BufferGeometry;
  private directions: THREE.BufferAttribute;
  private labels: { point: THREE.Vector3; element: HTMLElement }[] = [];

  constructor(depth: number, host: HTMLElement) {
    super();
    this.position.z = depth;
    this.scale.setScalar(ARC_DISTANCE_M * 1000);

    // Weld the poles and seam before computing smooth normals. Reuse the
    // topology and immutable directions when scrubbing the sweep.
    const sphere = new THREE.SphereGeometry(1, 240, 180).rotateX(Math.PI / 2);
    this.surface = mergeVertices(sphere.deleteAttribute("normal").deleteAttribute("uv"));
    sphere.dispose();
    this.directions = this.surface.getAttribute("position").clone() as THREE.BufferAttribute;
    this.surface.setAttribute("db", new THREE.BufferAttribute(new Float32Array(this.directions.count), 1));
    const material = new THREE.ShaderMaterial({
      uniforms: { palette: { value: colors }, pixelRatio: this.pixelRatio }, vertexShader, fragmentShader,
      toneMapped: false, transparent: true, depthWrite: false,
    });
    // Keep the closest face when lobes overlap, while letting the guide show through.
    const depthPass = new THREE.Mesh(this.surface, new THREE.MeshBasicMaterial({ colorWrite: false }));
    depthPass.renderOrder = 1;
    this.add(depthPass, new THREE.Mesh(this.surface, material));

    const track: THREE.Vector3[] = [];
    for (let a = 0; a < 360; a++) track.push(micDirection(a, 0), micDirection(a + 1, 0));
    for (let a = -175; a <= 180; a += 5) {
      const p = micDirection(a, 0);
      track.push(p, p.clone().multiplyScalar(a % 30 ? 1.018 : 1.04));
      if (a % 30) continue;
      const element = document.createElement("span");
      element.className = "pressure-tick";
      element.textContent = `${a > 0 && a < 180 ? "+" : ""}${a}°`;
      host.appendChild(element);
      this.labels.push({ point: p.clone().multiplyScalar(1.14), element });
    }
    this.add(new LineSegments2(new LineSegmentsGeometry().setPositions(track.flatMap(p => p.toArray())),
      new LineMaterial({ color: 0xb3bccc, linewidth: 1, transparent: true, opacity: .55, toneMapped: false })));

    const white = new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false, transparent: true, depthTest: false });
    const capsule = new THREE.Mesh(new THREE.SphereGeometry(.03, 24, 16), white);
    capsule.position.z = 1;
    const stem = new THREE.Mesh(new THREE.CylinderGeometry(.015, .015, .065, 12), white);
    stem.rotation.x = Math.PI / 2;
    stem.position.z = 1.05;
    const ray = new LineSegments2(new LineSegmentsGeometry().setPositions([0, 0, 0, 0, 0, 1]),
      new LineMaterial({ color: 0xffffff, linewidth: 1.25, toneMapped: false, transparent: true, depthTest: false }));
    for (const part of [capsule, stem, ray]) part.renderOrder = 3;
    this.mic.add(capsule, stem, ray);
    this.add(this.mic);
  }

  cameraPosition() {
    const dir = new THREE.Vector3(-1.2, .78, .5);
    return this.position.clone().addScaledVector(dir.normalize(), CAMERA_RADII * this.scale.x);
  }

  resize(camera: THREE.PerspectiveCamera, width: number, height: number, pixelRatio: number) {
    this.pixelRatio.value = pixelRatio;
    const pixels = Math.max(1, Math.min(width * .4, height * .48)) * CAMERA_RADII;
    camera.zoom = pixels * 2 * Math.tan(rad(camera.fov) / 2) / height;
  }

  updateLabels(camera: THREE.Camera, width: number, height: number) {
    const p = new THREE.Vector3();
    const tip = this.mic.localToWorld(new THREE.Vector3(0, 0, 1.04)).project(camera);
    const taken = [[tip.x, tip.y]];
    for (const { point, element } of this.labels) {
      this.localToWorld(p.copy(point)).project(camera);
      element.hidden = (1 - Math.abs(p.x)) * width < 42 || (1 - Math.abs(p.y)) * height < 18 || Math.abs(p.z) > 1 ||
        taken.some(([x, y]) => Math.abs(x - p.x) * width < 76 && Math.abs(y - p.y) * height < 34);
      if (element.hidden) continue;
      taken.push([p.x, p.y]);
      element.style.left = Math.round((1 + p.x) * width / 2) + "px";
      element.style.top = Math.round((1 - p.y) * height / 2) + "px";
    }
  }

  setMic(direction: THREE.Vector3) {
    this.mic.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), direction);
  }

  draw(pattern: Pattern) {
    const positions = this.surface.getAttribute("position");
    const levels = this.surface.getAttribute("db");
    const p = new THREE.Vector3();
    for (let i = 0; i < this.directions.count; i++) {
      p.fromBufferAttribute(this.directions, i);
      const db = directionalLevel(pattern, p);
      levels.setX(i, db);
      p.multiplyScalar(.14 + .94 * level(db));
      positions.setXYZ(i, p.x, p.y, p.z);
    }
    positions.needsUpdate = levels.needsUpdate = true;
    this.surface.computeVertexNormals();
    this.surface.computeBoundingSphere();
  }

  dispose() {
    for (const { element } of this.labels) element.remove();
    this.traverse(o => {
      if (o instanceof THREE.Mesh || o instanceof THREE.Line) {
        o.geometry.dispose();
        o.material.dispose();
      }
    });
  }
}
