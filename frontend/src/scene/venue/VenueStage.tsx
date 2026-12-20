import { Html, OrbitControls } from '@react-three/drei'
import { Canvas, useFrame, useThree, type ThreeEvent } from '@react-three/fiber'
import { createContext, memo, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import * as THREE from 'three'

import { GuestPortrait } from '../../portraits/GuestPortrait'
import { backdropFor } from '../../portraits/traits'
import type { GuestId } from '../../state/guests/model'
import { ZONE_TONES, seatWorld, type TableId, type TableSpec, type VenueLayout } from '../../state/venue/model'
import { Chandelier } from '../Chandelier'
import { Lighting } from '../Lighting'
import { PALETTE } from '../palette'
import { VenueModel } from '../VenueModel'
import { BanquetTable, type TableEvents, type TableState } from './BanquetTable'

/**
 * The shared, persistent 3D venue for Pages 4–6.
 *
 * It renders exactly what it is given: the organizer's layout and, when a
 * seating exists, the guests at the tables they were assigned. It owns no
 * application state. In `edit` mode tables can be selected and dragged (the
 * parent clamps them to the usable area); in `seating` mode guests walk in
 * from the entrance to their assigned seats, and each table brightens as it
 * fills.
 */

export type CameraView = 'perspective' | 'overhead'

export interface StageGuest {
  readonly id: GuestId
  readonly name: string
  readonly backdropKey: string
  readonly tableId: TableId
  readonly seat: number
}

export interface VenueStageProps {
  readonly layout: VenueLayout
  readonly mode: 'edit' | 'seating'
  readonly view: CameraView
  readonly selectedTableId: TableId | null
  readonly conflictTableIds: ReadonlySet<TableId>
  readonly guests: readonly StageGuest[]
  /** Guests to emphasise (e.g. a selected guest or a violation). */
  readonly highlightGuests: ReadonlySet<GuestId>
  /** Changes whenever the seating animation should play again. */
  readonly seatingToken: number
  readonly reducedMotion: boolean
  readonly onSelectTable: (id: TableId | null) => void
  readonly onMoveTable?: (id: TableId, x: number, z: number) => void
  /** Screen space covered by overlays (px): the room centres in what remains. */
  readonly insetLeft?: number
  readonly insetBottom?: number
}

/* ------------------------------------------------------------------ labels */

/**
 * Html labels mount into a layer this component owns, never into the canvas's
 * event source (which is disconnected before teardown and would make drei's
 * Html re-mount mid-unmount and throw).
 */
type LabelLayer = { current: HTMLDivElement }
const LabelLayerContext = createContext<LabelLayer | undefined>(undefined)
const PASS = { wrapperClass: 'vs-html', style: { pointerEvents: 'none' as const } }

/* ------------------------------------------------------------------ camera */

const PRESETS: Record<CameraView, { pos: THREE.Vector3; target: THREE.Vector3 }> = {
  perspective: { pos: new THREE.Vector3(9.5, 10.5, 15.5), target: new THREE.Vector3(0, 0, 0.6) },
  overhead: { pos: new THREE.Vector3(0, 23, 0.4), target: new THREE.Vector3(0, 0, 0) },
}

function Director({
  view,
  focus,
  reducedMotion,
}: {
  readonly view: CameraView
  readonly focus: TableSpec | null
  readonly reducedMotion: boolean
}) {
  const get = useThree((s) => s.get)
  const aspect = useThree((s) => s.size.width / Math.max(1, s.size.height))
  const anim = useRef<{ from: THREE.Vector3; to: THREE.Vector3; tFrom: THREE.Vector3; tTo: THREE.Vector3; t: number } | null>(null)
  const fid = focus?.id ?? null
  const fx = focus?.x ?? 0
  const fz = focus?.z ?? 0

  useEffect(() => {
    const { camera, controls } = get()
    const ctl = controls as unknown as { target: THREE.Vector3 } | null
    const preset = PRESETS[view]
    // Portrait screens pull back so the whole room stays in frame.
    const fit = Math.min(1.9, Math.max(1, 1.25 / aspect))
    let to: THREE.Vector3
    let tTo: THREE.Vector3
    if (fid) {
      tTo = new THREE.Vector3(fx, 0.6, fz)
      to =
        view === 'overhead'
          ? new THREE.Vector3(fx, 13 * fit, fz + 0.2)
          : new THREE.Vector3(fx + 3.6 * fit, 4.6 * fit, fz + 5.4 * fit)
    } else {
      tTo = preset.target.clone()
      to = preset.target.clone().add(preset.pos.clone().sub(preset.target).multiplyScalar(fit))
    }
    anim.current = {
      from: camera.position.clone(),
      to,
      tFrom: ctl ? ctl.target.clone() : new THREE.Vector3(),
      tTo,
      t: reducedMotion ? 1 : 0,
    }
  }, [view, fid, fx, fz, aspect, reducedMotion, get])

  useFrame((_, delta) => {
    const a = anim.current
    if (!a) return
    const { camera, controls } = get()
    const ctl = controls as unknown as { target: THREE.Vector3; update: () => void } | null
    a.t = Math.min(1, a.t + delta / 1.3)
    const e = a.t < 0.5 ? 4 * a.t * a.t * a.t : 1 - Math.pow(-2 * a.t + 2, 3) / 2
    camera.position.lerpVectors(a.from, a.to, e)
    if (ctl) {
      ctl.target.lerpVectors(a.tFrom, a.tTo, e)
      ctl.update()
    } else camera.lookAt(a.tTo)
    if (a.t >= 1) anim.current = null
  })
  return null
}

/** Shift the projection so the room centres in the part of the screen not covered by panels. */
function ViewShift({ left, bottom }: { readonly left: number; readonly bottom: number }) {
  const camera = useThree((s) => s.camera)
  const size = useThree((s) => s.size)
  useEffect(() => {
    const cam = camera as THREE.PerspectiveCamera
    if (left === 0 && bottom === 0) cam.clearViewOffset()
    else cam.setViewOffset(size.width, size.height, -left / 2, bottom / 2, size.width, size.height)
    cam.updateProjectionMatrix()
  }, [camera, size.width, size.height, left, bottom])
  return null
}

/* ------------------------------------------------------------------ guests */

const ENTRANCE_Z = 9.5

function useSeatTargets(layout: VenueLayout, guests: readonly StageGuest[]) {
  return useMemo(() => {
    const tables = new Map(layout.tables.map((t) => [t.id, t]))
    const order = new Map(layout.tables.map((t, i) => [t.id, i]))
    return guests
      .map((g) => {
        const t = tables.get(g.tableId)
        if (!t) return null
        const seat = seatWorld(t, g.seat)
        // Sit just behind the chair's front edge, facing the table.
        return {
          guest: g,
          x: seat.x,
          z: seat.z,
          delay: (order.get(g.tableId) ?? 0) * 0.28 + g.seat * 0.07,
        }
      })
      .filter((v): v is NonNullable<typeof v> => v !== null)
  }, [layout.tables, guests])
}

function GuestFigures({
  layout,
  guests,
  token,
  reducedMotion,
  highlight,
  focusTable,
  progress,
}: {
  readonly layout: VenueLayout
  readonly guests: readonly StageGuest[]
  readonly token: number
  readonly reducedMotion: boolean
  readonly highlight: ReadonlySet<GuestId>
  readonly focusTable: TableId | null
  readonly progress: { current: Map<TableId, number> }
}) {
  const targets = useSeatTargets(layout, guests)
  const layer = useContext(LabelLayerContext)
  const refs = useRef(new Map<GuestId, THREE.Group>())
  const start = useRef<number | null>(null)
  const lastToken = useRef(token)

  useFrame((s) => {
    if (lastToken.current !== token) {
      lastToken.current = token
      start.current = null
    }
    if (start.current === null) start.current = s.clock.elapsedTime
    const t = s.clock.elapsedTime - start.current
    const arrived = new Map<TableId, number>()
    const totals = new Map<TableId, number>()
    targets.forEach((p, i) => {
      const g = refs.current.get(p.guest.id)
      totals.set(p.guest.tableId, (totals.get(p.guest.tableId) ?? 0) + 1)
      const k = reducedMotion ? 1 : Math.min(1, Math.max(0, (t - p.delay) / 1.5))
      const e = 1 - Math.pow(1 - k, 3)
      if (k >= 1) arrived.set(p.guest.tableId, (arrived.get(p.guest.tableId) ?? 0) + 1)
      if (!g) return
      const sx = ((i % 12) - 5.5) * 0.9
      g.position.set(sx + (p.x - sx) * e, 0, ENTRANCE_Z + (p.z - ENTRANCE_Z) * e)
      g.visible = reducedMotion || t > p.delay - 0.1
    })
    for (const [id, n] of totals) progress.current.set(id, (arrived.get(id) ?? 0) / n)
  })

  return (
    <>
      {targets.map((p) => {
        const lit = highlight.has(p.guest.id)
        const showName = lit || focusTable === p.guest.tableId
        return (
          <group
            key={p.guest.id}
            ref={(el) => {
              if (el) refs.current.set(p.guest.id, el)
              else refs.current.delete(p.guest.id)
            }}
          >
            <Html position={[0, 1.05, 0]} center zIndexRange={[40, 10]} {...PASS} portal={layer}>
              <span className="vs-guest" data-lit={lit || undefined} data-named={showName || undefined}>
                <span className="vs-guest__face" aria-hidden="true">
                  <GuestPortrait guestId={p.guest.id} backdrop={backdropFor(p.guest.backdropKey)} />
                </span>
                {showName && <span className="vs-guest__name">{p.guest.name}</span>}
              </span>
            </Html>
          </group>
        )
      })}
    </>
  )
}

/* ------------------------------------------------------------------ tables */

const DRAG_THRESHOLD = 4
const floor = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0)
const hit = new THREE.Vector3()

