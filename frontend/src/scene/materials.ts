import * as THREE from 'three'

import { PALETTE } from './palette'
import { linenBump } from './textures'

/**
 * Shared materials. Created lazily once and reused by every table and chair,
 * so the scene compiles a handful of shaders instead of hundreds.
 */
export interface VenueMaterials {
  readonly brass: THREE.MeshStandardMaterial
  readonly brushedBrass: THREE.MeshStandardMaterial
  readonly linen: THREE.MeshStandardMaterial
  readonly cushion: THREE.MeshStandardMaterial
  readonly porcelain: THREE.MeshStandardMaterial
  readonly glass: THREE.MeshPhysicalMaterial
  readonly candle: THREE.MeshStandardMaterial
  readonly flame: THREE.MeshBasicMaterial
  readonly bloomIvory: THREE.MeshStandardMaterial
  readonly bloomSage: THREE.MeshStandardMaterial
  readonly bloomBlush: THREE.MeshStandardMaterial
  readonly foliage: THREE.MeshStandardMaterial
}

let cache: VenueMaterials | null = null

export function venueMaterials(): VenueMaterials {
  if (cache) return cache
  cache = {
    brass: new THREE.MeshStandardMaterial({
      color: '#b8915a',
      metalness: 1,
      roughness: 0.32,
      side: THREE.DoubleSide,
    }),
    brushedBrass: new THREE.MeshStandardMaterial({
      color: '#9c7b4c',
      metalness: 0.9,
      roughness: 0.48,
    }),
    linen: new THREE.MeshStandardMaterial({
      color: '#e9dfcf',
      roughness: 0.92,
      bumpMap: linenBump(),
      bumpScale: 0.6,
    }),
    cushion: new THREE.MeshStandardMaterial({
      color: '#d9ccb6',
      roughness: 0.85,
    }),
    porcelain: new THREE.MeshStandardMaterial({
      color: PALETTE.ivory,
      roughness: 0.25,
    }),
    glass: new THREE.MeshPhysicalMaterial({
      color: '#ffffff',
      roughness: 0.05,
      metalness: 0,
      transmission: 0,
      transparent: true,
      opacity: 0.28,
      depthWrite: false,
      side: THREE.DoubleSide,
    }),
    candle: new THREE.MeshStandardMaterial({
      color: '#f3e6cf',
      roughness: 0.6,
      emissive: '#ffcf8a',
      emissiveIntensity: 0.08,
    }),
    flame: new THREE.MeshBasicMaterial({
      color: '#ffd9a0',
      toneMapped: false,
    }),
    bloomIvory: new THREE.MeshStandardMaterial({ color: '#efe4d2', roughness: 0.8 }),
    bloomSage: new THREE.MeshStandardMaterial({ color: PALETTE.sage, roughness: 0.85 }),
    bloomBlush: new THREE.MeshStandardMaterial({ color: '#c9a196', roughness: 0.8 }),
    foliage: new THREE.MeshStandardMaterial({ color: '#4f5e4c', roughness: 0.9 }),
  }
  return cache
}
