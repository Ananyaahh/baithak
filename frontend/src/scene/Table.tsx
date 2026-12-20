import { useFrame, type ThreeEvent } from '@react-three/fiber'
import { memo, useMemo, useRef } from 'react'
import * as THREE from 'three'

import { CHAIR_RADIUS, SEATS_PER_TABLE, TABLE_RADIUS, seatAngle } from '../data/sampleVenue'
import { Chair } from './Chair'
import { venueMaterials } from './materials'
import { PALETTE } from './palette'
import { mulberry32 } from './random'

const TABLE_HEIGHT = 0.75
/** Pointer travel (px) above which a click is treated as an orbit drag. */
const DRAG_THRESHOLD = 5

interface TableGeometries {
  readonly cloth: THREE.BufferGeometry
  readonly charger: THREE.BufferGeometry
  readonly plate: THREE.BufferGeometry
  readonly glass: THREE.BufferGeometry
  readonly bowl: THREE.BufferGeometry
  readonly bloom: THREE.BufferGeometry
  readonly leaf: THREE.BufferGeometry
  readonly candle: THREE.BufferGeometry
  readonly holder: THREE.BufferGeometry
  readonly flame: THREE.BufferGeometry
  readonly halo: THREE.BufferGeometry
}

let geometries: TableGeometries | null = null

function tableGeometries(): TableGeometries {
  if (geometries) return geometries
  // Floor-length cloth with a gentle flare and a softly rounded top edge.
  const clothProfile = [
    new THREE.Vector2(0, TABLE_HEIGHT),
    new THREE.Vector2(TABLE_RADIUS - 0.03, TABLE_HEIGHT),
    new THREE.Vector2(TABLE_RADIUS, TABLE_HEIGHT - 0.02),
    new THREE.Vector2(TABLE_RADIUS + 0.01, TABLE_HEIGHT - 0.08),
    new THREE.Vector2(TABLE_RADIUS + 0.05, 0.25),
    new THREE.Vector2(TABLE_RADIUS + 0.09, 0.01),
    new THREE.Vector2(TABLE_RADIUS + 0.09, 0),
  ]
  const bowlProfile = [
    new THREE.Vector2(0, 0),
    new THREE.Vector2(0.06, 0),
    new THREE.Vector2(0.07, 0.025),
    new THREE.Vector2(0.12, 0.06),
    new THREE.Vector2(0.17, 0.095),
    new THREE.Vector2(0.18, 0.105),
  ]
  const glassProfile = [
    new THREE.Vector2(0, 0),
    new THREE.Vector2(0.03, 0),
    new THREE.Vector2(0.004, 0.006),
    new THREE.Vector2(0.004, 0.07),
    new THREE.Vector2(0.028, 0.1),
    new THREE.Vector2(0.032, 0.16),
  ]
  const flame = new THREE.SphereGeometry(0.012, 10, 8)
  flame.scale(1, 2.2, 1)
  const leaf = new THREE.SphereGeometry(0.05, 10, 8)
  leaf.scale(1.6, 0.35, 0.7)
  const halo = new THREE.RingGeometry(1.86, 1.93, 128)
  halo.rotateX(-Math.PI / 2)
  geometries = {
    // Profile is listed top-down; reverse it so lathe normals face outward.
    cloth: new THREE.LatheGeometry([...clothProfile].reverse(), 72),
    charger: new THREE.CylinderGeometry(0.155, 0.155, 0.008, 40),
    plate: new THREE.CylinderGeometry(0.115, 0.1, 0.014, 40),
    glass: new THREE.LatheGeometry([...glassProfile].reverse(), 20),
    bowl: new THREE.LatheGeometry(bowlProfile, 40),
    bloom: new THREE.IcosahedronGeometry(1, 2),
    leaf,
    candle: new THREE.CylinderGeometry(0.014, 0.016, 1, 14),
    holder: new THREE.CylinderGeometry(0.03, 0.04, 0.03, 18),
    flame,
    halo,
  }
  return geometries
}