function Tables(props: VenueStageProps & { readonly progress: { current: Map<TableId, number> } }) {
  const { layout, mode, selectedTableId, conflictTableIds, reducedMotion, onSelectTable, onMoveTable, guests, view } = props
  const get = useThree((s) => s.get)
  const layer = useContext(LabelLayerContext)
  const drag = useRef<{ id: TableId; dx: number; dz: number; x: number; y: number; active: boolean } | null>(null)
  const occupancy = useMemo(() => {
    const m = new Map<TableId, number>()
    for (const g of guests) m.set(g.tableId, (m.get(g.tableId) ?? 0) + 1)
    return m
  }, [guests])
  const zoneTone = (t: TableSpec) => {
    const z = t.zoneId ? layout.zones.find((zz) => zz.id === t.zoneId) : undefined
    return z ? ZONE_TONES[z.tone % ZONE_TONES.length] : null
  }
  const setControls = (enabled: boolean) => {
    const c = get().controls as unknown as { enabled: boolean } | null
    if (c) c.enabled = enabled
  }

  const eventsFor = (t: TableSpec): TableEvents => ({
    onPointerDown: (e: ThreeEvent<PointerEvent>) => {
      e.stopPropagation()
      if (mode !== 'edit' || !onMoveTable) return
      if (!e.ray.intersectPlane(floor, hit)) return
      ;(e.target as unknown as Element).setPointerCapture(e.pointerId)
      drag.current = { id: t.id, dx: t.x - hit.x, dz: t.z - hit.z, x: e.nativeEvent.clientX, y: e.nativeEvent.clientY, active: false }
      setControls(false)
    },
    onPointerMove: (e: ThreeEvent<PointerEvent>) => {
      const d = drag.current
      if (!d || d.id !== t.id || !onMoveTable) return
      if (!d.active && Math.hypot(e.nativeEvent.clientX - d.x, e.nativeEvent.clientY - d.y) < DRAG_THRESHOLD) return
      if (!d.active) {
        d.active = true
        onSelectTable(t.id)
        document.body.style.cursor = 'grabbing'
      }
      if (e.ray.intersectPlane(floor, hit)) onMoveTable(t.id, hit.x + d.dx, hit.z + d.dz)
    },
    onPointerUp: (e: ThreeEvent<PointerEvent>) => {
      const d = drag.current
      if (!d) return
      ;(e.target as unknown as Element).releasePointerCapture(e.pointerId)
      drag.current = null
      setControls(true)
      document.body.style.cursor = ''
      if (!d.active) onSelectTable(t.id === selectedTableId ? null : t.id)
    },
    onClick: (e: ThreeEvent<MouseEvent>) => {
      e.stopPropagation()
      if (mode !== 'edit' && e.delta <= DRAG_THRESHOLD) onSelectTable(t.id === selectedTableId ? null : t.id)
    },
    onPointerOver: (e: ThreeEvent<PointerEvent>) => {
      e.stopPropagation()
      if (!drag.current) document.body.style.cursor = mode === 'edit' ? 'grab' : 'pointer'
    },
    onPointerOut: () => {
      if (!drag.current) document.body.style.cursor = ''
    },
  })

  return (
    <>
      {layout.tables.map((t) => {
        let state: TableState = 'idle'
        if (conflictTableIds.has(t.id)) state = 'conflict'
        if (t.id === selectedTableId) state = 'selected'
        else if (mode === 'seating') state = selectedTableId ? 'dim' : 'lit'
        const n = occupancy.get(t.id) ?? 0
        return (
          <group key={t.id}>
            <BanquetTable
              table={t}
              zoneTone={zoneTone(t)}
              state={state}
              glowOf={() => props.progress.current.get(t.id) ?? 0}
              reducedMotion={reducedMotion}
              withLight={layout.tables.length <= 14}
              events={eventsFor(t)}
            />
            <Html
              position={[t.x, view === 'overhead' ? 0.9 : 1.55, t.z]}
              center
              zIndexRange={[9, 0]}
              {...PASS}
              portal={layer}
            >
              <span className="vs-table" data-state={state} data-accessible={t.accessible || undefined}>
                {t.name || 'Untitled'}
                <span className="vs-table__seats">
                  {mode === 'seating' ? `${n}/${t.seats}` : `${t.seats} seats`}
                </span>
              </span>
            </Html>
          </group>
        )
      })}
    </>
  )
}

