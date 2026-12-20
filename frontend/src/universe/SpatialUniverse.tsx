import { Billboard, Html, Line, OrbitControls, Sparkles } from '@react-three/drei'
import { Canvas, useFrame, useThree, type ThreeEvent } from '@react-three/fiber'
import { createContext, memo, useContext, useEffect, useMemo, useRef, useState, type ComponentRef, type RefObject } from 'react'
import * as THREE from 'three'

import { PALETTE } from '../scene/palette'
import { mulberry32 } from '../scene/random'
import { glowTexture } from '../scene/textures'
import type { Rsvp } from '../state/guests/model'
import {
  LABELLED_STATES,
  type LinkKind,
  type NodeState,
  type UniverseCluster,
  type UniverseLink,
  type UniverseNode,
  type UniverseRendererProps,
} from './types'

/**
 * Spatial (WebGL) renderer for the Guest Universe.
 *
 * Guests float as points of light above a fine polar "star chart". Each sits
 * on a hairline stem so its height reads as depth. Households are halos that
 * can be dragged as a whole; companion wishes arc upward in champagne, and
 * keep-apart rules dip downward as dashed terracotta.
 *
 * Interpolation happens in the render loop; React only re-renders a node when
 * its state or target position changes.
 */

const GROUND = -4.2
const DRAG_THRESHOLD = 5
const BG = '#0d0f11'

interface Controls {
  enabled: boolean
  target: THREE.Vector3
  update: () => unknown
  addEventListener: (type: string, listener: () => void) => void
  removeEventListener: (type: string, listener: () => void) => void
}

type Live = Map<string, THREE.Vector3>

export interface SpatialUniverseProps extends UniverseRendererProps {
  /** Screen space covered by overlays on each side, in CSS pixels. */
  readonly insetLeft: number
  readonly insetRight: number
}

/* -------------------------------------------------------------------------
 * Shared resources
 * ---------------------------------------------------------------------- */

const UP = new THREE.Vector3(0, 1, 0)
const GUEST_HIT = { guest: true }
/**
 * drei's Html ignores `pointerEvents` outside transform mode, and an overlay
 * element under the cursor makes R3F compute the pointer against that element.
 * Labels must never intercept the pointer, so both wrappers opt out.
 */
const PASS_THROUGH = { wrapperClass: 'su-html', style: { pointerEvents: 'none' as const } }

/**
 * Html labels mount into a layer this component owns. drei's default target
 * (the canvas's event source) is disconnected before the scene unmounts,
 * which makes each label re-mount mid-teardown and throw. A stable portal
 * that is never reset avoids that.
 */
type LabelLayer = { current: HTMLDivElement }
const LabelLayerContext = createContext<LabelLayer | undefined>(undefined)
function useLabelLayer() {
  return useContext(LabelLayerContext)
}
const scratchPlane = new THREE.Plane()
const scratchHit = new THREE.Vector3()
const scratchA = new THREE.Vector3()
const scratchB = new THREE.Vector3()
const scratchC = new THREE.Vector3()
const scratchRight = new THREE.Vector3()

const COLORS = {
  confirmed: new THREE.Color('#EED6A6'),
  invited: new THREE.Color(PALETTE.ivory),
  declined: new THREE.Color('#77716a'),
  champagne: new THREE.Color(PALETTE.champagne),
  bright: new THREE.Color('#FFE7B8'),
  ivory: new THREE.Color(PALETTE.ivory),
  conflict: new THREE.Color(PALETTE.conflict),
  grey: new THREE.Color('#5c5853'),
  sage: new THREE.Color(PALETTE.sage),
}

interface NodeStyle {
  readonly scale: number
  readonly glow: number
  readonly opacity: number
  readonly color: THREE.Color | null
}

const NODE_STYLES: Record<NodeState, NodeStyle> = {
  idle: { scale: 1, glow: 0.5, opacity: 1, color: null },
  selected: { scale: 1.6, glow: 1.15, opacity: 1, color: COLORS.bright },
  household: { scale: 1.15, glow: 0.7, opacity: 1, color: COLORS.ivory },
  prefer: { scale: 1.25, glow: 0.85, opacity: 1, color: COLORS.champagne },
  apart: { scale: 1.25, glow: 0.8, opacity: 1, color: COLORS.conflict },
  candidate: { scale: 1.05, glow: 0.55, opacity: 1, color: null },
  target: { scale: 1.5, glow: 1.05, opacity: 1, color: COLORS.bright },
  invalid: { scale: 0.8, glow: 0.04, opacity: 0.2, color: COLORS.grey },
  dim: { scale: 0.85, glow: 0.1, opacity: 0.3, color: null },
  muted: { scale: 0.75, glow: 0.04, opacity: 0.14, color: null },
}

const RSVP_GLOW: Record<Rsvp, number> = { confirmed: 1, invited: 0.75, declined: 0.2 }

