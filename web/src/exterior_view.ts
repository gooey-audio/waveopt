import * as T from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { Source } from "./exterior_mix";

export interface Body {
  mesh: { vertices: number[][]; triangles: number[][]; tags: number[] };
  sources: Source[];
  case: { mesh: { file: string }; observation: { front: string; up: string; origin_mm: number[] } };
  frame: number[][];
  unknowns: number;
  matrix_bytes: number;
  max_edges_mm: Record<string, number>;
  cabinet_depth_mm: number;
}
export const colors = ["#ffb344", "#68d495", "#c298ff", "#5ac8ff", "#ff7d71"];
export const label = (s: Source) => s.id;

export function preview(host: HTMLElement, body: Body, pose?: { position: T.Vector3; target: T.Vector3 }) {
  const renderer = new T.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  host.replaceChildren(renderer.domElement);
  const scene = new T.Scene();
  scene.background = new T.Color(0x101214);
  const camera = new T.PerspectiveCamera(32, 1, 1, 10000);
  const controls = new OrbitControls(camera, renderer.domElement);
  const { vertices, triangles, tags } = body.mesh;
  const positions: number[] = [],
    rgb: number[] = [];
  const parts = body.sources.flatMap((s, i) => s.patches.map((p) => ({ s, p, color: colors[i % colors.length] })));
  const palette = new Map(parts.map(({ p, color }) => [p.tag, new T.Color(color)]));
  const transform = new T.Matrix3();
  if (body.frame) transform.fromArray(body.frame.flat()).transpose();
  const grey = new T.Color(0x748192);
  triangles.forEach((tri, i) => {
    for (const index of tri) {
      positions.push(...vertices[index]);
      rgb.push(...(palette.get(tags[i]) ?? grey).toArray());
    }
  });
  const geom = new T.BufferGeometry();
  geom.setAttribute("position", new T.Float32BufferAttribute(positions, 3));
  geom.setAttribute("color", new T.Float32BufferAttribute(rgb, 3));
  geom.applyMatrix4(new T.Matrix4().setFromMatrix3(transform));
  geom.computeVertexNormals();
  const material = new T.MeshStandardMaterial({ vertexColors: true, roughness: 0.7, transparent: true });
  const mesh = new T.Mesh(geom, material);
  const box = new T.Box3().setFromObject(mesh);
  const center = box.getCenter(new T.Vector3());
  const size = box.getSize(new T.Vector3());
  const light = new T.DirectionalLight(0xffffff, 2);
  light.position.set(2, 4, 5);
  scene.add(mesh, light, new T.HemisphereLight(0xffffff, 0x9396ad, 1.5));
  const markers = parts.map(({ s, p, color }) => {
    const start = new T.Vector3(...p.center_mm).applyMatrix3(transform);
    const length = Math.max(size.x, size.y, size.z) * 0.16;
    const arrow = new T.ArrowHelper(
      new T.Vector3(...p.normal).applyMatrix3(transform).normalize(),
      start,
      length,
      color,
      length * 0.28,
      length * 0.17,
    );
    for (const obj of [arrow.line, arrow.cone]) {
      const m = obj.material as T.Material;
      m.depthTest = false;
      m.transparent = true;
      obj.renderOrder = 2;
    }
    scene.add(arrow);
    const text = document.createElement("span");
    text.textContent = p.name !== s.id ? label(s) + " · " + p.name : label(s);
    // Leave the opposed source arrows clear even when the throat is small on screen.
    text.style.transform = start.x < center.x ? "translate(-100%, -100%)" : "translate(0, -100%)";
    text.style.color = color;
    host.append(text);
    return { start, text, arrow };
  });
  function draw() {
    renderer.render(scene, camera);
    markers.forEach(({ start, text }) => {
      const p = start.clone().project(camera);
      text.style.left = (1 + p.x) * 50 + "%";
      text.style.top = `calc(${(1 - p.y) * 50}% - 8px)`;
      text.hidden = Math.abs(p.z) > 1;
    });
  }
  function reset() {
    camera.position
      .copy(center)
      .add(new T.Vector3(0.38, 0.28, 1).multiplyScalar(Math.max(size.y, size.x / camera.aspect) * 2.22 + size.z / 2));
    controls.target.copy(center);
    controls.update();
    draw();
  }
  function resize() {
    if (!host.clientWidth || !host.clientHeight) return;
    camera.aspect = host.clientWidth / host.clientHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(host.clientWidth, host.clientHeight);
    draw();
  }
  controls.addEventListener("change", draw);
  const observer = new ResizeObserver(resize);
  observer.observe(host);
  resize();
  if (pose) {
    camera.position.copy(pose.position);
    controls.target.copy(pose.target);
    controls.update();
    draw();
  } else reset();
  return {
    pose: () => ({ position: camera.position.clone(), target: controls.target.clone() }),
    reset,
    ghost(on: boolean) {
      material.opacity = on ? 0.26 : 1;
      draw();
    },
    dispose() {
      observer.disconnect();
      controls.dispose();
      geom.dispose();
      material.dispose();
      markers.forEach((m) => m.arrow.dispose());
      renderer.dispose();
    },
  };
}
