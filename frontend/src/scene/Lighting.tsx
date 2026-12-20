import { Environment, Lightformer } from '@react-three/drei'
import { memo } from 'react'

/**
 * Warm, low-key event lighting.
 *
 * - A soft hemisphere fill keeps shadows from going fully black.
 * - One warm key light casts the only real-time shadows.
 * - A cool, dim rim separates silhouettes from the dark walls.
 * - A tiny local environment of light panels gives brass and porcelain
 *   believable reflections without downloading an HDR file.
 * Each table adds its own candle-coloured point light (see Table.tsx).
 */
function LightingImpl() {
  return (
    <>
      <hemisphereLight args={['#5a554e', '#0b0d0e', 0.8]} />
      <directionalLight
        position={[9, 14, 7]}
        color="#ffd8a6"
        intensity={1.5}
        castShadow
        shadow-mapSize={[2048, 2048]}
        shadow-camera-left={-11}
        shadow-camera-right={11}
        shadow-camera-top={11}
        shadow-camera-bottom={-11}
        shadow-camera-near={2}
        shadow-camera-far={40}
        shadow-bias={-0.0004}
        shadow-normalBias={0.025}
      />
      <directionalLight position={[-10, 6, -3]} color="#93a7b3" intensity={0.22} />

      <Environment resolution={128} frames={1} environmentIntensity={0.55}>
        <Lightformer form="rect" intensity={2.2} color="#ffe2b8" position={[0, 6, 0]} rotation-x={Math.PI / 2} scale={[10, 10, 1]} />
        <Lightformer form="rect" intensity={0.9} color="#ffd29a" position={[8, 2, 4]} rotation-y={-Math.PI / 2} scale={[6, 2, 1]} />
        <Lightformer form="rect" intensity={0.5} color="#9fb2bd" position={[-8, 2, -4]} rotation-y={Math.PI / 2} scale={[6, 2, 1]} />
        <Lightformer form="ring" intensity={1.2} color="#ffcf8f" position={[0, 3, 8]} scale={3} />
      </Environment>
    </>
  )
}

export const Lighting = memo(LightingImpl)