let geo: {
  core: THREE.SphereGeometry
  ring: THREE.RingGeometry
  arcs: THREE.RingGeometry[]
  burst: THREE.RingGeometry
  stem: THREE.CylinderGeometry
  foot: THREE.RingGeometry
  hit: THREE.SphereGeometry
  halo: THREE.BufferGeometry
  haloHit: THREE.TorusGeometry
  hidden: THREE.MeshBasicMaterial
} | null = null

function shared() {
  if (geo) return geo
  const circle: THREE.Vector3[] = []
  for (let i = 0; i < 128; i++) {
    const a = (i / 128) * Math.PI * 2
    circle.push(new THREE.Vector3(Math.cos(a), 0, Math.sin(a)))
  }
  const halo = new THREE.BufferGeometry().setFromPoints(circle)
  // Dash distances along the unit circle, for the dashed household halos.
  const step = 2 * Math.sin(Math.PI / 128)
  halo.setAttribute('lineDistance', new THREE.Float32BufferAttribute(circle.map((_, i) => i * step), 1))
  const haloHit = new THREE.TorusGeometry(1, 0.1, 6, 64)
  haloHit.rotateX(Math.PI / 2)
  const foot = new THREE.RingGeometry(0.07, 0.1, 24)
  foot.rotateX(-Math.PI / 2)
  geo = {
    core: new THREE.SphereGeometry(0.15, 24, 16),
    ring: new THREE.RingGeometry(0.27, 0.29, 64),
    // Invited guests wear a broken ring: three arcs.
    arcs: [0, 1, 2].map((i) => new THREE.RingGeometry(0.27, 0.29, 20, 1, (i * Math.PI * 2) / 3 + 0.25, 1.6)),
    burst: new THREE.RingGeometry(0.3, 0.315, 64),
    stem: new THREE.CylinderGeometry(0.006, 0.006, 1, 4),
    foot,
    hit: new THREE.SphereGeometry(0.5, 10, 8),
    halo,
    haloHit,
    hidden: new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false, colorWrite: false }),
  }
  return geo
}

let gridGeometry: THREE.BufferGeometry | null = null

/** Polar grid of fine rings and radial rules, fading toward the edge. */
function polarGrid(): THREE.BufferGeometry {
  if (gridGeometry) return gridGeometry
  const positions: number[] = []
  const colors: number[] = []
  const R = 42
  const fade = (r: number) => Math.max(0, 1 - r / R) ** 1.6
  const push = (x: number, z: number, r: number, strength: number) => {
    positions.push(x, 0, z)
    const k = fade(r) * strength
    colors.push(0.84 * k, 0.72 * k, 0.53 * k)
  }
  for (let r = 1.5; r <= R; r += r < 3 ? 1.5 : 3) {
    const strength = r % 12 === 0 ? 0.5 : 0.26
    const steps = Math.round(r * 10)
    for (let i = 0; i < steps; i++) {
      const a0 = (i / steps) * Math.PI * 2
      const a1 = ((i + 1) / steps) * Math.PI * 2
      push(Math.cos(a0) * r, Math.sin(a0) * r, r, strength)
      push(Math.cos(a1) * r, Math.sin(a1) * r, r, strength)
    }
  }
  for (let i = 0; i < 48; i++) {
    const a = (i / 48) * Math.PI * 2
    const strength = i % 4 === 0 ? 0.32 : 0.14
    const start = i % 4 === 0 ? 0.6 : 3
    for (let r = start; r < R; r += 1.5) {
      const r2 = r + 1.5
      const near = (x: number) => strength * Math.min(1, x / 4.5)
      push(Math.cos(a) * r, Math.sin(a) * r, r, near(r))
      push(Math.cos(a) * r2, Math.sin(a) * r2, r2, near(r2))
    }
  }
  gridGeometry = new THREE.BufferGeometry()
  gridGeometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  gridGeometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3))
  return gridGeometry
}

let starGeometry: THREE.BufferGeometry | null = null

function starField(): THREE.BufferGeometry {
  if (starGeometry) return starGeometry
  const rand = mulberry32(31415)
  const positions: number[] = []
  for (let i = 0; i < 900; i++) {
    const u = rand() * 2 - 1
    const t = rand() * Math.PI * 2
    const r = 70 + rand() * 50
    const s = Math.sqrt(1 - u * u)
    positions.push(Math.cos(t) * s * r, Math.abs(u) * r * 0.8 - 10, Math.sin(t) * s * r)
  }
  starGeometry = new THREE.BufferGeometry()
  starGeometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  return starGeometry
}

/** Orbit controls are paused while a guest or household is being dragged. */
function setControlsEnabled(get: () => { controls: unknown }, enabled: boolean) {
  const controls = get().controls as Controls | null
  if (controls) controls.enabled = enabled
}

function damp(rate: number, dt: number, reduced: boolean): number {
  return reduced ? 1 : 1 - Math.exp(-rate * dt)
}

