import { memo } from 'react'
import * as THREE from 'three'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import { RoundedBoxGeometry } from 'three/examples/jsm/geometries/RoundedBoxGeometry.js'

import { venueMaterials } from './materials'

/**
 * A Chiavari-style banquet chair: slim brass frame with an upholstered seat.
 *
 * All frame parts are merged into a single geometry (and the cushion into
 * another), so each chair costs two draw calls instead of ~15.
 * Local space: origin on the floor, the seat faces +Z.
 */

interface ChairGeometries {
  readonly frame: THREE.BufferGeometry
  readonly cushion: THREE.BufferGeometry
}

let geometries: ChairGeometries | null = null

function rod(
  radius: number,
  length: number,
  position: [number, number, number],
  axis: 'x' | 'y' | 'z' = 'y',
): THREE.BufferGeometry {
  const g = new THREE.CylinderGeometry(radius, radius, length, 10)
  if (axis === 'x') g.rotateZ(Math.PI / 2)
  if (axis === 'z') g.rotateX(Math.PI / 2)
  g.translate(...position)
  return g
}

function chairGeometries(): ChairGeometries {
  if (geometries) return geometries
  const seatY = 0.45
  const w = 0.2 // half width
  const d = 0.19 // half depth
  const top = 0.94
  const parts: THREE.BufferGeometry[] = [
    // Legs (back legs continue up as the back uprights).
    rod(0.013, seatY, [-w, seatY / 2, d]),
    rod(0.013, seatY, [w, seatY / 2, d]),
    rod(0.014, top, [-w * 0.92, top / 2, -d]),
    rod(0.014, top, [w * 0.92, top / 2, -d]),
    // Seat frame.
    rod(0.012, w * 2, [0, seatY - 0.02, d], 'x'),
    rod(0.012, w * 2, [0, seatY - 0.02, -d], 'x'),
    rod(0.012, d * 2, [-w, seatY - 0.02, 0], 'z'),
    rod(0.012, d * 2, [w, seatY - 0.02, 0], 'z'),
    // Stretchers.
    rod(0.008, d * 2, [-w, 0.16, 0], 'z'),
    rod(0.008, d * 2, [w, 0.16, 0], 'z'),
    // Back rails and spindles.
    rod(0.011, w * 1.84, [0, top - 0.01, -d], 'x'),
    rod(0.009, w * 1.84, [0, 0.64, -d], 'x'),
    rod(0.007, 0.28, [-0.075, 0.79, -d]),
    rod(0.007, 0.28, [0, 0.79, -d]),
    rod(0.007, 0.28, [0.075, 0.79, -d]),
  ]
  const frame = mergeGeometries(parts)
  for (const p of parts) p.dispose()
  if (!frame) throw new Error('Could not merge chair frame geometry')

  const cushion = new RoundedBoxGeometry(w * 2 - 0.01, 0.055, d * 2 - 0.005, 3, 0.022)
  cushion.translate(0, seatY + 0.012, 0)

  geometries = { frame, cushion }
  return geometries
}

interface ChairProps {
  readonly position: [number, number, number]
  /** Y rotation in radians. */
  readonly rotation: number
}

function ChairImpl({ position, rotation }: ChairProps) {
  const { frame, cushion } = chairGeometries()
  const m = venueMaterials()
  return (
    <group position={position} rotation-y={rotation}>
      <mesh geometry={frame} material={m.brass} castShadow />
      <mesh geometry={cushion} material={m.cushion} castShadow receiveShadow />
    </group>
  )
}

export const Chair = memo(ChairImpl)
