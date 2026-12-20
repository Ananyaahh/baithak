import { useFrame, type ThreeEvent } from '@react-three/fiber'
import { memo, useMemo, useRef } from 'react'
import * as THREE from 'three'
import { RoundedBoxGeometry } from 'three/examples/jsm/geometries/RoundedBoxGeometry.js'

import { RECT_DEPTH, ROUND_RADIUS, rectLength, seatPoses, tableExtents, type TableSpec } from '../../state/venue/model'
import { Chair } from '../Chair'
import { venueMaterials } from '../materials'
import { PALETTE } from '../palette'
import { mulberry32 } from '../random'

/**
 * A dressed banquet table — round or rectangular, any seat count — with
 * chairs, chargers, plates, glassware, a floral centrepiece and candles.
 * One component serves the venue editor, the optimization view and the
 * review, so a table keeps the same identity across Pages 4–6.
 */

const H = 0.75

interface Shared {
  readonly charger: THREE.BufferGeometry
  readonly plate: THREE.BufferGeometry
  readonly glass: THREE.BufferGeometry
  readonly bloom: THREE.BufferGeometry
  readonly candle: THREE.BufferGeometry
  readonly flame: THREE.BufferGeometry
  readonly bowl: THREE.BufferGeometry
  readonly roundCloth: THREE.BufferGeometry
  readonly rug: THREE.BufferGeometry
}

let shared: Shared | null = null
function geometries(): Shared {
  if (shared) return shared
  const cloth = [
    new THREE.Vector2(0, H),
    new THREE.Vector2(ROUND_RADIUS - 0.03, H),
    new THREE.Vector2(ROUND_RADIUS, H - 0.02),
    new THREE.Vector2(ROUND_RADIUS + 0.01, H - 0.08),
    new THREE.Vector2(ROUND_RADIUS + 0.05, 0.25),
    new THREE.Vector2(ROUND_RADIUS + 0.09, 0.01),
    new THREE.Vector2(ROUND_RADIUS + 0.09, 0),
  ].reverse()
  const glass = [
    new THREE.Vector2(0, 0),
    new THREE.Vector2(0.03, 0),
    new THREE.Vector2(0.004, 0.006),
    new THREE.Vector2(0.004, 0.07),
    new THREE.Vector2(0.028, 0.1),
    new THREE.Vector2(0.032, 0.16),
  ].reverse()
  const bowl = [
    new THREE.Vector2(0, 0),
    new THREE.Vector2(0.06, 0),
    new THREE.Vector2(0.07, 0.025),
    new THREE.Vector2(0.12, 0.06),
    new THREE.Vector2(0.16, 0.09),
  ]
  const flame = new THREE.SphereGeometry(0.012, 10, 8)
  flame.scale(1, 2.2, 1)
  const rug = new THREE.CircleGeometry(1, 64)
  rug.rotateX(-Math.PI / 2)
  shared = {
    charger: new THREE.CylinderGeometry(0.15, 0.15, 0.008, 32),
    plate: new THREE.CylinderGeometry(0.11, 0.095, 0.014, 32),
    glass: new THREE.LatheGeometry(glass, 16),
    bloom: new THREE.IcosahedronGeometry(1, 2),
    candle: new THREE.CylinderGeometry(0.014, 0.016, 1, 12),
    flame,
    bowl: new THREE.LatheGeometry(bowl, 32),
    roundCloth: new THREE.LatheGeometry(cloth, 64),
    rug,
  }
  return shared
}

const rectCloths = new Map<number, THREE.BufferGeometry>()
function rectCloth(length: number): THREE.BufferGeometry {
  const key = Math.round(length * 100)
  let g = rectCloths.get(key)
  if (!g) {
    g = new RoundedBoxGeometry(length + 0.12, H, RECT_DEPTH + 0.12, 3, 0.04)
    g.translate(0, H / 2, 0)
    rectCloths.set(key, g)
  }
  return g
}

function blooms(seed: number, spread: number, count: number) {
  const rand = mulberry32(seed)
  return Array.from({ length: count }, () => {
    const a = rand() * Math.PI * 2
    const r = Math.sqrt(rand())
    const tone = rand()
    return {
      x: Math.cos(a) * r * spread,
      z: Math.sin(a) * r * 0.12,
      y: H + 0.1 + rand() * 0.06,
      s: 0.03 + rand() * 0.024,
      tone: tone < 0.55 ? 'ivory' : tone < 0.8 ? 'blush' : 'sage',
    } as const
  })
}

function hash(s: string) {
  let h = 2166136261
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619)
  return h >>> 0
}

export type TableState = 'idle' | 'selected' | 'conflict' | 'dim' | 'lit'

interface BanquetTableProps {
  readonly table: TableSpec
  /** Colour of the table's zone, when it has one. */
  readonly zoneTone: string | null
  readonly state: TableState
  /** 0..1: how lit the table is, read every frame (driven by seating progress). */
  readonly glowOf?: () => number
  readonly reducedMotion: boolean
  readonly withLight: boolean
  readonly events?: TableEvents
}

export interface TableEvents {
  readonly onPointerDown?: (e: ThreeEvent<PointerEvent>) => void
  readonly onPointerMove?: (e: ThreeEvent<PointerEvent>) => void
  readonly onPointerUp?: (e: ThreeEvent<PointerEvent>) => void
  readonly onClick?: (e: ThreeEvent<MouseEvent>) => void
  readonly onPointerOver?: (e: ThreeEvent<PointerEvent>) => void
  readonly onPointerOut?: (e: ThreeEvent<PointerEvent>) => void
}