/* -------------------------------------------------------------------------
 * Guest node
 * ---------------------------------------------------------------------- */

interface NodeProps {
  readonly node: UniverseNode
  readonly live: RefObject<Live>
  readonly hovered: boolean
  readonly showLabel: boolean
  readonly reducedMotion: boolean
  readonly onHover: (id: string | null) => void
  readonly onActivate: (id: string) => void
  readonly onMove: UniverseRendererProps['onMove']
  readonly renderPreview: UniverseRendererProps['renderPreview']
}

const GuestNode = memo(function GuestNode({
  node,
  live,
  hovered,
  showLabel,
  reducedMotion,
  onHover,
  onActivate,
  onMove,
  renderPreview,
}: NodeProps) {
  const g = shared()
  const group = useRef<THREE.Group>(null)
  const core = useRef<THREE.Mesh>(null)
  const glow = useRef<THREE.Sprite>(null)
  const rings = useRef<THREE.Group>(null)
  const burst = useRef<THREE.Mesh>(null)
  const stem = useRef<THREE.Mesh>(null)
  const foot = useRef<THREE.Mesh>(null)
  const drag = useRef<{ x: number; y: number; active: boolean } | null>(null)
  const burstT = useRef(1)
  const get = useThree((s) => s.get)
  const labelLayer = useLabelLayer()

  useEffect(() => {
    if (node.state === 'selected' || node.state === 'target') burstT.current = reducedMotion ? 1 : 0
  }, [node.state, reducedMotion])

  useEffect(() => {
    const map = live.current
    return () => {
      map.delete(node.id)
    }
  }, [live, node.id])

  useFrame((_, dt) => {
    const grp = group.current
    if (!grp) return
    let pos = live.current.get(node.id)
    if (!pos) {
      // Entrance: rise from below the chart.
      pos = new THREE.Vector3(node.x, reducedMotion ? node.y : node.y - 3, node.z)
      live.current.set(node.id, pos)
      grp.scale.setScalar(reducedMotion ? 1 : 0.01)
    }
    const k = drag.current?.active ? 1 : damp(5, dt, reducedMotion)
    pos.x += (node.x - pos.x) * k
    pos.y += (node.y - pos.y) * damp(3, dt, reducedMotion)
    pos.z += (node.z - pos.z) * k
    grp.position.copy(pos)

    const style = NODE_STYLES[node.state]
    const kk = damp(7, dt, reducedMotion)
    const targetScale = style.scale * (hovered ? 1.18 : 1)
    grp.scale.setScalar(grp.scale.x + (targetScale - grp.scale.x) * kk)

    const base = style.color ?? COLORS[node.rsvp]
    const coreMat = core.current?.material as THREE.MeshBasicMaterial | undefined
    if (coreMat) {
      coreMat.color.lerp(base, kk)
      coreMat.opacity += (style.opacity - coreMat.opacity) * kk
    }
    const glowMat = glow.current?.material as THREE.SpriteMaterial | undefined
    if (glowMat) {
      const target = (style.glow + (hovered ? 0.3 : 0)) * RSVP_GLOW[node.rsvp]
      glowMat.color.lerp(base, kk)
      glowMat.opacity += (Math.min(1, target) - glowMat.opacity) * kk
    }
    rings.current?.children.forEach((child) => {
      const mat = (child as THREE.Mesh).material as THREE.MeshBasicMaterial
      mat.color.lerp(base, kk)
      const ringOpacity = (node.rsvp === 'confirmed' ? 0.75 : 0.6) * style.opacity
      mat.opacity += (ringOpacity - mat.opacity) * kk
    })

    // Hairline stem to the chart, and a small foot mark where it lands.
    const height = Math.max(0.01, pos.y - GROUND)
    if (stem.current) {
      stem.current.scale.y = height / grp.scale.y
      stem.current.position.y = -height / 2 / grp.scale.y
      const m = stem.current.material as THREE.MeshBasicMaterial
      m.opacity += (0.2 * style.opacity - m.opacity) * kk
    }
    if (foot.current) {
      foot.current.position.y = -height / grp.scale.y
      const m = foot.current.material as THREE.MeshBasicMaterial
      m.opacity += (0.45 * style.opacity - m.opacity) * kk
    }

    // One expanding ring when a guest becomes selected.
    if (burst.current) {
      const m = burst.current.material as THREE.MeshBasicMaterial
      if (burstT.current < 1) {
        burstT.current = Math.min(1, burstT.current + dt / 0.9)
        const t = burstT.current
        burst.current.scale.setScalar(1 + t * 2.4)
        m.opacity = (1 - t) ** 2 * 0.8
      } else m.opacity = 0
    }
  })

  const onPointerDown = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation()
    ;(e.target as unknown as Element).setPointerCapture(e.pointerId)
    drag.current = { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY, active: false }
    setControlsEnabled(get, false)
  }
  const onPointerMove = (e: ThreeEvent<PointerEvent>) => {
    const d = drag.current
    if (!d) return
    if (!d.active) {
      if (Math.hypot(e.nativeEvent.clientX - d.x, e.nativeEvent.clientY - d.y) < DRAG_THRESHOLD) return
      d.active = true
      document.body.style.cursor = 'grabbing'
    }
    const y = live.current.get(node.id)?.y ?? node.y
    scratchPlane.set(UP, -y)
    if (e.ray.intersectPlane(scratchPlane, scratchHit)) onMove({ [node.id]: { x: scratchHit.x, z: scratchHit.z } })
  }
  const endDrag = (e: ThreeEvent<PointerEvent>) => {
    const d = drag.current
    if (!d) return
    ;(e.target as unknown as Element).releasePointerCapture(e.pointerId)
    drag.current = null
    setControlsEnabled(get, true)
    document.body.style.cursor = hovered ? 'pointer' : ''
    if (!d.active) onActivate(node.id)
  }

  const labelVisible = showLabel || hovered || LABELLED_STATES.has(node.state)

  return (
    <group ref={group} position={[node.x, node.y, node.z]}>
      <sprite ref={glow} scale={[1.9, 1.9, 1]}>
        <spriteMaterial
          map={glowTexture()}
          blending={THREE.AdditiveBlending}
          transparent
          depthWrite={false}
          toneMapped={false}
          opacity={0}
        />
      </sprite>
      <mesh ref={core} geometry={g.core}>
        <meshBasicMaterial transparent toneMapped={false} color={COLORS[node.rsvp]} />
      </mesh>
      <Billboard>
        <group ref={rings}>
          {node.rsvp === 'confirmed' && (
            <mesh geometry={g.ring}>
              <meshBasicMaterial transparent toneMapped={false} depthWrite={false} opacity={0} side={THREE.DoubleSide} />
            </mesh>
          )}
          {node.rsvp === 'invited' &&
            g.arcs.map((arc, i) => (
              <mesh key={i} geometry={arc}>
                <meshBasicMaterial transparent toneMapped={false} depthWrite={false} opacity={0} side={THREE.DoubleSide} />
              </mesh>
            ))}
        </group>
        <mesh ref={burst} geometry={g.burst}>
          <meshBasicMaterial
            transparent
            toneMapped={false}
            depthWrite={false}
            opacity={0}
            color={PALETTE.champagne}
            side={THREE.DoubleSide}
          />
        </mesh>
      </Billboard>
      <mesh ref={stem} geometry={g.stem}>
        <meshBasicMaterial transparent toneMapped={false} depthWrite={false} opacity={0} color={PALETTE.champagne} />
      </mesh>
      <mesh ref={foot} geometry={g.foot}>
        <meshBasicMaterial transparent toneMapped={false} depthWrite={false} opacity={0} color={PALETTE.champagne} />
      </mesh>
      <mesh
        geometry={g.hit}
        material={g.hidden}
        userData={GUEST_HIT}
        onPointerOver={(e) => {
          e.stopPropagation()
          if (!drag.current?.active) document.body.style.cursor = 'pointer'
          onHover(node.id)
        }}
        onPointerOut={() => {
          if (!drag.current?.active) document.body.style.cursor = ''
          onHover(null)
        }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
      />
      {labelVisible && (
        <Html position={[0, 0.5, 0]} center zIndexRange={[20, 0]} {...PASS_THROUGH} portal={labelLayer}>
          <span className="su-label" data-state={node.state}>
            {node.label}
          </span>
        </Html>
      )}
      {hovered && (
        <Html zIndexRange={[30, 21]} {...PASS_THROUGH} portal={labelLayer}>
          <div className="su-preview">{renderPreview(node.id)}</div>
        </Html>
      )}
    </group>
  )
})