interface Bloom {
  readonly position: [number, number, number]
  readonly scale: number
  readonly tone: 'ivory' | 'sage' | 'blush'
}

/** Deterministic flower arrangement for a given table. */
function arrangement(seed: number): readonly Bloom[] {
  const rand = mulberry32(seed)
  const blooms: Bloom[] = []
  for (let i = 0; i < 15; i++) {
    const a = rand() * Math.PI * 2
    const r = Math.sqrt(rand()) * 0.13
    const tone = rand()
    blooms.push({
      position: [Math.cos(a) * r, TABLE_HEIGHT + 0.11 + rand() * 0.06 - r * 0.25, Math.sin(a) * r],
      scale: 0.032 + rand() * 0.026,
      tone: tone < 0.55 ? 'ivory' : tone < 0.8 ? 'blush' : 'sage',
    })
  }
  return blooms
}

const CANDLES = [
  { angle: 0.4, height: 0.24 },
  { angle: 2.5, height: 0.3 },
  { angle: 4.4, height: 0.2 },
] as const

const BASE_LIGHT = 5
const HOVER_LIGHT = 7.5
const SELECTED_LIGHT = 11

export type TableHighlight = 'none' | 'hover' | 'selected'

interface TableProps {
  /** Floor position (x, z) in scene units. */
  readonly position: readonly [number, number]
  /** Stable index; seeds the flower arrangement and candle flicker phase. */
  readonly index: number
  readonly reducedMotion: boolean
  /**
   * Optional interaction wiring. The table itself is purely presentational:
   * without these it is decorative (as in the introduction scene).
   */
  readonly getHighlight?: () => TableHighlight
  readonly onHoverChange?: (hovered: boolean) => void
  readonly onSelect?: () => void
}

