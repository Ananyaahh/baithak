import { useFrame } from '@react-three/fiber'
import { memo, useRef } from 'react'
import * as THREE from 'three'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'

import { venueMaterials } from './materials'
import { PALETTE } from './palette'
import { glowTexture } from './textures'

/**
 * A two-tier brass chandelier with candle bulbs and hanging crystal drops.
 * Parts are merged per material (brass / bulbs / crystals), so one chandelier
 * costs four draw calls. It sways almost imperceptibly unless motion is reduced.
 */

const ARMS = 8
const RING_RADIUS = 0.5
const UPPER_ARMS = 5
const UPPER_RADIUS = 0.26

interface ChandelierGeometries {
  readonly brass: THREE.BufferGeometry
  readonly bulbs: THREE.BufferGeometry
  readonly crystals: THREE.BufferGeometry
  readonly chain: THREE.BufferGeometry
}

let cache: ChandelierGeometries | null = null

function placed(g: THREE.BufferGeometry, x: number, y: number, z: number, rotZ = 0, rotY = 0) {
  if (rotZ) g.rotateZ(rotZ)
  if (rotY) g.rotateY(rotY)
  g.translate(x, y, z)
  return g
}

function geometries(): ChandelierGeometries {
  if (cache) return cache
  const brass: THREE.BufferGeometry[] = []
  const bulbs: THREE.BufferGeometry[] = []
  const crystals: THREE.BufferGeometry[] = []

  // Central column and finial.
  brass.push(placed(new THREE.CylinderGeometry(0.025, 0.025, 0.7, 12), 0, 0.15, 0))
  brass.push(placed(new THREE.SphereGeometry(0.075, 20, 14), 0, -0.22, 0))
  brass.push(placed(new THREE.ConeGeometry(0.035, 0.12, 12), 0, -0.34, 0, Math.PI))
  // Main ring.
  const ring = new THREE.TorusGeometry(RING_RADIUS, 0.012, 8, 64)
  ring.rotateX(Math.PI / 2)
  brass.push(placed(ring, 0, -0.08, 0))

  const tier = (count: number, radius: number, y: number, phase: number) => {
    for (let i = 0; i < count; i++) {
      const a = (i / count) * Math.PI * 2 + phase
      const cx = Math.cos(a) * radius
      const cz = Math.sin(a) * radius
      // Arm from the column out to the candle cup.
      const arm = new THREE.CylinderGeometry(0.008, 0.008, radius, 8)
      arm.rotateZ(Math.PI / 2)
      arm.rotateY(-a)
      brass.push(placed(arm, cx / 2, y, cz / 2))
      brass.push(placed(new THREE.CylinderGeometry(0.03, 0.018, 0.04, 14), cx, y + 0.02, cz))
      brass.push(placed(new THREE.CylinderGeometry(0.011, 0.011, 0.07, 10), cx, y + 0.075, cz))
      const bulb = new THREE.SphereGeometry(0.022, 12, 10)
      bulb.scale(1, 1.5, 1)
      bulbs.push(placed(bulb, cx, y + 0.13, cz))
    }
  }
  tier(ARMS, RING_RADIUS, -0.08, 0)
  tier(UPPER_ARMS, UPPER_RADIUS, 0.16, Math.PI / UPPER_ARMS)

  // Crystal drops hanging from the main ring.
  for (let i = 0; i < 24; i++) {
    const a = (i / 24) * Math.PI * 2
    const drop = new THREE.OctahedronGeometry(0.022, 0)
    drop.scale(0.8, 1.7, 0.8)
    const len = i % 2 === 0 ? 0.12 : 0.08
    crystals.push(placed(drop, Math.cos(a) * RING_RADIUS, -0.08 - len, Math.sin(a) * RING_RADIUS))
  }

  const merge = (parts: THREE.BufferGeometry[]) => {
    // Octahedrons are non-indexed; normalise so everything merges cleanly.
    const normalised = parts.map((p) => (p.index ? p.toNonIndexed() : p))
    const merged = mergeGeometries(normalised)
    for (const p of [...parts, ...normalised]) p.dispose()
    if (!merged) throw new Error('Could not merge chandelier geometry')
    return merged
  }

  cache = {
    brass: merge(brass),
    bulbs: merge(bulbs),
    crystals: merge(crystals),
    chain: new THREE.CylinderGeometry(0.008, 0.008, 1, 6),
  }
  return cache
}

let mats: {
  bulb: THREE.MeshBasicMaterial
  crystal: THREE.MeshPhysicalMaterial
  glow: THREE.SpriteMaterial
  chain: THREE.MeshStandardMaterial[]
} | null = null

function materials() {
  if (mats) return mats
  mats = {
    bulb: new THREE.MeshBasicMaterial({ color: '#ffe2b0', toneMapped: false }),
    crystal: new THREE.MeshPhysicalMaterial({
      color: '#fff6ea',
      roughness: 0.05,
      metalness: 0.1,
      clearcoat: 1,
      transparent: true,
      opacity: 0.85,
      emissive: '#ffd9a0',
      emissiveIntensity: 0.25,
    }),
    glow: new THREE.SpriteMaterial({
      map: glowTexture(),
      color: PALETTE.champagne,
      transparent: true,
      opacity: 0.4,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      toneMapped: false,
    }),
    // The suspension chain fades out upward so it never ends abruptly in view.
    chain: [0.9, 0.45, 0.15].map(
      (opacity) =>
        new THREE.MeshStandardMaterial({
          color: '#8a6d45',
          metalness: 0.9,
          roughness: 0.4,
          transparent: true,
          opacity,
          depthWrite: false,
        }),
    ),
  }
  return mats
}

interface ChandelierProps {
  readonly position: readonly [number, number, number]
  readonly index: number
  readonly reducedMotion: boolean
}

function ChandelierImpl({ position, index, reducedMotion }: ChandelierProps) {
  const g = geometries()
  const m = materials()
  const brass = venueMaterials().brass
  const body = useRef<THREE.Group>(null)

  useFrame((state) => {
    if (reducedMotion || !body.current) return
    const t = state.clock.elapsedTime
    body.current.rotation.z = Math.sin(t * 0.35 + index) * 0.006
    body.current.rotation.x = Math.cos(t * 0.29 + index * 1.3) * 0.005
  })

  return (
    <group position={position as [number, number, number]}>
      {m.chain.map((mat, i) => (
        <mesh key={i} geometry={g.chain} material={mat} position-y={1 + i} raycast={() => null} />
      ))}
      <group ref={body}>
        <mesh geometry={g.brass} material={brass} raycast={() => null} />
        <mesh geometry={g.bulbs} material={m.bulb} raycast={() => null} />
        <mesh geometry={g.crystals} material={m.crystal} raycast={() => null} />
        <sprite material={m.glow} scale={1.6} position-y={0.05} raycast={() => null} />
      </group>
    </group>
  )
}

export const Chandelier = memo(ChandelierImpl)