/* -------------------------------------------------------------------------
 * Relationship arcs
 * ---------------------------------------------------------------------- */

const SEGMENTS = 32

interface LinkStyle {
  readonly color: string
  readonly width: number
  readonly dashed: boolean
  /** Arc height as a share of the distance; negative arcs dip. */
  readonly lift: number
  readonly opacity: Record<UniverseLink['state'], number>
}

const LINK_STYLES: Record<LinkKind, LinkStyle> = {
  mutual: { color: PALETTE.champagne, width: 1.7, dashed: false, lift: 0.22, opacity: { idle: 0.55, active: 1, dim: 0.06 } },
  prefer: { color: PALETTE.champagne, width: 1.1, dashed: false, lift: 0.22, opacity: { idle: 0.36, active: 0.9, dim: 0.05 } },
  apart: { color: PALETTE.conflict, width: 1.3, dashed: true, lift: -0.16, opacity: { idle: 0.5, active: 1, dim: 0.06 } },
  'preview-prefer': { color: '#FFE7B8', width: 1.5, dashed: true, lift: 0.22, opacity: { idle: 0.8, active: 0.9, dim: 0.1 } },
  'preview-apart': { color: PALETTE.conflict, width: 1.5, dashed: true, lift: -0.16, opacity: { idle: 0.8, active: 0.9, dim: 0.1 } },
  'preview-household': { color: PALETTE.ivory, width: 1.3, dashed: true, lift: 0.12, opacity: { idle: 0.7, active: 0.8, dim: 0.1 } },
}

