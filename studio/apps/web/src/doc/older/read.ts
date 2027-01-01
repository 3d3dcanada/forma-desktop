// Reads an old project, from this browser's storage or from an .skf file, into its list of shapes.
// The format is that of studio/apps/web/src/lib/skfProject.ts as it was before December 2026.

import { strFromU8, unzipSync } from "three/examples/jsm/libs/fflate.module.js";

type OldPoint = { id: string; x: number; z: number; handleIn?: { x: number; z: number }; handleOut?: { x: number; z: number } };
export type OldSketch = {
  points: OldPoint[];
  segments: Array<{ id: string; startId: string; endId: string; kind?: string; construction?: boolean }>;
  circles?: Array<{ centerId: string; radius: number; construction?: boolean }>;
};
/** Triangles, three corners each, Y up, standing on y = 0 and centred in x and z. */
type OldMesh = { positions: ArrayLike<number>; baseWidth: number; baseDepth: number; baseHeight: number; brepStep?: string; sourceFormat?: string; assetId?: string; storageResourceId?: string };
export type OldFile = { name: string; format: string; bytes: Uint8Array };
export type OldShape = {
  id: string; name: string; kind: string; color: string; hole?: boolean; hidden?: boolean; locked?: boolean;
  x: number; z: number; elevation?: number; size?: number; width: number; depth: number; height: number;
  rotation?: number; rotationX?: number; rotationZ?: number; mirrorX?: boolean; mirrorY?: boolean; mirrorZ?: boolean;
  radius?: number; sides?: number; bevel?: number; topRadius?: number; baseRadius?: number; text?: string;
  teeth?: number; toothSize?: number; toothWidth?: number; centerHoleSize?: number; gearType?: string; helixAngle?: number;
  sketchProfile?: OldSketch; sketchOperation?: string; imagePlate?: unknown;
  groupedShapes?: OldShape[]; groupedBaseWidth?: number; groupedBaseDepth?: number; groupedBaseHeight?: number;
  formaPart?: { type: string; params: Record<string, unknown> };
  formaBody?: { project: string; offset: [number, number, number]; features: Array<Record<string, unknown>> };
  importedMesh?: OldMesh;
  /** The file the shape was imported from, when the project kept it. */
  file?: OldFile;
};

type Record_ = { skfPackage?: Uint8Array; shapes?: OldShape[]; meshResourceIds?: string[]; assetResourceIds?: string[] };

function openStore(): Promise<IDBDatabase | null> {
  return new Promise((resolve, reject) => {
    const ask = indexedDB.open("sketchForge.projectShapes");
    // It is not there: do not leave an empty one behind.
    ask.onupgradeneeded = () => ask.transaction?.abort();
    ask.onsuccess = () => resolve(ask.result);
    ask.onerror = () => (ask.error?.name === "AbortError" ? resolve(null) : reject(ask.error));
  });
}
const get = <T>(db: IDBDatabase, store: string, key: string) => new Promise<T | undefined>((resolve, reject) => {
  const ask = db.transaction(store, "readonly").objectStore(store).get(key);
  ask.onsuccess = () => resolve(ask.result as T | undefined);
  ask.onerror = () => reject(ask.error);
});

export async function readStored(id: string): Promise<OldShape[]> {
  const db = await openStore();
  try {
    const record = db && await get<Record_>(db, "projectShapes", id);
    if (record?.skfPackage) return readPackage(record.skfPackage);
    if (record?.shapes) {
      const meshes = new Map<string, OldMesh>(), files = new Map<string, OldFile>();
      for (const key of record.meshResourceIds ?? []) { const found = await get<{ mesh: OldMesh }>(db!, "projectShapeResources", `${id}:mesh:${key}`); if (found) meshes.set(key, found.mesh); }
      for (const key of record.assetResourceIds ?? []) { const found = await get<{ asset: { name: string; sourceFormat: string; bytes: Uint8Array } }>(db!, "projectShapeResources", `${id}:asset:${key}`); if (found) files.set(key, { name: found.asset.name, format: found.asset.sourceFormat, bytes: new Uint8Array(found.asset.bytes) }); }
      return record.shapes.map((shape) => whole(shape, meshes, files));
    }
  } finally {
    db?.close();
  }
  // The oldest ones are in the project list itself.
  const list = JSON.parse(localStorage.getItem("sketchForge.projects") ?? "[]") as Array<{ id: string; designShapes?: OldShape[] }>;
  const shapes = list.find((one) => one.id === id)?.designShapes;
  if (!shapes) throw new Error("This browser no longer holds the shapes of that project.");
  return shapes;
}

