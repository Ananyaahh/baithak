import { Sparkles } from '@react-three/drei'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { useMemo, useRef } from 'react'
import * as THREE from 'three'

import { Chandelier } from './Chandelier'
import { Lighting } from './Lighting'
import { PALETTE } from './palette'
import { Table } from './Table'
import { VenueModel } from './VenueModel'

/**
 * Cinematic introduction scene (Page 1).
 *
 * Purely presentational: no selection, guests or data. A scripted camera
 * glides in from high and far toward the arranged tables while the room's
 * light rises from darkness (tone-mapping exposure), leaving only the
 * candle flames and sconces visible at first. Afterwards the view breathes
 * with a slow sway and a gentle pointer parallax.
 */

/** Presentation layout: two staggered rows of three with a pair between. */
const LAYOUT: readonly (readonly [number, number])[] = [
  [-4.6, -4.3],
  [0.4, -4.6],
  [5.3, -4.0],
  [-2.1, 0.4],
  [2.9, 0.6],
  [-4.6, 5.0],
  [0.4, 5.2],
  [5.3, 5.0],
]

const CHANDELIER_HEIGHT = 3.9

const TARGET = new THREE.Vector3(-0.6, 1.1, -0.6)
const AZIMUTH = Math.PI / 4
// Start high above the room, then descend toward an almost eye-level view
// looking across the tables to the far corner.
const START = { distance: 30, polar: 0.72, azimuth: AZIMUTH + 0.3 }
const END = { distance: 15.5, polar: 1.2, azimuth: AZIMUTH + 0.04 }

/** Timeline (seconds after the first rendered frame). */
const LIGHT_START = 0.4
const LIGHT_DURATION = 5.5
const MOVE_START = 0.3
const MOVE_DURATION = 9

const easeInOutCubic = (x: number) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2)
const clamp01 = (x: number) => Math.min(1, Math.max(0, x))
const lerp = (a: number, b: number, t: number) => a + (b - a) * t

const scratchOffset = new THREE.Vector3()
const scratchSpherical = new THREE.Spherical()
const scratchRight = new THREE.Vector3()

interface DirectorProps {
  readonly reducedMotion: boolean
  readonly onReady: () => void
}

/** Drives the camera path and the light-up reveal. Renders nothing. */
function Director({ reducedMotion, onReady }: DirectorProps) {
  const aspect = useThree((s) => s.size.width / Math.max(1, s.size.height))
  // Portrait screens pull back so the room stays in frame; wide screens shift
  // the room right of centre to leave space for the title.
  const fit = Math.min(2, Math.max(1, 1.2 / aspect))
  const shift = useMemo(() => (aspect > 1.2 ? 2.4 : 0), [aspect])

  const startedAt = useRef<number | null>(null)
  const parallax = useRef({ x: 0, y: 0 })

  useFrame((state, delta) => {
    const now = state.clock.elapsedTime
    if (startedAt.current === null) {
      startedAt.current = now
      onReady()
    }
    const t = now - startedAt.current

    // Light rises from darkness.
    const light = reducedMotion ? 1 : easeInOutCubic(clamp01((t - LIGHT_START) / LIGHT_DURATION))
    state.gl.toneMappingExposure = 0.02 + light * 0.98

    // Camera glide along a spherical path toward the tables.
    const p = reducedMotion ? 1 : easeInOutCubic(clamp01((t - MOVE_START) / MOVE_DURATION))
    const settle = reducedMotion ? 0 : clamp01((t - MOVE_START - MOVE_DURATION * 0.7) / 3)
    const sway = Math.sin(t * ((Math.PI * 2) / 46)) * 0.06 * settle
    scratchSpherical.set(
      lerp(START.distance, END.distance, p) * fit,
      lerp(START.polar, END.polar, p),
      lerp(START.azimuth, END.azimuth, p) + sway,
    )

    // Soft pointer parallax once the camera has arrived.
    const k = 1 - Math.exp(-Math.min(delta, 0.1) * 2)
    const px = reducedMotion ? 0 : state.pointer.x * settle
    const py = reducedMotion ? 0 : state.pointer.y * settle
    parallax.current.x += (px - parallax.current.x) * k
    parallax.current.y += (py - parallax.current.y) * k
    scratchSpherical.theta += parallax.current.x * -0.04
    scratchSpherical.phi += parallax.current.y * 0.025

    const cam = state.camera
    scratchOffset.setFromSpherical(scratchSpherical)
    cam.position.copy(TARGET).add(scratchOffset)
    // Shift along the screen-right axis so the room composes beside the text.
    scratchRight.set(Math.cos(scratchSpherical.theta), 0, -Math.sin(scratchSpherical.theta))
    cam.position.addScaledVector(scratchRight, -shift)
    cam.lookAt(scratchOffset.copy(TARGET).addScaledVector(scratchRight, -shift))
  })

  return null
}

export interface IntroSceneProps {
  readonly reducedMotion: boolean
  /** Called once the first frame has rendered (the reveal begins). */
  readonly onReady: () => void
}

export default function IntroScene({ reducedMotion, onReady }: IntroSceneProps) {
  return (
    <Canvas
      shadows="percentage"
      dpr={[1, 1.75]}
      gl={{ antialias: true, powerPreference: 'high-performance', toneMappingExposure: 0.02 }}
      camera={{ fov: 30, near: 0.5, far: 120, position: [20, 26, 20] }}
    >
      <color attach="background" args={['#0d0f11']} />
      <fog attach="fog" args={[PALETTE.background, 24, 58]} />

      <Lighting />
      <VenueModel inlayHalf={7.4} />
      {LAYOUT.map((position, i) => (
        <Table key={i} position={position} index={i} reducedMotion={reducedMotion} />
      ))}
      {LAYOUT.map(([x, z], i) => (
        <Chandelier
          key={i}
          position={[x, CHANDELIER_HEIGHT, z]}
          index={i}
          reducedMotion={reducedMotion}
        />
      ))}

      {/* Faint motes drifting in the warm light. */}
      <Sparkles
        count={70}
        scale={[18, 4, 16]}
        position={[0.4, 2.4, 0.4]}
        size={2.2}
        speed={reducedMotion ? 0 : 0.18}
        opacity={0.35}
        color={PALETTE.champagne}
        noise={0.6}
      />

      <Director reducedMotion={reducedMotion} onReady={onReady} />
    </Canvas>
  )
}
