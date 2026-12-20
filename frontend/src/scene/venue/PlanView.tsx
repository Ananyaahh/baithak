import { useRef } from 'react'

import { GuestPortrait } from '../../portraits/GuestPortrait'
import { backdropFor } from '../../portraits/traits'
import { RECT_DEPTH, ROUND_RADIUS, ZONE_TONES, rectLength, seatPoses, seatWorld, type TableId } from '../../state/venue/model'
import type { VenueStageProps } from './VenueStage'

/**
 * Overhead floor plan in SVG: the WebGL fallback for the shared venue.
 * Same props and behaviour as the 3D stage (select, drag in edit mode,
 * guests at their assigned seats), without the 3D rendering.
 */
export function PlanView(props: VenueStageProps) {
  const { layout, mode, selectedTableId, conflictTableIds, guests, highlightGuests, onSelectTable, onMoveTable } = props
  const svg = useRef<SVGSVGElement>(null)
  const drag = useRef<{ id: TableId; dx: number; dz: number; moved: boolean; sx: number; sy: number } | null>(null)
  const pad = 1.2
  const w = layout.width + pad * 2
  const d = layout.depth + pad * 2
  const toWorld = (e: React.PointerEvent) => {
    const el = svg.current
    if (!el) return { x: 0, z: 0 }
    const pt = el.createSVGPoint()
    pt.x = e.clientX
    pt.y = e.clientY
    const p = pt.matrixTransform(el.getScreenCTM()?.inverse())
    return { x: p.x, z: p.y }
  }
  const tableById = new Map(layout.tables.map((t) => [t.id, t]))

  return (
    <svg
      ref={svg}
      className="plan"
      viewBox={`${-w / 2} ${-d / 2} ${w} ${d}`}
      role="img"
      aria-label={`Floor plan with ${layout.tables.length} tables`}
      onPointerMove={(e) => {
        const g = drag.current
        if (!g || !onMoveTable) return
        if (!g.moved && Math.hypot(e.clientX - g.sx, e.clientY - g.sy) < 4) return
        g.moved = true
        const p = toWorld(e)
        onMoveTable(g.id, p.x + g.dx, p.z + g.dz)
      }}
      onPointerUp={() => {
        const g = drag.current
        drag.current = null
        if (g && !g.moved) onSelectTable(g.id === selectedTableId ? null : g.id)
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onSelectTable(null)
      }}
    >
      <rect className="plan__floor" x={-layout.width / 2} y={-layout.depth / 2} width={layout.width} height={layout.depth} rx={0.2} />
      {layout.tables.map((t) => {
        const zone = t.zoneId ? layout.zones.find((z) => z.id === t.zoneId) : undefined
        const state = t.id === selectedTableId ? 'selected' : conflictTableIds.has(t.id) ? 'conflict' : 'idle'
        const len = rectLength(t.seats)
        return (
          <g
            key={t.id}
            className="plan__table"
            data-state={state}
            transform={`translate(${t.x} ${t.z}) rotate(${(-t.rotation * 180) / Math.PI})`}
            onPointerDown={(e) => {
              e.stopPropagation()
              const p = toWorld(e)
              drag.current = { id: t.id, dx: t.x - p.x, dz: t.z - p.z, moved: false, sx: e.clientX, sy: e.clientY }
              if (mode === 'edit') (e.currentTarget.ownerSVGElement ?? e.currentTarget).setPointerCapture?.(e.pointerId)
              if (mode !== 'edit') drag.current = { ...drag.current, moved: false }
            }}
          >
            {zone && <circle r={2.1} className="plan__zone" style={{ fill: ZONE_TONES[zone.tone % ZONE_TONES.length] }} />}
            {seatPoses(t).map((s, i) => (
              <circle key={i} cx={s.x} cy={s.z} r={0.2} className="plan__chair" />
            ))}
            {t.shape === 'round' ? (
              <circle r={ROUND_RADIUS} className="plan__top" />
            ) : (
              <rect x={-len / 2} y={-RECT_DEPTH / 2} width={len} height={RECT_DEPTH} rx={0.06} className="plan__top" />
            )}
            <text className="plan__name" y={0.12} transform={`rotate(${(t.rotation * 180) / Math.PI})`}>
              {t.name}
            </text>
          </g>
        )
      })}
      {mode === 'seating' &&
        guests.map((g) => {
          const t = tableById.get(g.tableId)
          if (!t) return null
          const p = seatWorld(t, g.seat)
          return (
            // Drawn at 100× inside a scaled group: browsers snap foreignObject boxes to whole
            // user units, which in a plan measured in metres would knock faces off their chairs.
            <g key={g.id} transform={`translate(${p.x - 0.26} ${p.z - 0.26}) scale(0.01)`}>
              <foreignObject width={52} height={52} className="plan__guest" data-lit={highlightGuests.has(g.id) || undefined}>
                <GuestPortrait guestId={g.id} backdrop={backdropFor(g.backdropKey)} className="plan__face" />
              </foreignObject>
            </g>
          )
        })}
    </svg>
  )
}