function BanquetTableImpl({ table, zoneTone, state, glowOf, reducedMotion, withLight, events }: BanquetTableProps) {
  const g = geometries()
  const m = venueMaterials()
  const poses = useMemo(() => seatPoses(table), [table])
  const length = table.shape === 'rect' ? rectLength(table.seats) : 0
  const flowers = useMemo(
    () => blooms(hash(table.id), table.shape === 'rect' ? length * 0.32 : 0.13, table.shape === 'rect' ? 22 : 14),
    [table.id, table.shape, length],
  )
  const ext = tableExtents(table)
  const cloth = useMemo(() => {
    const mat = m.linen.clone()
    mat.emissive = new THREE.Color(PALETTE.champagne)
    mat.emissiveIntensity = 0
    return mat
  }, [m.linen])
  const halo = useMemo(
    () => new THREE.MeshBasicMaterial({ color: PALETTE.champagne, transparent: true, opacity: 0, depthWrite: false, toneMapped: false }),
    [],
  )
  const rugMat = useMemo(
    () =>
      new THREE.MeshStandardMaterial({
        color: zoneTone ?? '#000000',
        roughness: 1,
        transparent: true,
        opacity: 0.2,
        depthWrite: false,
      }),
    [zoneTone],
  )
  const light = useRef<THREE.PointLight>(null)
  const clothMesh = useRef<THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial>>(null)
  const haloMesh = useRef<THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>>(null)
  const phase = (hash(table.id) % 100) / 10

  useFrame((s, delta) => {
    const k = 1 - Math.exp(-Math.min(delta, 0.1) * 6)
    const glow = glowOf?.() ?? 0
    const selected = state === 'selected'
    const conflict = state === 'conflict'
    const haloMat = haloMesh.current?.material
    if (haloMat) {
      haloMat.color.set(conflict ? PALETTE.conflict : PALETTE.champagne)
      const haloTarget = selected ? 0.85 : conflict ? 0.75 : state === 'lit' ? 0.25 + glow * 0.35 : 0
      haloMat.opacity += (haloTarget - haloMat.opacity) * k
    }
    const clothMat = clothMesh.current?.material
    if (clothMat) {
      const emiss = selected ? 0.08 : state === 'lit' ? glow * 0.06 : 0
      clothMat.emissiveIntensity += (emiss - clothMat.emissiveIntensity) * k
    }
    const dim = state === 'dim'
    if (light.current) {
      const base = dim ? 1.2 : selected ? 9 : 3.5 + glow * 5
      const flicker = reducedMotion ? 0 : Math.sin(s.clock.elapsedTime * 7.3 + phase) * 0.06
      light.current.intensity += (base * (1 + flicker) - light.current.intensity) * k
    }
  })

  const candles = table.shape === 'rect' ? [-length * 0.32, 0, length * 0.32] : [0]

  return (
    <group position={[table.x, 0, table.z]} rotation-y={table.rotation}>
      {/* Zone rug: a soft tinted pool beneath the table. */}
      {zoneTone && (
        <mesh geometry={g.rug} material={rugMat} position-y={0.004} scale={[ext.hx + 0.25, 1, ext.hz + 0.25]} raycast={() => null} />
      )}
      <group {...events}>
        {table.shape === 'round' ? (
          <mesh ref={clothMesh} geometry={g.roundCloth} material={cloth} castShadow receiveShadow />
        ) : (
          <mesh ref={clothMesh} geometry={rectCloth(length)} material={cloth} castShadow receiveShadow />
        )}
        {poses.map((p, i) => {
          const px = table.shape === 'round' ? p.x * (ROUND_RADIUS - 0.25) / (ROUND_RADIUS + 0.47) : p.x
          const pz = table.shape === 'round' ? p.z * (ROUND_RADIUS - 0.25) / (ROUND_RADIUS + 0.47) : Math.sign(p.z) * (RECT_DEPTH / 2 - 0.17)
          const gx = px + Math.cos(p.facing) * 0.12
          const gz = pz - Math.sin(p.facing) * 0.12
          return (
            <group key={i}>
              <Chair position={[p.x, 0, p.z]} rotation={p.facing} />
              <mesh geometry={g.charger} material={m.brushedBrass} position={[px, H + 0.004, pz]} receiveShadow />
              <mesh geometry={g.plate} material={m.porcelain} position={[px, H + 0.015, pz]} receiveShadow />
              <mesh geometry={g.glass} material={m.glass} position={[gx, H, gz]} />
            </group>
          )
        })}
        {/* Centrepiece */}
        {table.shape === 'round' && <mesh geometry={g.bowl} material={m.brass} position-y={H} castShadow />}
        {flowers.map((b, i) => (
          <mesh
            key={i}
            geometry={g.bloom}
            material={b.tone === 'ivory' ? m.bloomIvory : b.tone === 'sage' ? m.bloomSage : m.bloomBlush}
            position={[b.x, b.y, b.z]}
            scale={b.s}
            castShadow
          />
        ))}
        {candles.map((x) => (
          <group key={x} position={[x, H, table.shape === 'round' ? 0.22 : 0.18]}>
            <mesh geometry={g.candle} material={m.candle} position-y={0.13} scale-y={0.24} />
            <mesh geometry={g.flame} material={m.flame} position-y={0.28} />
          </group>
        ))}
      </group>
      {/* Selection / conflict halo on the floor */}
      <mesh ref={haloMesh} material={halo} position-y={0.008} rotation-x={-Math.PI / 2} raycast={() => null}>
        <ringGeometry args={[Math.max(ext.hx, ext.hz) - 0.06, Math.max(ext.hx, ext.hz), 96]} />
      </mesh>
      {withLight && (
        <pointLight ref={light} position={[0, 1.6, 0]} color="#ffc98c" intensity={3.5} distance={5.5} decay={2} />
      )}
    </group>
  )
}

export const BanquetTable = memo(BanquetTableImpl)