function TableImpl({ position, index, reducedMotion, getHighlight, onHoverChange, onSelect }: TableProps) {
  const g = tableGeometries()
  const m = venueMaterials()
  const blooms = useMemo(() => arrangement(101 + index * 17), [index])

  // Per-table cloth material so hover/selection can warm it individually.
  const cloth = useMemo(() => {
    const mat = m.linen.clone()
    mat.emissive = new THREE.Color(PALETTE.champagne)
    mat.emissiveIntensity = 0
    return mat
  }, [m.linen])
  const haloMat = useMemo(
    () =>
      new THREE.MeshBasicMaterial({
        color: PALETTE.champagne,
        transparent: true,
        opacity: 0,
        depthWrite: false,
        toneMapped: false,
      }),
    [],
  )

  const light = useRef<THREE.PointLight>(null)
  const clothMesh = useRef<THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial>>(null)
  const haloMesh = useRef<THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>>(null)
  const phase = index * 1.7

  useFrame((state, delta) => {
    const highlight = getHighlight?.() ?? 'none'
    const selected = highlight === 'selected'
    const hovered = highlight === 'hover'
    const k = 1 - Math.exp(-delta * 8)

    const halo = haloMesh.current?.material
    if (halo) {
      const target = selected ? 0.85 : hovered ? 0.4 : 0
      halo.opacity += (target - halo.opacity) * k
    }
    const linen = clothMesh.current?.material
    if (linen) {
      const target = selected ? 0.07 : hovered ? 0.035 : 0
      linen.emissiveIntensity += (target - linen.emissiveIntensity) * k
    }

    if (light.current) {
      const base = selected ? SELECTED_LIGHT : hovered ? HOVER_LIGHT : BASE_LIGHT
      const flicker = reducedMotion
        ? 0
        : Math.sin(state.clock.elapsedTime * 7.3 + phase) * 0.12 +
          Math.sin(state.clock.elapsedTime * 13.1 + phase) * 0.08
      const target = base * (1 + flicker * 0.5)
      light.current.intensity += (target - light.current.intensity) * k
    }
  })

  const onOver = onHoverChange
    ? (e: ThreeEvent<PointerEvent>) => {
        e.stopPropagation()
        onHoverChange(true)
      }
    : undefined
  const onOut = onHoverChange ? () => onHoverChange(false) : undefined
  const onClick = onSelect
    ? (e: ThreeEvent<MouseEvent>) => {
        if (e.delta > DRAG_THRESHOLD) return
        e.stopPropagation()
        onSelect()
      }
    : undefined

  const [x, z] = position

  return (
    <group position={[x, 0, z]}>
      <group onPointerOver={onOver} onPointerOut={onOut} onClick={onClick}>
        <mesh ref={clothMesh} geometry={g.cloth} material={cloth} castShadow receiveShadow />

        {Array.from({ length: SEATS_PER_TABLE }, (_, seat) => {
          const a = seatAngle(seat)
          const cx = Math.cos(a)
          const cz = Math.sin(a)
          const gx = Math.cos(a + 0.32)
          const gz = Math.sin(a + 0.32)
          return (
            <group key={seat}>
              <Chair
                position={[cx * CHAIR_RADIUS, 0, cz * CHAIR_RADIUS]}
                rotation={Math.atan2(-cx, -cz)}
              />
              <mesh
                geometry={g.charger}
                material={m.brushedBrass}
                position={[cx * 0.7, TABLE_HEIGHT + 0.004, cz * 0.7]}
                receiveShadow
              />
              <mesh
                geometry={g.plate}
                material={m.porcelain}
                position={[cx * 0.7, TABLE_HEIGHT + 0.015, cz * 0.7]}
                castShadow
                receiveShadow
              />
              <mesh
                geometry={g.glass}
                material={m.glass}
                position={[gx * 0.55, TABLE_HEIGHT, gz * 0.55]}
              />
            </group>
          )
        })}

        {/* Centerpiece: brass bowl, flowers, foliage and taper candles. */}
        <mesh
          geometry={g.bowl}
          material={m.brass}
          position={[0, TABLE_HEIGHT, 0]}
          castShadow
        />
        {blooms.map((b, i) => (
          <mesh
            key={i}
            geometry={g.bloom}
            material={b.tone === 'ivory' ? m.bloomIvory : b.tone === 'sage' ? m.bloomSage : m.bloomBlush}
            position={b.position}
            scale={b.scale}
            castShadow
          />
        ))}
        {[0, 1.3, 2.6, 3.9, 5.2].map((a) => (
          <mesh
            key={a}
            geometry={g.leaf}
            material={m.foliage}
            position={[Math.cos(a) * 0.17, TABLE_HEIGHT + 0.1, Math.sin(a) * 0.17]}
            rotation={[0, -a, -0.35]}
          />
        ))}
        {CANDLES.map((c) => {
          const cx = Math.cos(c.angle) * 0.27
          const cz = Math.sin(c.angle) * 0.27
          return (
            <group key={c.angle} position={[cx, TABLE_HEIGHT, cz]}>
              <mesh geometry={g.holder} material={m.brass} position-y={0.015} />
              <mesh
                geometry={g.candle}
                material={m.candle}
                position-y={0.03 + c.height / 2}
                scale-y={c.height}
                castShadow
              />
              <mesh geometry={g.flame} material={m.flame} position-y={0.055 + c.height} />
            </group>
          )
        })}
      </group>

      {/* Selection halo on the floor (not interactive). */}
      <mesh ref={haloMesh} geometry={g.halo} material={haloMat} position-y={0.006} raycast={() => null} />

      <pointLight
        ref={light}
        position={[0, 1.45, 0]}
        color="#ffc98c"
        intensity={BASE_LIGHT}
        distance={5.5}
        decay={2}
      />
    </group>
  )
}

export const Table = memo(TableImpl)