function curvePoint(a: THREE.Vector3, b: THREE.Vector3, lift: number, t: number, out: THREE.Vector3) {
  const d = a.distanceTo(b)
  const h = THREE.MathUtils.clamp(d * lift, -2.4, 3.2)
  scratchC.addVectors(a, b).multiplyScalar(0.5)
  scratchC.y += h
  const u = 1 - t
  out.set(
    u * u * a.x + 2 * u * t * scratchC.x + t * t * b.x,
    u * u * a.y + 2 * u * t * scratchC.y + t * t * b.y,
    u * u * a.z + 2 * u * t * scratchC.z + t * t * b.z,
  )
  return out
}

const LinkArc = memo(function LinkArc({
  link,
  live,
  reducedMotion,
}: {
  readonly link: UniverseLink
  readonly live: RefObject<Live>
  readonly reducedMotion: boolean
}) {
  const style = LINK_STYLES[link.kind]
  const line = useRef<ComponentRef<typeof Line>>(null)
  const spark = useRef<THREE.Sprite>(null)
  const buffer = useRef(new Float32Array((SEGMENTS + 1) * 3))
  const last = useRef({ key: '', reveal: reducedMotion ? 1 : 0 })
  const initial = useMemo(
    () => Array.from({ length: SEGMENTS + 1 }, () => [0, 0, 0] as [number, number, number]),
    [],
  )
  const preview = link.kind.startsWith('preview')

  useFrame((state, dt) => {
    const l = line.current
    const a = live.current.get(link.from)
    const b = live.current.get(link.to)
    if (!l || !a || !b) return
    const s = last.current
    s.reveal = Math.min(1, s.reveal + (reducedMotion ? 1 : dt / 0.8))
    const eased = 1 - (1 - s.reveal) ** 3
    const key = `${a.x.toFixed(3)},${a.y.toFixed(3)},${a.z.toFixed(3)},${b.x.toFixed(3)},${b.y.toFixed(3)},${b.z.toFixed(3)},${eased.toFixed(3)}`
    if (key !== s.key) {
      s.key = key
      const buf = buffer.current
      for (let i = 0; i <= SEGMENTS; i++) {
        curvePoint(a, b, style.lift, (i / SEGMENTS) * eased, scratchA)
        buf[i * 3] = scratchA.x
        buf[i * 3 + 1] = scratchA.y
        buf[i * 3 + 2] = scratchA.z
      }
      l.geometry.setPositions(buf)
      if (style.dashed) l.computeLineDistances()
    }
    const mat = l.material as THREE.Material & { opacity: number }
    let target = style.opacity[link.state]
    if (preview && !reducedMotion) target *= 0.7 + 0.3 * Math.sin(state.clock.elapsedTime * 4)
    mat.opacity += (target - mat.opacity) * damp(6, dt, reducedMotion)

    // Direction spark on one-way wishes in focus.
    const sp = spark.current
    if (sp) {
      const show = (link.kind === 'prefer' && link.state === 'active') || link.kind === 'preview-prefer'
      const sm = sp.material as THREE.SpriteMaterial
      sm.opacity += ((show ? 0.95 : 0) - sm.opacity) * damp(6, dt, reducedMotion)
      const t = reducedMotion ? 0.8 : 0.15 + ((state.clock.elapsedTime * 0.45) % 1) * 0.8
      curvePoint(a, b, style.lift, t, scratchB)
      sp.position.copy(scratchB)
    }
  })

  return (
    <group>
      <Line
        ref={line}
        points={initial}
        color={style.color}
        lineWidth={style.width}
        dashed={style.dashed}
        dashSize={0.22}
        gapSize={0.16}
        transparent
        opacity={0}
        depthWrite={false}
        toneMapped={false}
      />
      {(link.kind === 'prefer' || link.kind === 'preview-prefer') && (
        <sprite ref={spark} scale={[0.55, 0.55, 1]}>
          <spriteMaterial
            map={glowTexture()}
            color={PALETTE.champagne}
            blending={THREE.AdditiveBlending}
            transparent
            depthWrite={false}
            toneMapped={false}
            opacity={0}
          />
        </sprite>
      )}
    </group>
  )
})

/* -------------------------------------------------------------------------
 * Household halos
 * ---------------------------------------------------------------------- */

