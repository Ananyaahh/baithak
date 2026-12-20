import { memo, useMemo } from 'react'
import * as THREE from 'three'

import { venueMaterials } from './materials'
import { PALETTE } from './palette'
import { floorTextures, glowTexture, plasterMap } from './textures'

/**
 * The room itself: stone floor with brass inlay, two architectural walls
 * (pilasters, panel mouldings, cornice, baseboard and lit sconces) and
 * floral urns in the far corner. The near sides stay open so the camera
 * always looks into the room; fog dissolves the floor edge.
 */

const FLOOR_SIZE = 80
const WALL_OFFSET = 8.6 // walls stand at x = -WALL_OFFSET and z = -WALL_OFFSET
const WALL_LENGTH = 19
const WALL_HEIGHT = 5.2
const PILASTER_SPACING = 3.8
const DEFAULT_INLAY_HALF = 6.6

function useArchitectureMaterials() {
  return useMemo(() => {
    const floor = floorTextures()
    return {
      floor: new THREE.MeshStandardMaterial({
        map: floor.map,
        roughnessMap: floor.roughnessMap,
        metalnessMap: floor.metalnessMap,
        roughness: 1,
        metalness: 1,
        envMapIntensity: 0.6,
      }),
      wall: new THREE.MeshStandardMaterial({
        map: plasterMap(),
        roughness: 0.95,
      }),
      moulding: new THREE.MeshStandardMaterial({ color: '#2f3335', roughness: 0.7 }),
      baseboard: new THREE.MeshStandardMaterial({ color: '#1d2022', roughness: 0.55 }),
      sconceGlass: new THREE.MeshBasicMaterial({ color: '#ffd8a3', toneMapped: false }),
      wash: new THREE.MeshBasicMaterial({
        map: glowTexture(),
        color: PALETTE.champagne,
        transparent: true,
        opacity: 0.5,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        toneMapped: false,
      }),
    }
  }, [])
}

type Mats = ReturnType<typeof useArchitectureMaterials>

/** One wall, built along local +X with its face pointing to local +Z. */
function Wall({ mats }: { readonly mats: Mats }) {
  const brass = venueMaterials().brushedBrass
  const pilasterXs: number[] = []
  for (let x = -WALL_LENGTH / 2 + 1.6; x <= WALL_LENGTH / 2 - 0.5; x += PILASTER_SPACING) {
    pilasterXs.push(x)
  }
  const panels = pilasterXs.slice(0, -1).map((x, i) => (x + pilasterXs[i + 1]) / 2)
  const panelW = PILASTER_SPACING - 1.25
  const panelH = 2.3
  const panelY = 2.05
  const frame = 0.05

  return (
    <group>
      {/* Wall body */}
      <mesh position={[0, WALL_HEIGHT / 2, -0.15]} material={mats.wall} receiveShadow>
        <boxGeometry args={[WALL_LENGTH, WALL_HEIGHT, 0.3]} />
      </mesh>
      {/* Baseboard with a fine brass reveal */}
      <mesh position={[0, 0.14, 0.03]} material={mats.baseboard} receiveShadow>
        <boxGeometry args={[WALL_LENGTH, 0.28, 0.06]} />
      </mesh>
      <mesh position={[0, 0.285, 0.055]} material={brass}>
        <boxGeometry args={[WALL_LENGTH, 0.012, 0.012]} />
      </mesh>
      {/* Chair rail and cornice */}
      <mesh position={[0, 0.82, 0.03]} material={mats.moulding} castShadow receiveShadow>
        <boxGeometry args={[WALL_LENGTH, 0.06, 0.06]} />
      </mesh>
      <mesh position={[0, WALL_HEIGHT - 0.2, 0.06]} material={mats.moulding} receiveShadow>
        <boxGeometry args={[WALL_LENGTH, 0.4, 0.12]} />
      </mesh>

      {/* Recessed panel mouldings between pilasters */}
      {panels.map((x) => (
        <group key={x} position={[x, panelY + 0.4, 0.015]}>
          <mesh position={[0, panelH / 2, 0]} material={mats.moulding}>
            <boxGeometry args={[panelW, frame, 0.03]} />
          </mesh>
          <mesh position={[0, -panelH / 2, 0]} material={mats.moulding}>
            <boxGeometry args={[panelW, frame, 0.03]} />
          </mesh>
          <mesh position={[-panelW / 2, 0, 0]} material={mats.moulding}>
            <boxGeometry args={[frame, panelH, 0.03]} />
          </mesh>
          <mesh position={[panelW / 2, 0, 0]} material={mats.moulding}>
            <boxGeometry args={[frame, panelH, 0.03]} />
          </mesh>
        </group>
      ))}

      {/* Pilasters with brass sconces and a soft wash of light */}
      {pilasterXs.map((x) => (
        <group key={x} position={[x, 0, 0]}>
          <mesh position={[0, WALL_HEIGHT / 2, 0.09]} material={mats.moulding} castShadow receiveShadow>
            <boxGeometry args={[0.5, WALL_HEIGHT, 0.18]} />
          </mesh>
          <mesh position={[0, 0.2, 0.12]} material={mats.baseboard}>
            <boxGeometry args={[0.6, 0.4, 0.26]} />
          </mesh>
          <mesh position={[0, 2.75, 0.2]} material={brass}>
            <boxGeometry args={[0.08, 0.22, 0.03]} />
          </mesh>
          <mesh position={[0, 2.82, 0.27]} material={mats.sconceGlass}>
            <cylinderGeometry args={[0.035, 0.045, 0.16, 16]} />
          </mesh>
          <mesh position={[0, 2.95, 0.185]} material={mats.wash} raycast={() => null}>
            <planeGeometry args={[1.5, 2.2]} />
          </mesh>
        </group>
      ))}
    </group>
  )
}

