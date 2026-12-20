import { QuadraticBezierLine } from '@react-three/drei'
import { useFrame } from '@react-three/fiber'
import { memo, useMemo, useRef, type ComponentRef } from 'react'

import {
  GUEST_BY_ID,
  MARKER_HEIGHT,
  RELATIONSHIPS,
  markerPosition,
  type SampleRelationship,
} from '../data/sampleVenue'
import { focusGuestId, venueStore, type VenueState } from '../state/venueStore'
import { PALETTE } from './palette'

/**
 * Arched connections between guests.
 *
 * - At rest, companion preferences are drawn as faint gold threads.
 * - Selecting a table brings its guests' connections forward.
 * - Hovering or selecting a guest isolates that guest's connections:
 *   gold for companions, a dashed terracotta arc for keep-apart.
 * Opacity and width are interpolated in the render loop (no re-renders).
 */

interface LineStyle {
  readonly opacity: number
  readonly width: number
}

function styleFor(s: VenueState, r: SampleRelationship): LineStyle {
  const focus = focusGuestId(s)
  const keepApart = r.kind === 'keep-apart'
  if (focus) {
    if (r.a === focus || r.b === focus) return { opacity: 0.95, width: keepApart ? 1.6 : 2.2 }
    return { opacity: 0, width: 1 }
  }
  if (s.selectedTableId) {
    const involved =
      GUEST_BY_ID.get(r.a)?.tableId === s.selectedTableId ||
      GUEST_BY_ID.get(r.b)?.tableId === s.selectedTableId
    if (involved) return { opacity: keepApart ? 0.55 : 0.7, width: 1.6 }
    return { opacity: 0, width: 1 }
  }
  return keepApart ? { opacity: 0, width: 1 } : { opacity: 0.16, width: 1 }
}

interface RelationshipLineProps {
  readonly relationship: SampleRelationship
  readonly reducedMotion: boolean
}

function RelationshipLine({ relationship, reducedMotion }: RelationshipLineProps) {
  const ref = useRef<ComponentRef<typeof QuadraticBezierLine>>(null)
  const keepApart = relationship.kind === 'keep-apart'

  const [start, mid, end] = useMemo(() => {
    const a = GUEST_BY_ID.get(relationship.a)
    const b = GUEST_BY_ID.get(relationship.b)
    if (!a || !b) throw new Error(`Unknown guest in ${relationship.id}`)
    const pa = markerPosition(a)
    const pb = markerPosition(b)
    const dist = Math.hypot(pa[0] - pb[0], pa[2] - pb[2])
    const m: [number, number, number] = [
      (pa[0] + pb[0]) / 2,
      MARKER_HEIGHT + 0.25 + dist * 0.22,
      (pa[2] + pb[2]) / 2,
    ]
    return [pa, m, pb] as const
  }, [relationship])

  useFrame((_, delta) => {
    const line = ref.current
    if (!line) return
    const mat = line.material
    const style = styleFor(venueStore.getState(), relationship)
    const k = 1 - Math.exp(-delta * 7)
    mat.opacity += (style.opacity - mat.opacity) * k
    mat.linewidth += (style.width - mat.linewidth) * k
    line.visible = mat.opacity > 0.01
    if (keepApart && !reducedMotion) mat.dashOffset -= delta * 0.25
  })

  return (
    <QuadraticBezierLine
      ref={ref}
      start={start}
      mid={mid}
      end={end}
      color={keepApart ? PALETTE.conflict : PALETTE.champagne}
      lineWidth={1}
      transparent
      opacity={0}
      depthWrite={false}
      toneMapped={false}
      dashed={keepApart}
      dashSize={0.14}
      gapSize={0.1}
      raycast={() => null}
    />
  )
}

const Line = memo(RelationshipLine)

function RelationshipLinesImpl({ reducedMotion }: { readonly reducedMotion: boolean }) {
  return (
    <group>
      {RELATIONSHIPS.map((r) => (
        <Line key={r.id} relationship={r} reducedMotion={reducedMotion} />
      ))}
    </group>
  )
}

export const RelationshipLines = memo(RelationshipLinesImpl)