const HouseholdHalo = memo(function HouseholdHalo({
  cluster,
  live,
  reducedMotion,
  onMove,
}: {
  readonly cluster: UniverseCluster
  readonly live: RefObject<Live>
  readonly reducedMotion: boolean
  readonly onMove: UniverseRendererProps['onMove']
}) {
  const g = shared()
  const group = useRef<THREE.Group>(null)
  const ring = useRef<THREE.LineLoop>(null)
  const inner = useRef<THREE.LineLoop>(null)
  const disc = useRef<THREE.Mesh>(null)
  const hit = useRef<THREE.Mesh>(null)
  const label = useRef<THREE.Group>(null)
  const radius = useRef(1.2)
  const labelLayer = useLabelLayer()
  const drag = useRef<{
    x: number
    y: number
    active: boolean
    start: THREE.Vector3
    members: Map<string, { x: number; z: number }>
  } | null>(null)
  const get = useThree((s) => s.get)

  useFrame((_, dt) => {
    const grp = group.current
    if (!grp) return
    let cx = 0
    let cy = 0
    let cz = 0
    let count = 0
    for (const id of cluster.memberIds) {
      const p = live.current.get(id)
      if (!p) continue
      cx += p.x
      cy += p.y
      cz += p.z
      count += 1
    }
    if (count === 0) return
    cx /= count
    cy /= count
    cz /= count
    let r = 0
    for (const id of cluster.memberIds) {
      const p = live.current.get(id)
      if (p) r = Math.max(r, Math.hypot(p.x - cx, p.z - cz))
    }
    const targetR = Math.max(1.1, r + 0.85)
    radius.current += (targetR - radius.current) * damp(6, dt, reducedMotion)
    grp.position.set(cx, cy - 0.02, cz)
    const R = radius.current
    ring.current?.scale.setScalar(R)
    inner.current?.scale.setScalar(R * 1.07)
    disc.current?.scale.set(R * 2.6, R * 2.6, 1)
    hit.current?.scale.setScalar(R)
    label.current?.position.set(0, 0, R + 0.35)

    const k = damp(6, dt, reducedMotion)
    const emphasis = cluster.state === 'active' ? 1 : cluster.state === 'dim' ? 0.2 : 0.6
    const ringMat = ring.current?.material as THREE.LineBasicMaterial | undefined
    if (ringMat) ringMat.opacity += ((cluster.seatTogether ? 0.75 : 0.5) * emphasis - ringMat.opacity) * k
    const innerMat = inner.current?.material as THREE.LineBasicMaterial | undefined
    if (innerMat) innerMat.opacity += ((cluster.seatTogether ? 0.4 : 0) * emphasis - innerMat.opacity) * k
    const discMat = disc.current?.material as THREE.MeshBasicMaterial | undefined
    if (discMat) discMat.opacity += ((cluster.state === 'active' ? 0.16 : 0.07) * emphasis - discMat.opacity) * k
  })

  const onPointerDown = (e: ThreeEvent<PointerEvent>) => {
    // Guests always win over the halo they sit on.
    if (e.intersections.some((hit) => hit.object.userData.guest)) return
    e.stopPropagation()
    ;(e.target as unknown as Element).setPointerCapture(e.pointerId)
    const y = group.current?.position.y ?? 0
    scratchPlane.set(UP, -y)
    const start = new THREE.Vector3()
    if (!e.ray.intersectPlane(scratchPlane, start)) return
    const members = new Map<string, { x: number; z: number }>()
    for (const id of cluster.memberIds) {
      const p = live.current.get(id)
      if (p) members.set(id, { x: p.x, z: p.z })
    }
    drag.current = { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY, active: false, start, members }
    setControlsEnabled(get, false)
  }
  const onPointerMove = (e: ThreeEvent<PointerEvent>) => {
    const d = drag.current
    if (!d) return
    if (!d.active) {
      if (Math.hypot(e.nativeEvent.clientX - d.x, e.nativeEvent.clientY - d.y) < DRAG_THRESHOLD) return
      d.active = true
      document.body.style.cursor = 'grabbing'
    }
    scratchPlane.set(UP, -d.start.y)
    if (!e.ray.intersectPlane(scratchPlane, scratchHit)) return
    const dx = scratchHit.x - d.start.x
    const dz = scratchHit.z - d.start.z
    const moved: Record<string, { x: number; z: number }> = {}
    for (const [id, p] of d.members) moved[id] = { x: p.x + dx, z: p.z + dz }
    onMove(moved)
  }
  const endDrag = (e: ThreeEvent<PointerEvent>) => {
    if (!drag.current) return
    ;(e.target as unknown as Element).releasePointerCapture(e.pointerId)
    drag.current = null
    setControlsEnabled(get, true)
    document.body.style.cursor = ''
  }

  return (
    <group ref={group}>
      <mesh ref={disc} rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry />
        <meshBasicMaterial
          map={glowTexture()}
          color={PALETTE.champagne}
          blending={THREE.AdditiveBlending}
          transparent
          depthWrite={false}
          toneMapped={false}
          opacity={0}
        />
      </mesh>
      <lineLoop ref={ring} geometry={g.halo}>
        {cluster.seatTogether ? (
          <lineBasicMaterial color={PALETTE.champagne} transparent opacity={0} depthWrite={false} toneMapped={false} />
        ) : (
          <lineDashedMaterial
            color={PALETTE.ivory}
            transparent
            opacity={0}
            dashSize={0.05}
            gapSize={0.05}
            depthWrite={false}
            toneMapped={false}
          />
        )}
      </lineLoop>
      <lineLoop ref={inner} geometry={g.halo}>
        <lineBasicMaterial color={PALETTE.champagne} transparent opacity={0} depthWrite={false} toneMapped={false} />
      </lineLoop>
      <mesh
        ref={hit}
        geometry={g.haloHit}
        material={g.hidden}
        onPointerOver={(e) => {
          if (e.intersections.some((hit) => hit.object.userData.guest)) return
          if (!drag.current) document.body.style.cursor = 'grab'
        }}
        onPointerOut={() => {
          if (!drag.current) document.body.style.cursor = ''
        }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
      />
      <group ref={label}>
        <Html center zIndexRange={[15, 0]} {...PASS_THROUGH} portal={labelLayer}>
          <span className="su-household" data-state={cluster.state}>
            {cluster.name}
            {cluster.seatTogether && <span className="su-household__rule"> · seated together</span>}
          </span>
        </Html>
      </group>
    </group>
  )
})

/* -------------------------------------------------------------------------
 * Environment
 * ---------------------------------------------------------------------- */

function Environment({ reducedMotion }: { readonly reducedMotion: boolean }) {
  return (
    <>
      <fog attach="fog" args={[BG, 26, 95]} />
      <lineSegments geometry={polarGrid()} position={[0, GROUND, 0]}>
        <lineBasicMaterial vertexColors transparent opacity={0.55} blending={THREE.AdditiveBlending} depthWrite={false} />
      </lineSegments>
      {/* A warm pool of light on the chart, and a faint column above it. */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, GROUND + 0.01, 0]} scale={[46, 46, 1]}>
        <planeGeometry />
        <meshBasicMaterial
          map={glowTexture()}
          color={PALETTE.champagne}
          blending={THREE.AdditiveBlending}
          transparent
          opacity={0.1}
          depthWrite={false}
          toneMapped={false}
        />
      </mesh>
      <sprite position={[0, 3, 0]} scale={[22, 26, 1]}>
        <spriteMaterial
          map={glowTexture()}
          color={'#6b5a3e'}
          blending={THREE.AdditiveBlending}
          transparent
          opacity={0.16}
          depthWrite={false}
          toneMapped={false}
        />
      </sprite>
      <points geometry={starField()}>
        <pointsMaterial color={PALETTE.ivory} size={0.22} sizeAttenuation transparent opacity={0.55} fog={false} depthWrite={false} />
      </points>
      <Sparkles
        count={70}
        scale={[36, 8, 36]}
        position={[0, -0.6, 0]}
        size={1.6}
        speed={reducedMotion ? 0 : 0.12}
        noise={0.4}
        opacity={0.3}
        color={PALETTE.champagne}
      />
    </>
  )
}