function FloralUrn({ position, scale = 1 }: { readonly position: [number, number, number]; readonly scale?: number }) {
  const m = venueMaterials()
  return (
    <group position={position} scale={scale}>
      <mesh position={[0, 0.45, 0]} material={m.brushedBrass} castShadow receiveShadow>
        <cylinderGeometry args={[0.22, 0.28, 0.9, 32]} />
      </mesh>
      <mesh position={[0, 0.95, 0]} material={m.brass} castShadow>
        <cylinderGeometry args={[0.34, 0.2, 0.18, 32]} />
      </mesh>
      {[
        [0, 1.22, 0, 0.32, m.foliage],
        [0.2, 1.12, 0.12, 0.2, m.foliage],
        [-0.18, 1.15, -0.1, 0.22, m.foliage],
        [0.06, 1.42, -0.08, 0.15, m.bloomIvory],
        [-0.14, 1.3, 0.16, 0.12, m.bloomBlush],
        [0.2, 1.32, -0.14, 0.11, m.bloomIvory],
        [-0.02, 1.48, 0.12, 0.1, m.bloomSage],
      ].map(([x, y, z, r, mat], i) => (
        <mesh
          key={i}
          position={[x as number, y as number, z as number]}
          scale={r as number}
          material={mat as THREE.Material}
          castShadow
        >
          <icosahedronGeometry args={[1, 2]} />
        </mesh>
      ))}
    </group>
  )
}

interface VenueModelProps {
  /** Half-size of the square brass floor inlay framing the table area. */
  readonly inlayHalf?: number
}

function VenueModelImpl({ inlayHalf = DEFAULT_INLAY_HALF }: VenueModelProps) {
  const mats = useArchitectureMaterials()
  const brass = venueMaterials().brushedBrass
  const inlay: [number, number, number, number][] = [
    // x, z, width (x), depth (z)
    [0, -inlayHalf, inlayHalf * 2, 0.035],
    [0, inlayHalf, inlayHalf * 2, 0.035],
    [-inlayHalf, 0, 0.035, inlayHalf * 2],
    [inlayHalf, 0, 0.035, inlayHalf * 2],
  ]

  return (
    <group>
      <mesh rotation-x={-Math.PI / 2} material={mats.floor} receiveShadow>
        <planeGeometry args={[FLOOR_SIZE, FLOOR_SIZE]} />
      </mesh>

      {inlay.map(([x, z, w, d]) => (
        <mesh key={`${x}:${z}`} position={[x, 0.002, z]} material={brass} receiveShadow>
          <boxGeometry args={[w, 0.004, d]} />
        </mesh>
      ))}

      {/* Back-left wall (faces +X) and back-right wall (faces +Z). */}
      <group position={[-WALL_OFFSET, 0, 0.6]} rotation-y={Math.PI / 2}>
        <Wall mats={mats} />
      </group>
      <group position={[0.6, 0, -WALL_OFFSET]}>
        <Wall mats={mats} />
      </group>

      <FloralUrn position={[-WALL_OFFSET + 1.1, 0, -WALL_OFFSET + 1.1]} scale={1.15} />
      <FloralUrn position={[-WALL_OFFSET + 0.8, 0, 5.2]} />
      <FloralUrn position={[5.2, 0, -WALL_OFFSET + 0.8]} />
    </group>
  )
}

export const VenueModel = memo(VenueModelImpl)
