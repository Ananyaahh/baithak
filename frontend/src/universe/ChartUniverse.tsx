import { useEffect, useId, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'

import { LABELLED_STATES, type LinkKind, type UniverseRendererProps } from './types'

/**
 * Flat (SVG) renderer for the Guest Universe: a top-down star chart of the
 * same view model. Used when WebGL is unavailable, and as an optional view.
 * It supports hover previews, selection and dragging guests or households.
 */

export interface ChartUniverseProps extends UniverseRendererProps {
  readonly insetLeft: number
  readonly insetRight: number
}

const DRAG_THRESHOLD = 5

type Drag = {
  readonly pointerId: number
  readonly x: number
  readonly y: number
  active: boolean
  readonly kind: 'node' | 'cluster' | 'background'
  readonly id: string
  readonly start: { x: number; z: number }
  readonly members: ReadonlyMap<string, { x: number; z: number }>
}

const LINK_BEND: Record<LinkKind, number> = {
  mutual: 0.16,
  prefer: 0.16,
  apart: -0.14,
  'preview-prefer': 0.16,
  'preview-apart': -0.14,
  'preview-household': 0.1,
}

export function ChartUniverse({
  view,
  hoveredId,
  showAllLabels,
  reducedMotion,
  insetLeft,
  insetRight,
  onHover,
  onActivate,
  onBackground,
  onMove,
  renderPreview,
}: ChartUniverseProps) {
  const uid = useId().replace(/:/g, '')
  const box = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ w: 800, h: 600 })
  const drag = useRef<Drag | null>(null)
  const [dragging, setDragging] = useState(false)

  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      if (width > 0 && height > 0) setSize({ w: width, h: height })
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const usable = Math.max(200, size.w - insetLeft - insetRight)
  const R = Math.max(6, view.radius)
  const scale = (Math.min(usable, size.h) / (2 * R)) * 0.94
  const originX = insetLeft + usable / 2
  const originY = size.h / 2
  const px = 1 / scale // one CSS pixel in chart units
  const byId = new Map(view.nodes.map((n) => [n.id, n]))

  const toWorld = (clientX: number, clientY: number) => {
    const rect = box.current?.getBoundingClientRect()
    if (!rect) return { x: 0, z: 0 }
    return { x: (clientX - rect.left - originX) / scale, z: (clientY - rect.top - originY) / scale }
  }

  const begin = (e: ReactPointerEvent, kind: Drag['kind'], id: string, memberIds: readonly string[] = []) => {
    e.stopPropagation()
    ;(e.currentTarget as Element).setPointerCapture(e.pointerId)
    const members = new Map<string, { x: number; z: number }>()
    for (const m of memberIds) {
      const n = byId.get(m)
      if (n) members.set(m, { x: n.x, z: n.z })
    }
    drag.current = {
      pointerId: e.pointerId,
      x: e.clientX,
      y: e.clientY,
      active: false,
      kind,
      id,
      start: toWorld(e.clientX, e.clientY),
      members,
    }
  }
  const move = (e: ReactPointerEvent) => {
    const d = drag.current
    if (!d || d.pointerId !== e.pointerId || d.kind === 'background') return
    if (!d.active) {
      if (Math.hypot(e.clientX - d.x, e.clientY - d.y) < DRAG_THRESHOLD) return
      d.active = true
      setDragging(true)
    }
    const p = toWorld(e.clientX, e.clientY)
    if (d.kind === 'node') onMove({ [d.id]: p })
    else {
      const moved: Record<string, { x: number; z: number }> = {}
      for (const [id, s] of d.members) moved[id] = { x: s.x + p.x - d.start.x, z: s.z + p.z - d.start.z }
      onMove(moved)
    }
  }
  const end = (e: ReactPointerEvent) => {
    const d = drag.current
    if (!d || d.pointerId !== e.pointerId) return
    drag.current = null
    setDragging(false)
    if (d.active) return
    if (d.kind === 'node') onActivate(d.id)
    else if (d.kind === 'background' && Math.hypot(e.clientX - d.x, e.clientY - d.y) < DRAG_THRESHOLD) onBackground()
  }

  const hovered = hoveredId ? byId.get(hoveredId) : undefined
  const rings = [3, 6, 9, 12, 15, 18, 21, 24, 27, 30].filter((r) => r < R * 1.6)

  return (
    <div
      ref={box}
      className="cu"
      data-dragging={dragging || undefined}
      data-reduced={reducedMotion || undefined}
      onPointerDown={(e) => begin(e, 'background', '')}
      onPointerMove={move}
      onPointerUp={end}
      onPointerCancel={end}
    >
      <svg
        className="cu__svg"
        viewBox={`${-originX / scale} ${-originY / scale} ${size.w / scale} ${size.h / scale}`}
        aria-hidden="true"
      >
        <defs>
          <radialGradient id={`${uid}-glow`}>
            <stop offset="0" stopColor="#ffe7b8" stopOpacity="0.9" />
            <stop offset="0.3" stopColor="#d6b887" stopOpacity="0.35" />
            <stop offset="1" stopColor="#d6b887" stopOpacity="0" />
          </radialGradient>
          <radialGradient id={`${uid}-pool`}>
            <stop offset="0" stopColor="#d6b887" stopOpacity="0.12" />
            <stop offset="1" stopColor="#d6b887" stopOpacity="0" />
          </radialGradient>
        </defs>

        <circle r={R * 1.5} fill={`url(#${uid}-pool)`} />
        <g className="cu__grid">
          {rings.map((r) => (
            <circle key={r} r={r} strokeWidth={px} data-major={r % 12 === 0 || undefined} />
          ))}
          {Array.from({ length: 24 }, (_, i) => {
            const a = (i / 24) * Math.PI * 2
            const r1 = rings[rings.length - 1] ?? R
            return (
              <line
                key={i}
                x1={Math.cos(a) * 3}
                y1={Math.sin(a) * 3}
                x2={Math.cos(a) * r1}
                y2={Math.sin(a) * r1}
                strokeWidth={px}
              />
            )
          })}
        </g>

        {view.clusters.map((c) => {
          const members = c.memberIds.map((id) => byId.get(id)).filter((n) => n !== undefined)
          if (members.length === 0) return null
          const cx = members.reduce((s, n) => s + n.x, 0) / members.length
          const cz = members.reduce((s, n) => s + n.z, 0) / members.length
          const r = Math.max(1.1, ...members.map((n) => Math.hypot(n.x - cx, n.z - cz))) + 0.8
          return (
            <g key={c.id} className="cu__cluster" data-state={c.state} data-together={c.seatTogether || undefined}>
              <circle className="cu__cluster-ring" cx={cx} cy={cz} r={r} strokeWidth={px * 1.2} />
              {c.seatTogether && <circle className="cu__cluster-inner" cx={cx} cy={cz} r={r + 6 * px} strokeWidth={px} />}
              <circle
                className="cu__cluster-hit"
                cx={cx}
                cy={cz}
                r={r}
                strokeWidth={px * 14}
                onPointerDown={(e) => begin(e, 'cluster', c.id, c.memberIds)}
              />
              <text className="cu__cluster-label" x={cx} y={cz + r + 16 * px} fontSize={11 * px} textAnchor="middle">
                {c.name}
                {c.seatTogether ? ' · seated together' : ''}
              </text>
            </g>
          )
        })}

        {view.links.map((l) => {
          const a = byId.get(l.from)
          const b = byId.get(l.to)
          if (!a || !b) return null
          const mx = (a.x + b.x) / 2
          const mz = (a.z + b.z) / 2
          const dx = b.x - a.x
          const dz = b.z - a.z
          const bend = LINK_BEND[l.kind]
          const qx = mx - dz * bend
          const qz = mz + dx * bend
          const t = 0.78
          const sx = (1 - t) ** 2 * a.x + 2 * (1 - t) * t * qx + t * t * b.x
          const sz = (1 - t) ** 2 * a.z + 2 * (1 - t) * t * qz + t * t * b.z
          return (
            <g key={`${l.id}:${l.kind}`} className="cu__link" data-kind={l.kind} data-state={l.state}>
              <path
                d={`M${a.x} ${a.z} Q${qx} ${qz} ${b.x} ${b.z}`}
                strokeWidth={px * (l.kind === 'mutual' ? 1.8 : 1.2)}
                strokeDasharray={l.kind.includes('apart') || l.kind.startsWith('preview') ? `${5 * px} ${4 * px}` : undefined}
              />
              {(l.kind === 'prefer' || l.kind === 'preview-prefer') && (
                <circle className="cu__spark" cx={sx} cy={sz} r={3 * px} />
              )}
            </g>
          )
        })}

        {view.nodes.map((n) => {
          const labelled = (showAllLabels && !['dim', 'muted', 'invalid'].includes(n.state)) || LABELLED_STATES.has(n.state) || n.id === hoveredId
          // Height (y) is shown as size: guests nearer the viewer are a touch larger.
          const depth = 1 + n.y * 0.04
          return (
            <g
              key={n.id}
              className="cu__node"
              data-state={n.state}
              data-rsvp={n.rsvp}
              data-hovered={n.id === hoveredId || undefined}
              transform={`translate(${n.x} ${n.z})`}
              onPointerDown={(e) => begin(e, 'node', n.id)}
              onPointerEnter={() => onHover(n.id)}
              onPointerLeave={() => onHover(null)}
            >
              <circle className="cu__glow" r={0.9 * depth} fill={`url(#${uid}-glow)`} />
              <circle className="cu__ring" r={0.3 * depth} strokeWidth={px * 1.3} strokeDasharray={n.rsvp === 'invited' ? `${0.36} ${0.17}` : undefined} />
              <circle className="cu__core" r={0.15 * depth} />
              <circle className="cu__hit" r={0.55} />
              {labelled && (
                <text
                  className="cu__label"
                  y={-0.5}
                  fontSize={(n.state === 'selected' || n.state === 'target' ? 18 : 12.5) * px}
                  textAnchor="middle"
                >
                  {n.label}
                </text>
              )}
            </g>
          )
        })}
      </svg>
      {hovered && !dragging && (
        <div
          className="cu__preview su-preview"
          style={{ left: originX + hovered.x * scale, top: originY + hovered.z * scale }}
        >
          {renderPreview(hovered.id)}
        </div>
      )}
    </div>
  )
}