/* -------------------------------------------------------------------------
 * Camera direction
 * ---------------------------------------------------------------------- */

const FOV = 38
const TAN = Math.tan(THREE.MathUtils.degToRad(FOV / 2))

/** Distance at which a universe of this radius fits the space between overlays. */
function frameDistance(radius: number, width: number, height: number, insets = 0): number {
  const usableAspect = Math.max(0.45, (width - insets) / height)
  const byWidth = (radius * 1.08) / (TAN * usableAspect)
  const byHeight = (radius * 1.02) / TAN
  return THREE.MathUtils.clamp(Math.max(byWidth, byHeight), 14, 110)
}

function Director({
  focusId,
  focusRadius,
  frameToken,
  radius,
  live,
  reducedMotion,
  insetLeft,
  insetRight,
}: {
  readonly focusId: string | null
  /** Distance from the focused guest to their furthest connection. */
  readonly focusRadius: number
  readonly frameToken: number
  readonly radius: number
  readonly live: RefObject<Live>
  readonly reducedMotion: boolean
  readonly insetLeft: number
  readonly insetRight: number
}) {
  const controls = useThree((s) => s.controls) as unknown as Controls | null
  const goal = useRef({ active: true, distance: 24 })
  const target = useRef(new THREE.Vector3())

  useEffect(() => {
    if (!controls) return
    const stop = () => {
      goal.current.active = false
    }
    controls.addEventListener('start', stop)
    return () => controls.removeEventListener('start', stop)
  }, [controls])

  useEffect(() => {
    goal.current.active = true
  }, [focusId, frameToken, insetLeft, insetRight])

  useFrame((state, dt) => {
    if (!controls || !goal.current.active) return
    const camera = state.camera as THREE.PerspectiveCamera
    const focus = focusId ? live.current.get(focusId) : undefined
    const insets = insetLeft + insetRight
    const distance = focus
      ? Math.max(11, frameDistance(focusRadius + 1.6, state.size.width, state.size.height, insets))
      : frameDistance(radius, state.size.width, state.size.height, insets)

    // Shift the target so the subject sits in the space between overlays.
    const halfHeight = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * distance
    const worldPerPx = (halfHeight * 2) / state.size.height
    const shiftPx = (insetRight - insetLeft) / 2
    scratchRight.setFromMatrixColumn(camera.matrixWorld, 0).setY(0).normalize()
    target.current.set(focus?.x ?? 0, focus ? focus.y : -0.6, focus?.z ?? 0)
    target.current.addScaledVector(scratchRight, shiftPx * worldPerPx)

    const k = damp(2.6, dt, reducedMotion)
    scratchA.copy(controls.target)
    controls.target.lerp(target.current, k)
    camera.position.add(scratchB.subVectors(controls.target, scratchA))
    const offset = scratchA.subVectors(camera.position, controls.target)
    const len = offset.length()
    offset.setLength(len + (distance - len) * k)
    camera.position.copy(controls.target).add(offset)
    controls.update()
    if (controls.target.distanceTo(target.current) < 0.01 && Math.abs(len - distance) < 0.02)
      goal.current.active = false
  })
  return null
}

