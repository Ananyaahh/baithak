import { Html } from '@react-three/drei'
import { useFrame, type ThreeEvent } from '@react-three/fiber'
import { memo, useMemo, useRef } from 'react'
import * as THREE from 'three'

import { GUESTS, markerPosition, type SampleGuest } from '../data/sampleVenue'
import { markerMode, useVenue, venueStore, type MarkerMode } from '../state/venueStore'
import { PALETTE } from './palette'
import { glowTexture } from './textures'

/**
 * Stylized guest markers floating above each occupied chair: a small lit
 * core inside a fine halo ring, a hairline stem down to the seat and a soft
 * glow. Visual state transitions are interpolated in the render loop; React
 * only re-renders a marker when its label visibility changes.
 */

const DRAG_THRESHOLD = 5
const STEM_LENGTH = 0.5

interface ModeStyle {
  readonly color: string
  readonly scale: number
  readonly glow: number
  readonly opacity: number
}

const STYLES: Record<MarkerMode, ModeStyle> = {
  idle: { color: PALETTE.ivory, scale: 1, glow: 0.35, opacity: 0.9 },
  table: { color: PALETTE.champagne, scale: 1.1, glow: 0.55, opacity: 1 },
  dim: { color: '#8d8579', scale: 0.85, glow: 0.08, opacity: 0.35 },
  hover: { color: PALETTE.sage, scale: 1.35, glow: 0.75, opacity: 1 },
  focus: { color: PALETTE.champagne, scale: 1.55, glow: 1, opacity: 1 },
  companion: { color: PALETTE.champagne, scale: 1.2, glow: 0.7, opacity: 1 },
  conflict: { color: PALETTE.conflict, scale: 1.2, glow: 0.6, opacity: 1 },
}

const scratchColor = new THREE.Color()

const LABELLED: ReadonlySet<MarkerMode> = new Set(['hover', 'focus', 'companion', 'conflict'])

let shared: {
  core: THREE.SphereGeometry
  halo: THREE.TorusGeometry
  stem: THREE.CylinderGeometry
  hit: THREE.SphereGeometry
  hitMat: THREE.MeshBasicMaterial
} | null = null

function sharedGeometry() {
  if (shared) return shared
  const halo = new THREE.TorusGeometry(0.13, 0.008, 8, 48)
  halo.rotateX(Math.PI / 2)
  shared = {
    core: new THREE.SphereGeometry(0.06, 20, 16),
    halo,
    stem: new THREE.CylinderGeometry(0.0035, 0.0035, STEM_LENGTH, 6),
    hit: new THREE.SphereGeometry(0.24, 10, 8),
    hitMat: new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false, colorWrite: false }),
  }
  return shared
}

interface MarkerProps {
  readonly guest: SampleGuest
  readonly index: number
  readonly reducedMotion: boolean
}

function GuestMarker({ guest, index, reducedMotion }: MarkerProps) {
  const geo = sharedGeometry()
  const position = useMemo(() => markerPosition(guest), [guest])
  const mode = useVenue((s) => markerMode(s, guest.id))
  const showLabel = LABELLED.has(mode)

  const mats = useMemo(() => {
    const base = { transparent: true, toneMapped: false, depthWrite: false }
    return {
      core: new THREE.MeshBasicMaterial({ ...base, color: PALETTE.ivory }),
      halo: new THREE.MeshBasicMaterial({ ...base, color: PALETTE.champagne }),
      stem: new THREE.MeshBasicMaterial({ ...base, color: PALETTE.champagne, opacity: 0.3 }),
      glow: new THREE.SpriteMaterial({
        map: glowTexture(),
        color: PALETTE.champagne,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        toneMapped: false,
      }),
    }
  }, [])

  const bob = useRef<THREE.Group>(null)
  const scaled = useRef<THREE.Group>(null)
  const glow = useRef<THREE.Sprite>(null)
  const core = useRef<THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>>(null)
  const halo = useRef<THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>>(null)
  const stem = useRef<THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>>(null)

  useFrame((state, delta) => {
    const style = STYLES[markerMode(venueStore.getState(), guest.id)]
    const k = 1 - Math.exp(-delta * 9)
    scratchColor.set(style.color)
    const fade: [THREE.Material & { color: THREE.Color } | undefined, number][] = [
      [core.current?.material, style.opacity],
      [halo.current?.material, style.opacity * 0.85],
      [stem.current?.material, style.opacity * 0.3],
      [glow.current?.material, style.glow * 0.55],
    ]
    for (const [mat, opacity] of fade) {
      if (!mat) continue
      mat.color.lerp(scratchColor, k)
      mat.opacity += (opacity - mat.opacity) * k
    }

    if (scaled.current) {
      const s = scaled.current.scale.x + (style.scale - scaled.current.scale.x) * k
      scaled.current.scale.setScalar(s)
    }
    if (glow.current) glow.current.scale.setScalar(0.5 + style.glow * 0.35)
    if (bob.current) {
      bob.current.position.y = reducedMotion
        ? 0
        : Math.sin(state.clock.elapsedTime * 1.1 + index * 0.9) * 0.025
      if (!reducedMotion) scaled.current?.rotateY(delta * 0.4)
    }
  })

  const onOver = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation()
    venueStore.hoverGuest(guest.id)
  }
  const onOut = () => {
    if (venueStore.getState().hoveredGuestId === guest.id) venueStore.hoverGuest(null)
  }
  const onClick = (e: ThreeEvent<MouseEvent>) => {
    if (e.delta > DRAG_THRESHOLD) return
    e.stopPropagation()
    venueStore.toggleGuest(guest.id)
  }

  return (
    <group position={position} name={`guest-${guest.id}`}>
      <mesh
        ref={stem}
        geometry={geo.stem}
        material={mats.stem}
        position-y={-STEM_LENGTH / 2 - 0.08}
        raycast={() => null}
      />
      <group ref={bob}>
        <group ref={scaled}>
          <mesh ref={core} geometry={geo.core} material={mats.core} raycast={() => null} />
          <mesh ref={halo} geometry={geo.halo} material={mats.halo} raycast={() => null} />
        </group>
        <sprite ref={glow} material={mats.glow} raycast={() => null} />
        <mesh
          geometry={geo.hit}
          material={geo.hitMat}
          onPointerOver={onOver}
          onPointerOut={onOut}
          onClick={onClick}
        />
        {showLabel && (
          <Html
            center
            position={[0, 0.3, 0]}
            zIndexRange={[8, 0]}
            style={{ pointerEvents: 'none' }}
          >
            <span className={`guest-label guest-label--${mode}`}>{guest.name}</span>
          </Html>
        )}
      </group>
    </group>
  )
}

const Marker = memo(GuestMarker)

function GuestMarkersImpl({ reducedMotion }: { readonly reducedMotion: boolean }) {
  return (
    <group>
      {GUESTS.map((g, i) => (
        <Marker key={g.id} guest={g} index={i} reducedMotion={reducedMotion} />
      ))}
    </group>
  )
}

export const GuestMarkers = memo(GuestMarkersImpl)