/** Put meshes and files that were stored apart back on the shapes that use them. */
function whole(shape: OldShape, meshes: Map<string, OldMesh>, files: Map<string, OldFile>): OldShape {
  const mesh = shape.importedMesh;
  return {
    ...shape,
    importedMesh: mesh?.storageResourceId ? meshes.get(mesh.storageResourceId) ?? mesh : mesh,
    file: mesh?.assetId ? files.get(mesh.assetId) : undefined,
    groupedShapes: shape.groupedShapes?.map((child) => whole(child, meshes, files)),
  };
}

type Asset = { id: string; kind: string; path: string; fileName?: string; sourceFormat?: string };
type Node = { nodeId: string; definition: OldShape; importedMesh?: OldMesh & { sourceAssetId?: string; meshAssetId?: string; brepStepAssetId?: string }; groupedShapeNodeIds?: string[] };
type Package = { schema: string; formatVersion: number; assets: Asset[]; sceneStateId: string; states: Array<{ id: string; rootNodeIds: string[]; nodes: Node[] }>; shapes?: OldShape[]; metadata?: { projectName?: string } };

const UNPACKED_MOST = 1024 * 1024 * 1024;

export function readPackage(bytes: Uint8Array): OldShape[] {
  let size = 0, files: Record<string, Uint8Array>;
  try {
    files = unzipSync(bytes, { filter: (file) => { size += file.originalSize; if (size > UNPACKED_MOST) throw new RangeError("too large"); return true; } });
  } catch (error) {
    throw new Error(error instanceof RangeError ? "This project file is too large to open here." : "This is not a project file, or it is damaged.");
  }
  if (!files["project.json"]) throw new Error("This file holds no project.");
  const project = JSON.parse(strFromU8(files["project.json"])) as Package;
  if (Array.isArray(project.shapes)) return project.shapes; // version 0 kept the shapes as they were
  if (project.schema !== "com.sketchforge.project" || project.formatVersion !== 1) throw new Error("This project file was made by a program GaryCAD does not know.");
  const assets = new Map(project.assets.map((asset) => [asset.id, asset])), state = project.states.find((one) => one.id === project.sceneStateId);
  if (!state) throw new Error("This project file has no scene in it.");
  const nodes = new Map(state.nodes.map((node) => [node.nodeId, node]));
  const bytesOf = (id?: string) => { const asset = id ? assets.get(id) : undefined; return asset && files[asset.path]; };
  const restore = (id: string, depth = 0): OldShape => {
    const node = nodes.get(id);
    if (!node || depth > 64) throw new Error("This project file is damaged.");
    const mesh = node.importedMesh, source = mesh?.sourceAssetId ? assets.get(mesh.sourceAssetId) : undefined, positions = bytesOf(mesh?.meshAssetId), step = bytesOf(mesh?.brepStepAssetId);
    return {
      ...node.definition,
      ...(mesh ? { importedMesh: { ...mesh, positions: positions ? readMesh(positions) : [], ...(step ? { brepStep: strFromU8(step) } : {}) } } : {}),
      ...(source ? { file: { name: source.fileName ?? "part", format: source.sourceFormat ?? "", bytes: files[source.path] } } : {}),
      ...(node.groupedShapeNodeIds ? { groupedShapes: node.groupedShapeNodeIds.map((child) => restore(child, depth + 1)) } : {}),
    };
  };
  return state.rootNodeIds.map((id) => restore(id));
}

/** "SKFMSH1\0", how many position numbers, how many normal numbers, then both as 64-bit floats. */
function readMesh(bytes: Uint8Array): Float64Array {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (bytes.byteLength < 16 || strFromU8(bytes.subarray(0, 7)) !== "SKFMSH1") throw new Error("A mesh in this project file is damaged.");
  const count = view.getUint32(8, true);
  if (16 + count * 8 > bytes.byteLength) throw new Error("A mesh in this project file is cut short.");
  return Float64Array.from({ length: count }, (_, i) => view.getFloat64(16 + i * 8, true));
}
