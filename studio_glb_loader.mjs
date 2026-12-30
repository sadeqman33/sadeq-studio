/**
 * Sadeq Studio — True 360° PBR `.glb` Loader & Deterministic Studio Orbit Helper (`studio_glb_loader.mjs`).
 *
 * Uses Three.js `GLTFLoader` to load procedural or Image-to-3D `.glb` assets from `/3d-library/*`,
 * automatically centers & normalizes bounding boxes to a target studio scale, boosts PBR IBL
 * (`envMapIntensity`), enables shadow casting/receiving, and provides deterministic frame-accurate
 * turntable + breathing hover motion compatible with 180° optical shutter subframe rendering.
 */
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

let _defaultLoader = null;

function getLoader(customLoader) {
  if (customLoader) return customLoader;
  if (!_defaultLoader) _defaultLoader = new GLTFLoader();
  return _defaultLoader;
}

function applyVec3(target, val) {
  if (!val) return;
  if (Array.isArray(val)) {
    target.set(val[0] ?? 0, val[1] ?? 0, val[2] ?? 0);
  } else if (typeof val === 'object') {
    target.set(val.x ?? 0, val.y ?? 0, val.z ?? 0);
  }
}

/**
 * Load a `.glb` asset, normalize & center its bounding box to `size`, tune PBR materials
 * for RoomEnvironment reflections, and enable real-time shadows.
 *
 * @param {string} url - URL or path to `.glb` asset (e.g. `"/3d-library/chess_knight_amber.glb"`).
 * @param {object} [opts]
 * @param {number} [opts.size=1.6] - Target maximum bounding-box extent in world units.
 * @param {boolean} [opts.center=true] - Auto-center the model at the returned Group's origin.
 * @param {'center'|'bottom'} [opts.centerY='center'] - Vertical pivot alignment when `center` is true.
 * @param {number} [opts.envMapIntensity=1.5] - PBR IBL reflection intensity multiplier.
 * @param {boolean} [opts.castShadow=true] - Enable shadow casting on all child meshes.
 * @param {boolean} [opts.receiveShadow=true] - Enable shadow receiving on all child meshes.
 * @param {number[]|object|null} [opts.position=null] - Initial world position `[x, y, z]` of wrapper.
 * @param {number[]|object|null} [opts.rotation=null] - Initial Euler rotation `[rx, ry, rz]` of wrapper.
 * @param {object|null} [opts.materialOverrides=null] - Optional PBR overrides (`metalness`, `roughness`, `color`, `emissive`, `emissiveIntensity`, `opacity`).
 * @param {string} [opts.name='StudioGLB'] - Name for the returned wrapper `THREE.Group`.
 * @param {GLTFLoader|null} [opts.loader=null] - Optional pre-configured `GLTFLoader`.
 * @returns {Promise<THREE.Group>}
 */
export async function loadStudioGLB(url, opts = {}) {
  const {
    size = 1.6,
    center = true,
    centerY = 'center',
    envMapIntensity = 1.5,
    castShadow = true,
    receiveShadow = true,
    position = null,
    rotation = null,
    materialOverrides = null,
    name = 'StudioGLB',
    loader = null,
  } = opts;

  const gltf = await getLoader(loader).loadAsync(url);
  const model = gltf.scene || (gltf.scenes && gltf.scenes[0]);
  if (!model) {
    throw new Error(`loadStudioGLB: no scene found in ${url}`);
  }

  model.traverse((node) => {
    if (!node.isMesh) return;
    node.castShadow = Boolean(castShadow);
    node.receiveShadow = Boolean(receiveShadow);
    const mats = Array.isArray(node.material) ? node.material : [node.material];
    for (const mat of mats) {
      if (!mat) continue;
      if ('envMapIntensity' in mat) {
        mat.envMapIntensity = envMapIntensity;
      }
      if (materialOverrides) {
        if (materialOverrides.color !== undefined && mat.color) mat.color.set(materialOverrides.color);
        if (materialOverrides.metalness !== undefined && 'metalness' in mat) mat.metalness = materialOverrides.metalness;
        if (materialOverrides.roughness !== undefined && 'roughness' in mat) mat.roughness = materialOverrides.roughness;
        if (materialOverrides.emissive !== undefined && mat.emissive) mat.emissive.set(materialOverrides.emissive);
        if (materialOverrides.emissiveIntensity !== undefined && 'emissiveIntensity' in mat) {
          mat.emissiveIntensity = materialOverrides.emissiveIntensity;
        }
        if (materialOverrides.opacity !== undefined) {
          mat.opacity = materialOverrides.opacity;
          if (materialOverrides.opacity < 0.999) mat.transparent = true;
        }
      }
      mat.needsUpdate = true;
    }
  });

  model.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(model);
  const rawSize = new THREE.Vector3();
  const rawCenter = new THREE.Vector3();
  box.getSize(rawSize);
  box.getCenter(rawCenter);

  const maxDim = Math.max(rawSize.x, rawSize.y, rawSize.z);
  const scaleFactor = size > 0 && maxDim > 1e-6 ? size / maxDim : 1.0;
  model.scale.multiplyScalar(scaleFactor);

  if (center) {
    const yOffset = centerY === 'bottom' ? -box.min.y * scaleFactor : -rawCenter.y * scaleFactor;
    model.position.set(-rawCenter.x * scaleFactor, yOffset, -rawCenter.z * scaleFactor);
  }

  const wrapper = new THREE.Group();
  wrapper.name = name;
  wrapper.add(model);
  applyVec3(wrapper.position, position);
  applyVec3(wrapper.rotation, rotation);
  wrapper.userData.studioGLB = {
    url,
    scaleFactor,
    originalSize: rawSize,
    normalizedSize: rawSize.clone().multiplyScalar(scaleFactor),
    animations: gltf.animations || [],
  };
  return wrapper;
}

