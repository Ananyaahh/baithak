import { OrbitControls } from '@react-three/drei'
import { useFrame, useThree } from '@react-three/fiber'
import { useEffect, useMemo, useRef, type ComponentRef } from 'react'
import * as THREE from 'three'

import { TABLE_BY_ID } from '../data/sampleVenue'
import { venueStore } from '../state/venueStore'
import { PALETTE } from './palette'

/**
 * Cinematic but restrained camera.
 *
 * - Opens on a three-quarter view and eases in from slightly further away.
 * - While idle, sways a few degrees back and forth (never a full spin).
 * - Orbit is damped and clamped: no panning, no going below the floor,
 *   and the azimuth stays on the open side of the room.
 * - Selecting a table drifts the view's focus partway toward it.
 * - Reduced motion: no intro move, no idle sway, focus changes are instant.
 */

const AZIMUTH = Math.PI / 4
const POLAR = 0.98
const DISTANCE = 19.5
const AZIMUTH_RANGE = 0.8
const INTRO_SECONDS = 3.2
const IDLE_SECONDS = 3
const SWAY_AMPLITUDE = 0.07
const SWAY_PERIOD = 40
const Y_AXIS = new THREE.Vector3(0, 1, 0)
// Scratch vectors reused every frame (one rig per page, so sharing is safe).
const desired = new THREE.Vector3()
const before = new THREE.Vector3()
const offset = new THREE.Vector3()
const right = new THREE.Vector3()

function initialCameraPosition(distance = DISTANCE): [number, number, number] {
  const r = distance
  return [
    r * Math.sin(POLAR) * Math.sin(AZIMUTH),
    r * Math.cos(POLAR),
    r * Math.sin(POLAR) * Math.cos(AZIMUTH),
  ]
}

export function CameraRig({ reducedMotion }: { readonly reducedMotion: boolean }) {
  const controls = useRef<ComponentRef<typeof OrbitControls>>(null)
  const camera = useThree((s) => s.camera)
  const aspect = useThree((s) => s.size.width / Math.max(1, s.size.height))

  // Narrow / portrait viewports need more distance to keep the room in frame.
  const fit = Math.min(2, Math.max(1, 1.2 / aspect))
  const distance = DISTANCE * fit
  // On wide screens, shift the room right of centre to leave space for text.
  const baseTarget = useMemo(() => {
    const shift = aspect > 1.2 ? 1.6 : 0
    return new THREE.Vector3(-shift * Math.SQRT1_2, 0.5, shift * Math.SQRT1_2)
  }, [aspect])

  const lastInteraction = useRef(-Infinity)
  const introDone = useRef(reducedMotion)

  // Place the camera once (and whenever the viewport fit changes).
  useEffect(() => {
    const start = reducedMotion ? distance : distance * 1.3
    const [x, y, z] = initialCameraPosition(start)
    camera.position.set(x + baseTarget.x, y + baseTarget.y, z + baseTarget.z)
    controls.current?.target.copy(baseTarget)
    controls.current?.update()
  }, [camera, distance, baseTarget, reducedMotion])

  useEffect(() => {
    const c = controls.current
    if (!c) return
    const onStart = () => {
      lastInteraction.current = performance.now() / 1000
      introDone.current = true
    }
    c.addEventListener('start', onStart)
    return () => c.removeEventListener('start', onStart)
  }, [])

  useFrame((state, delta) => {
    const c = controls.current
    if (!c) return
    const t = state.clock.elapsedTime
    const dt = Math.min(delta, 0.1)

    // Drift the focus toward the selected table, moving camera and target together.
    const selected = venueStore.getState().selectedTableId
    const table = selected ? TABLE_BY_ID.get(selected) : undefined
    desired.copy(baseTarget)
    if (table) {
      desired.x += (table.position[0] - desired.x) * 0.55
      desired.z += (table.position[1] - desired.z) * 0.55
      // Wide screens: aim right of the table so it sits clear of the details panel.
      if (aspect > 1.2) {
        camera.getWorldDirection(right).cross(Y_AXIS).setY(0).normalize()
        desired.addScaledVector(right, 2.4)
      }
    }
    before.copy(c.target)
    if (reducedMotion) c.target.copy(desired)
    else c.target.lerp(desired, 1 - Math.exp(-dt * 1.6))
    camera.position.add(offset.copy(c.target).sub(before))

    if (reducedMotion) return

    // Opening ease-in.
    if (!introDone.current) {
      const p = Math.min(1, t / INTRO_SECONDS)
      const eased = 1 - Math.pow(1 - p, 3)
      offset.copy(camera.position).sub(c.target)
      offset.setLength(distance * (1.3 - 0.3 * eased))
      camera.position.copy(c.target).add(offset)
      if (p >= 1) introDone.current = true
    }

    // Gentle idle sway around the vertical axis.
    const now = performance.now() / 1000
    if (now - lastInteraction.current > IDLE_SECONDS) {
      const w = (Math.PI * 2) / SWAY_PERIOD
      const dTheta = SWAY_AMPLITUDE * (Math.sin(w * t) - Math.sin(w * (t - dt)))
      offset.copy(camera.position).sub(c.target).applyAxisAngle(Y_AXIS, dTheta)
      camera.position.copy(c.target).add(offset)
    }
  })

  return (
    <>
      {/* Fog range follows the camera distance so haze stays proportional. */}
      <fog attach="fog" args={[PALETTE.background, distance * 1.25, distance * 2.6]} />
      <OrbitControls
      ref={controls}
      makeDefault
      enablePan={false}
      enableDamping
      dampingFactor={0.06}
      rotateSpeed={0.45}
      zoomSpeed={0.6}
      minDistance={distance * 0.6}
      maxDistance={distance * 1.35}
      minPolarAngle={0.55}
      maxPolarAngle={1.2}
      minAzimuthAngle={AZIMUTH - AZIMUTH_RANGE}
      maxAzimuthAngle={AZIMUTH + AZIMUTH_RANGE}
      />
    </>
  )
}
