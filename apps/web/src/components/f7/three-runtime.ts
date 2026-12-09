"use client";
// Todo lo de three.js que usan visor-3d y visor-gcode, en un trozo aparte (D-257). Los visores no lo importan de forma
// estática: `useThreeView` lo pide con `import()` cuando hay un modelo que mostrar. three.js pesa unos 170 KB comprimidos
// y evaluarlo era una tarea larga de casi 200 ms en un móvil, con la página aún vacía.
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

import * as model3d from "./model3d";

export { THREE as three, model3d };

export interface ThreeView {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  /** Pide un repintado (se junta con los demás del mismo fotograma). */
  invalidate: () => void;
  /** three.js y los cargadores de modelos, ya cargados: quien tiene la vista los usa sin importarlos. */
  three: typeof THREE;
  model3d: typeof model3d;
}

/**
 * Lienzo de three.js con órbita dentro de `mount`: pinta solo cuando algo cambia (no a 60 fps sin motivo) y se adapta al
 * tamaño del contenedor. `null` si el navegador no da WebGL.
 */
export function createThreeView(mount: HTMLElement): { view: ThreeView; dispose: () => void } | null {
  let renderer: THREE.WebGLRenderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  } catch {
    return null;
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.localClippingEnabled = true;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.domElement.className = "block h-full w-full touch-none";
  mount.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  model3d.addLights(scene);
  const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 10000);
  camera.position.set(200, 160, 200);
  const controls = new OrbitControls(camera, renderer.domElement);
  // También con el teclado: el lienzo se puede enfocar y las flechas desplazan la vista (D-260).
  renderer.domElement.tabIndex = 0;
  controls.listenToKeyEvents(renderer.domElement);
  controls.keyPanSpeed = 20;
  controls.enableDamping = true;
  controls.dampingFactor = 0.12;
  let frame = 0;
  const draw = () => {
    frame = 0;
    // Con amortiguación, la órbita sigue moviéndose unos fotogramas después de soltar.
    const moving = controls.update();
    renderer.render(scene, camera);
    if (moving) invalidate();
  };
  const invalidate = () => {
    if (!frame) frame = requestAnimationFrame(draw);
  };
  controls.addEventListener("change", invalidate);
  const resize = () => {
    const { clientWidth: w, clientHeight: h } = mount;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    invalidate();
  };
  const observer = new ResizeObserver(resize);
  observer.observe(mount);
  resize();
  return {
    view: { renderer, scene, camera, controls, invalidate, three: THREE, model3d },
    dispose: () => {
      observer.disconnect();
      if (frame) cancelAnimationFrame(frame);
      controls.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      renderer.domElement.remove();
    },
  };
}