/**
 * Apply deterministic, smooth 360° turntable orbit + organic studio hover motion to a loaded GLB Group.
 * Purely time-indexed by `t` (seconds) so multi-subframe 180° shutter rendering stays exact and drift-free.
 *
 * @param {THREE.Object3D} obj - Loaded wrapper returned by `loadStudioGLB`.
 * @param {number} t - Scene time in seconds.
 * @param {object} [opts]
 * @param {number} [opts.speed=0.75] - Y-axis angular speed in radians/sec.
 * @param {number|null} [opts.baseY=null] - Resting Y position (auto-captured once from `obj.position.y` if omitted).
 * @param {number} [opts.baseRotX=0] - Resting X tilt in radians.
 * @param {number} [opts.baseRotY=0] - Initial Y yaw offset in radians.
 * @param {number} [opts.baseRotZ=0] - Resting Z roll in radians.
 * @param {number} [opts.bobAmp=0.06] - Vertical breathing float amplitude in world units.
 * @param {number} [opts.bobFreq=1.35] - Vertical breathing frequency in rad/sec.
 * @param {number} [opts.tiltX=0.08] - Gentle pitch sway amplitude in radians.
 * @param {number} [opts.tiltZ=0.05] - Gentle roll sway amplitude in radians.
 * @param {number} [opts.tiltFreq=0.85] - Gimbal sway frequency in rad/sec.
 * @param {number} [opts.phase=0] - Phase offset in radians.
 * @param {number} [opts.easeInDur=0] - Optional smooth Easy-In spin ramp duration in seconds.
 * @param {number} [opts.scalePulse=0] - Optional subtle breathing scale multiplier (e.g. `0.02`).
 * @returns {{ x: number, y: number, z: number, rx: number, ry: number, rz: number }}
 */
export function orbitStudioGLB(obj, t, opts = {}) {
  if (!obj) return { x: 0, y: 0, z: 0, rx: 0, ry: 0, rz: 0 };
  const {
    speed = 0.75,
    baseY = null,
    baseRotX = 0,
    baseRotY = 0,
    baseRotZ = 0,
    bobAmp = 0.06,
    bobFreq = 1.35,
    tiltX = 0.08,
    tiltZ = 0.05,
    tiltFreq = 0.85,
    phase = 0,
    easeInDur = 0,
    scalePulse = 0,
  } = opts;

  if (obj.userData.__orbitBaseY === undefined) {
    obj.userData.__orbitBaseY = obj.position.y;
  }
  if (obj.userData.__orbitBaseScale === undefined) {
    obj.userData.__orbitBaseScale = obj.scale.clone();
  }

  const time = Number.isFinite(t) ? t : 0;
  let spinTime = time;
  if (easeInDur > 1e-4 && time < easeInDur) {
    const u = Math.max(0, time / easeInDur);
    // Integrated smoothstep velocity ramp starting cleanly from 0 angular velocity
    spinTime = easeInDur * (u * u * u - 0.5 * u * u * u * u);
  } else if (easeInDur > 1e-4) {
    spinTime = time - 0.5 * easeInDur;
  }

  const yRest = baseY !== null ? baseY : obj.userData.__orbitBaseY;
  const y = yRest + Math.sin(time * bobFreq + phase) * bobAmp;
  const rx = baseRotX + Math.sin(time * tiltFreq + phase * 0.7) * tiltX;
  const ry = baseRotY + spinTime * speed;
  const rz = baseRotZ + Math.cos(time * tiltFreq * 0.85 + phase) * tiltZ;

  obj.position.y = y;
  obj.rotation.set(rx, ry, rz);

  if (scalePulse) {
    const factor = 1.0 + Math.sin(time * bobFreq * 0.8 + phase) * scalePulse;
    const baseScale = obj.userData.__orbitBaseScale;
    obj.scale.set(baseScale.x * factor, baseScale.y * factor, baseScale.z * factor);
  }

  return { x: obj.position.x, y, z: obj.position.z, rx, ry, rz };
}
