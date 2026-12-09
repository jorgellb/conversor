"use client";
// La parte de render-modelo-3d que usa three.js (D-257), en un trozo aparte: RenderModelView la pide con `import()` al
// elegir los modelos o al pulsar «Renderizar», no al abrir la página.
import * as THREE from "three";
import { zipSync } from "three/examples/jsm/libs/fflate.module.js";

import { ModelError, canvasPng, type ViewAngle } from "./model-files";
import { addEnvironment, addLights, frameCamera } from "./model3d";

export { loadModel, overrideColor, placeOnFloor } from "./model3d";
export { zipSync };

export interface RenderOptions {
  tamano: number;
  angulo: ViewAngle;
  fondo: "transparente" | "blanco" | "color";
  color_fondo: string;
  color_modelo: "original" | "propio";
  color: string;
  eje_vertical: "auto" | "y" | "z";
}

/** Pinta un modelo ya cargado en un lienzo de `size` px y devuelve el PNG. */
export async function renderToPng(root: THREE.Object3D, o: RenderOptions): Promise<Uint8Array> {
  const size = Math.max(64, Math.min(2048, Number(o.tamano) || 1024));
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  let renderer: THREE.WebGLRenderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
  } catch {
    throw new ModelError("NO_WEBGL");
  }
  try {
    renderer.setPixelRatio(1);
    renderer.setSize(size, size, false);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    const scene = new THREE.Scene();
    if (o.fondo !== "transparente")
      scene.background = new THREE.Color(o.fondo === "blanco" ? "#ffffff" : o.color_fondo);
    addLights(scene);
    await addEnvironment(scene, renderer);
    scene.add(root);
    const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 10000);
    frameCamera(camera, new THREE.Box3().setFromObject(root, true), o.angulo, 1.05);
    renderer.setClearColor(0x000000, 0);
    renderer.render(scene, camera);
    scene.remove(root);
    return new Uint8Array(await (await canvasPng(canvas)).arrayBuffer());
  } finally {
    renderer.dispose();
    renderer.forceContextLoss();
  }
}
