// A picture to draw over: a photo or a scan of what is being made. It lies under one sheet of one project.

import type * as THREE from "three";
import { studio } from "./studio";

/** Its middle and its size on the sheet, in mm. */
export type Under = { src: string; x: number; y: number; width: number; height: number };

const MOST = 1000; // pixels along its longest side
const images = new Map<string, HTMLImageElement>();
const place = (frame: THREE.Matrix4) => `gary.under.${studio.session?.project}.${frame.elements.map((value) => Math.round(value * 1000) / 1000 + 0).join()}`;

export const under = {
  // shortcut: kept in this browser only, so it is not on another computer; move it into the project when the service can hold files beside a drawing
  of(frame: THREE.Matrix4): Under | null {
    try { return JSON.parse(localStorage.getItem(place(frame)) ?? "null") as Under | null; } catch { return null; }
  },
  /** False when there was no room for it. */
  keep(frame: THREE.Matrix4, picture: Under | null) {
    try {
      if (picture) localStorage.setItem(place(frame), JSON.stringify(picture));
      else localStorage.removeItem(place(frame));
      return true;
    } catch { return false; }
  },
  image({ src }: Under, then: () => void) {
    let image = images.get(src);
    if (!image) {
      image = new Image();
      image.onload = then;
      image.src = src;
      images.clear(); // one is enough
      images.set(src, image);
    }
    return image;
  },
  /** A file as a picture on the sheet, 100 mm wide until its scale is set. */
  async read(file: Blob): Promise<Under> {
    const bitmap = await createImageBitmap(file), by = Math.min(1, MOST / Math.max(bitmap.width, bitmap.height)), canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * by);
    canvas.height = Math.round(bitmap.height * by);
    const paint = canvas.getContext("2d")!;
    paint.fillStyle = "#fff";
    paint.fillRect(0, 0, canvas.width, canvas.height);
    paint.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    return { src: canvas.toDataURL("image/jpeg", 0.8), x: 0, y: 0, width: 100, height: (100 * canvas.height) / canvas.width };
  },
};