/* -------------------------------------------------------------------------
 * Root
 * ---------------------------------------------------------------------- */

function Scene(props: SpatialUniverseProps) {
  const { view, reducedMotion, hoveredId, showAllLabels, onHover, onActivate, onMove, renderPreview } = props
  const live = useRef<Live>(new Map())
  const focusRadius = useMemo(() => {
    const f = view.nodes.find((n) => n.id === props.focusId)
    if (!f) return 0
    let r = 3
    for (const n of view.nodes)
      if (n.state === 'household' || n.state === 'prefer' || n.state === 'apart' || n.state === 'target')
        r = Math.max(r, Math.hypot(n.x - f.x, n.z - f.z))
    return r
  }, [view.nodes, props.focusId])
  return (
    <>
      <Environment reducedMotion={reducedMotion} />
      {view.clusters.map((c) => (
        <HouseholdHalo key={c.id} cluster={c} live={live} reducedMotion={reducedMotion} onMove={onMove} />
      ))}
      {view.links.map((l) => (
        <LinkArc key={`${l.id}:${l.kind}`} link={l} live={live} reducedMotion={reducedMotion} />
      ))}
      {view.nodes.map((n) => (
        <GuestNode
          key={n.id}
          node={n}
          live={live}
          hovered={hoveredId === n.id}
          showLabel={showAllLabels && n.state !== 'muted' && n.state !== 'dim' && n.state !== 'invalid'}
          reducedMotion={reducedMotion}
          onHover={onHover}
          onActivate={onActivate}
          onMove={onMove}
          renderPreview={renderPreview}
        />
      ))}
      <OrbitControls
        makeDefault
        enableDamping
        dampingFactor={0.08}
        enablePan={false}
        minDistance={6}
        maxDistance={120}
        minPolarAngle={0.2}
        maxPolarAngle={1.42}
        rotateSpeed={0.55}
        zoomSpeed={0.7}
      />
      <Director
        focusId={props.focusId}
        focusRadius={focusRadius}
        frameToken={props.frameToken}
        radius={view.radius}
        live={live}
        reducedMotion={reducedMotion}
        insetLeft={props.insetLeft}
        insetRight={props.insetRight}
      />
    </>
  )
}

export default function SpatialUniverse(props: SpatialUniverseProps) {
  // Start high and far; the director then glides in (only the first frame matters).
  const [start] = useState<[number, number, number]>(() => {
    const d = frameDistance(props.view.radius, 1440, 900, 380) * 1.6
    return [0, d * 0.66, d * 0.75]
  })
  // The layer element is kept in state and never cleared, so the labels' target stays stable through unmount.
  const [layerEl, setLayerEl] = useState<HTMLDivElement | null>(null)
  const labelLayer = useMemo<LabelLayer | undefined>(() => (layerEl ? { current: layerEl } : undefined), [layerEl])
  return (
    <div className="su-root">
      <div
        className="su-labels"
        ref={(el) => {
          if (el) setLayerEl(el)
        }}
      />
      {labelLayer && (
    <Canvas
      className="su-canvas"
      dpr={[1, 1.75]}
      camera={{ position: start, fov: FOV, near: 0.1, far: 320 }}
      gl={{ antialias: true, alpha: true, powerPreference: 'high-performance' }}
      onPointerMissed={(e) => {
        if (e.type === 'click') props.onBackground()
      }}
    >
      <LabelLayerContext.Provider value={labelLayer}>
        <Scene {...props} />
      </LabelLayerContext.Provider>
    </Canvas>
      )}
    </div>
  )
}
