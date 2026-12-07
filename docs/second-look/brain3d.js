import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { SparkRenderer, SplatMesh, SplatFileType } from "@sparkjsdev/spark";

const layerNames = ["left", "right", "parietal", "ring", "core", "swelling", "cells", "spark"];
const direction = new THREE.Vector3(-.31, .31, 1).normalize();
const unavailable = "The interactive view is unavailable, so the drawing is shown.";

async function asset(name) {
  const response = await fetch(new URL("./3d/" + name, import.meta.url));
  if (!response.ok) throw new Error("Could not load " + name);
  return response;
}

export async function start() {
  const root = document.documentElement;
  const poster = root.dataset.mode === "poster";
  const embedded = root.dataset.mode === "embed" && window !== parent;
  const stage = document.querySelector(".stage");
  const canvas = stage.querySelector("canvas");
  const status = stage.querySelector(".status");
  const effects = [...document.querySelectorAll(".effects button")];
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const notify = (type, effect) => {
    if (embedded) parent.postMessage({type, effect}, location.origin);
  };

  const context = canvas.getContext("webgl2", {alpha: true, antialias: false});
  if (!context) throw new Error("WebGL unavailable");
  const renderer = new THREE.WebGLRenderer({canvas, context, alpha: true, antialias: false});
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.setClearColor(0x081420, poster ? 1 : 0);
  const scene = new THREE.Scene();
  let dirty = true;
  const spark = new SparkRenderer({renderer, minSortIntervalMs: 24, onDirty: () => { dirty = true; }});
  scene.add(spark);
  const camera = new THREE.PerspectiveCamera(34, 1, .04, 24);
  const orbit = new OrbitControls(camera, canvas);
  orbit.enablePan = false;
  orbit.enableDamping = true;
  if (poster) canvas.inert = true;
  orbit.enableZoom = !poster;
  orbit.enableRotate = !poster;
  orbit.minDistance = 1.25;
  orbit.maxDistance = 8;
  orbit.autoRotateSpeed = .34;

  let stopped = false;
  let interrupted = false;
  let frameId, observer, visibility;
  let onScreen = true;
  const meshes = {};
  function stop() {
    if (stopped) return;
    stopped = true;
    cancelAnimationFrame(frameId);
    observer?.disconnect();
    visibility?.disconnect();
    orbit.dispose();
    for (const mesh of Object.values(meshes)) mesh.dispose();
    spark.dispose();
    renderer.dispose();
  }
  function fail() {
    root.classList.remove("loaded");
    delete root.dataset.ready;
    status.textContent = unavailable;
    notify("brain-failed");
    stop();
  }
  canvas.addEventListener("webglcontextlost", fail, {once: true});
  window.addEventListener("pagehide", event => { if (!event.persisted) stop(); }, {once: true});

  // Load sequentially to reuse Spark's decoder worker and bound peak mobile memory.
  let anchors;
  try {
    anchors = await (await asset("markers.json")).json();
    for (const name of layerNames) {
      if (stopped) return;
      const fileBytes = await (await asset(name + ".spz")).arrayBuffer();
      const mesh = new SplatMesh({fileBytes, fileType: SplatFileType.SPZ, raycastable: false});
      meshes[name] = mesh;
      await mesh.initialized;
      scene.add(mesh);
    }
  } catch (error) {
    fail();
    return;
  }
  if (stopped) return;

  const layers = {swelling: true, tumor: true, cells: true};
  let mode = "clear", near = "left", selected = 0;
  let width, height, homeDistance;
  function size() {
    width = stage.clientWidth;
    height = stage.clientHeight;
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    dirty = true;
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    // Fit both the superior/inferior extent and the longer front/back extent.
    const fit = Math.max(1, 1.22 / camera.aspect) / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    if (!homeDistance || !interrupted) camera.position.copy(direction).multiplyScalar(fit);
    homeDistance = fit;
    orbit.update();
  }
  observer = new ResizeObserver(size);
  observer.observe(stage);
  size();
  visibility = new IntersectionObserver(([entry]) => { onScreen = entry.isIntersecting; });
  visibility.observe(stage);
  function interact() {
    interrupted = true;
    orbit.autoRotate = false;
  }
  function setMotion() {
    orbit.autoRotate = !poster && !interrupted && !motion.matches;
  }
  setMotion();
  motion.addEventListener("change", setMotion);
  orbit.addEventListener("start", interact);
  stage.addEventListener("focusin", interact);
  orbit.addEventListener("change", () => { dirty = true; });

  const markers = effects.map((button, index) => {
    const number = index + 1;
    const line = document.createElement("span");
    line.className = "leader";
    const marker = document.createElement("button");
    marker.className = "marker";
    marker.textContent = number;
    marker.title = button.textContent;
    marker.setAttribute("aria-label", number + ". " + button.textContent);
    marker.addEventListener("click", () => select(number));
    button.addEventListener("click", () => select(number));
    if (!poster) stage.querySelector(".markers").append(line, marker);
    return {marker, line, anchor: new THREE.Vector3(...anchors[number])};
  });

  const modeButtons = stage.querySelectorAll("[data-mode]");
  const layerButtons = stage.querySelectorAll("[data-layer]");
  function apply() {
    dirty = true;
    const opacity = side => mode === "solid" ? 1 : mode === "cut" ? Number(side !== near)
      : side === "left" ? (selected ? .085 : .26) : .32;
    meshes.left.opacity = opacity("left");
    meshes.left.visible = meshes.left.opacity > 0;
    meshes.right.opacity = opacity("right");
    meshes.right.visible = meshes.right.opacity > 0;
    meshes.parietal.opacity = selected === 4 ? .66 : mode === "clear" ? .026 : opacity("left");
    meshes.parietal.visible = meshes.parietal.opacity > 0;
    meshes.parietal.recolor.setRGB(1, selected === 4 ? .61 : 1, selected === 4 ? .42 : 1);
    meshes.ring.visible = meshes.core.visible = layers.tumor;
    meshes.swelling.opacity = layers.swelling ? (selected === 2 ? 1.25 : .32) : 0;
    meshes.cells.opacity = layers.cells ? (selected === 5 ? 1 : .45) : 0;
    meshes.spark.visible = selected === 3;
    meshes.spark.opacity = 1;
    modeButtons.forEach(b => b.setAttribute("aria-pressed", String(mode === b.dataset.mode)));
    layerButtons.forEach(b => b.setAttribute("aria-pressed", String(layers[b.dataset.layer])));
    markers.forEach(({marker}, i) => {
      for (const b of [effects[i], marker]) b.setAttribute("aria-pressed", String(selected === i + 1));
    });
    notify("brain-effect", selected);
  }
  function select(number) {
    if (!Number.isInteger(number) || number < 1 || number > effects.length) return;
    interact();
    // Restore a view of the affected side if the reader has turned away.
    const distance = camera.position.length();
    if (camera.position.z < .55 * distance) {
      camera.position.copy(direction).multiplyScalar(distance);
      orbit.update();
    }
    selected = number;
    mode = "clear";
    layers.tumor = true;
    if (number === 2) layers.swelling = true;
    if (number === 5) layers.cells = true;
    apply();
  }
  function reset() {
    interact();
    orbit.enableDamping = false;
    orbit.update();
    camera.position.copy(direction).multiplyScalar(homeDistance);
    orbit.target.set(0, 0, 0);
    orbit.update();
    orbit.enableDamping = true;
    near = "left";
    mode = "clear";
    selected = 0;
    Object.keys(layers).forEach(key => { layers[key] = true; });
    apply();
  }
  modeButtons.forEach(b => b.addEventListener("click", () => {
    interact();
    selected = 0;
    near = camera.position.z >= 0 ? "left" : "right";
    mode = b.dataset.mode;
    apply();
  }));
  layerButtons.forEach(b => b.addEventListener("click", () => {
    interact();
    const key = b.dataset.layer;
    layers[key] = !layers[key];
    if (!layers[key] && ({tumor: 1, swelling: 2, cells: 5})[key] === selected) selected = 0;
    apply();
  }));
  if (embedded) window.addEventListener("message", event => {
    if (event.source === parent && event.origin === location.origin && event.data?.type === "brain-select") {
      select(event.data.effect);
    }
  });
  const disclosure = stage.querySelector("#layers");
  const panel = stage.querySelector("#layer-panel");
  function showPanel(show) {
    panel.hidden = !show;
    disclosure.setAttribute("aria-expanded", String(show));
  }
  disclosure.addEventListener("click", () => { interact(); showPanel(panel.hidden); });
  stage.addEventListener("keydown", event => {
    if (event.key === "Escape" && !panel.hidden) { showPanel(false); disclosure.focus(); }
  });
  canvas.addEventListener("pointerdown", () => { interact(); showPanel(false); });
  canvas.addEventListener("dblclick", reset);
  canvas.addEventListener("keydown", event => {
    const angles = {ArrowLeft: [.10, 0], ArrowRight: [-.10, 0], ArrowUp: [0, .10], ArrowDown: [0, -.10]};
    if (!(event.key in angles)) return;
    event.preventDefault();
    interact();
    const [azimuth, polar] = angles[event.key];
    orbit.rotateLeft(azimuth);
    orbit.rotateUp(polar);
  });
  stage.querySelector("#reset").addEventListener("click", reset);
  apply();

  // Separate callouts in screen space while keeping their leader tips on the
  // projected anatomical anchors, even when the points line up during rotation.
  const offsets = [[.5, -.95], [-.5, .94], [-1, .05], [-.6, -.95], [1, .3]];
  const projected = new THREE.Vector3();
  function placeMarkers() {
    const placed = [];
    markers.forEach(({line, marker, anchor}, i) => {
      projected.copy(anchor).project(camera);
      const x = (projected.x + 1) * width / 2;
      const y = (1 - projected.y) * height / 2;
      const outside = Math.abs(projected.x) > 1 || Math.abs(projected.y) > 1 || Math.abs(projected.z) > 1;
      line.hidden = marker.hidden = outside;
      if (outside) return;
      const reach = Math.min(height * .12, 48);
      let bx, by;
      const angle = Math.atan2(offsets[i][1], offsets[i][0]);
      for (let attempt = 0; attempt < 16; attempt++) {
        const a = angle + attempt * .65;
        const r = reach + Math.floor(attempt / 6) * 18;
        bx = THREE.MathUtils.clamp(x + Math.cos(a) * r, 16, width - 16);
        by = THREE.MathUtils.clamp(y + Math.sin(a) * r, 16, height - 16);
        if (by < 61 && bx < 170) continue;
        if (placed.every(([px, py]) => Math.hypot(bx - px, by - py) > 31)) break;
      }
      placed.push([bx, by]);
      marker.style.transform = `translate(${bx - 14.5}px,${by - 14.5}px)`;
      line.style.width = Math.hypot(bx - x, by - y) + "px";
      line.style.transform = `translate(${x}px,${y}px) rotate(${Math.atan2(by - y, bx - x)}rad)`;
    });
  }

  let last = 0, rendered = 0, pulseStep = -1;
  const deadline = performance.now() + 45000;
  function frame(now) {
    if (stopped) return;
    try {
      frameId = requestAnimationFrame(frame);
      if (rendered && !onScreen) return;
      orbit.update(Math.min((now - last) / 1000, .05));
      last = now;
      if (selected === 3 && !motion.matches && Math.floor(now / 90) !== pulseStep) {
        dirty = true;
        pulseStep = Math.floor(now / 90);
        meshes.spark.opacity = .65 + .35 * Math.sin(now * .0035);
      }
      if (!dirty && rendered && (!poster || rendered >= 30)) return;
      dirty = false;
      renderer.render(scene, camera);
      if (!poster) placeMarkers();
      if (spark.activeSplats > 0 && renderer.info.render.calls > 0) {
        if (++rendered === 1) {
          root.classList.add("loaded");
          status.textContent = "";
          stage.querySelector(".tools").hidden = false;
          notify("brain-loaded");
        }
        if (poster && rendered === 30) { root.dataset.ready = "1"; return; }
      } else if (!rendered && now > deadline) {
        fail();
        return;
      }
    } catch (error) {
      fail();
    }
  }
  frameId = requestAnimationFrame(frame);
}