/* ------------------------------------------------------------------ stage */

function Scene(props: VenueStageProps) {
  const progress = useRef(new Map<TableId, number>())
  // The camera flies to a chosen table only while reviewing; in the editor it holds still so tables can be dragged.
  const focus =
    props.mode === 'seating' && props.selectedTableId
      ? props.layout.tables.find((t) => t.id === props.selectedTableId) ?? null
      : null
  const half = Math.min(props.layout.width, props.layout.depth) / 2
  // Hung high, between the table columns, so they light the room without hiding it.
  const chandeliers: [number, number][] = [
    [-2.15, -3.6],
    [2.15, -3.6],
    [-2.15, 0.9],
    [2.15, 0.9],
  ]
  return (
    <>
      <color attach="background" args={['#0d0f11']} />
      <fog attach="fog" args={[PALETTE.background, 30, 70]} />
      <Lighting />
      <VenueModel inlayHalf={half} />
      {props.view === 'perspective' &&
        chandeliers.map(([x, z], i) => (
          <Chandelier key={i} position={[x, 5.3, z]} index={i} reducedMotion={props.reducedMotion} />
        ))}
      <Tables {...props} progress={progress} />
      {props.mode === 'seating' && (
        <GuestFigures
          layout={props.layout}
          guests={props.guests}
          token={props.seatingToken}
          reducedMotion={props.reducedMotion}
          highlight={props.highlightGuests}
          focusTable={props.selectedTableId}
          progress={progress}
        />
      )}
      <OrbitControls
        makeDefault
        enableDamping
        dampingFactor={0.08}
        minDistance={4}
        maxDistance={42}
        maxPolarAngle={1.42}
        target={[0, 0, 0.6]}
      />
      <Director view={props.view} focus={focus} reducedMotion={props.reducedMotion} />
      <ViewShift left={props.insetLeft ?? 0} bottom={props.insetBottom ?? 0} />
    </>
  )
}

function VenueStageImpl(props: VenueStageProps & { readonly children?: ReactNode }) {
  const [layerEl, setLayerEl] = useState<HTMLDivElement | null>(null)
  const layer = useMemo<LabelLayer | undefined>(() => (layerEl ? { current: layerEl } : undefined), [layerEl])
  return (
    <div className="vs-root">
      <div
        className="vs-labels"
        ref={(el) => {
          if (el) setLayerEl(el)
        }}
      />
      {layer && (
        <Canvas
          className="vs-canvas"
          shadows="percentage"
          dpr={[1, 1.6]}
          gl={{ antialias: true, powerPreference: 'high-performance' }}
          camera={{ fov: 34, near: 0.3, far: 160, position: [14, 16, 22] }}
          onPointerMissed={(e) => {
            if (e.type === 'click') props.onSelectTable(null)
          }}
        >
          <LabelLayerContext.Provider value={layer}>
            <Scene {...props} />
          </LabelLayerContext.Provider>
        </Canvas>
      )}
    </div>
  )
}

const VenueStage = memo(VenueStageImpl)
export default VenueStage
