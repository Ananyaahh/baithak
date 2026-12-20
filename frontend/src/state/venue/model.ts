/**
 * Venue layout — local, in-memory state for Page 4 (Design your venue).
 *
 * Units are metres on the floor plane (x to the right, z towards the viewer).
 * Nothing here is persisted or sent to the backend; the backend has no venue
 * or table endpoints. Future mapping (backend/app/models/venue.py):
 *   TableSpec.name / seats / zoneId / accessible → Table.name / capacity / zone_id / is_accessible
 *   Zone.name                                     → Zone.name
 *   shape, position and rotation                  → no backend field yet (presentation only)
 */

export type TableShape = 'round' | 'rect'
export type TableId = string
export type ZoneId = string

export interface TableSpec {
  readonly id: TableId
  readonly name: string
  readonly shape: TableShape
  readonly seats: number
  /** Centre on the floor, metres. */
  readonly x: number
  readonly z: number
  /** Radians about the vertical axis. */
  readonly rotation: number
  readonly zoneId: ZoneId | null
  /** Can seat guests who need accessible seating (backend HC-5). */
  readonly accessible: boolean
  readonly origin: 'demo' | 'manual'
}

export interface Zone {
  readonly id: ZoneId
  readonly name: string
  /** Index into ZONE_TONES. */
  readonly tone: number
}

export interface VenueLayout {
  /** Usable floor area (metres), centred on the origin. */
  readonly width: number
  readonly depth: number
  readonly tables: readonly TableSpec[]
  readonly zones: readonly Zone[]
}

export const ZONE_TONES = ['#d6b887', '#a5b7a0', '#c77c70', '#9fb2bd', '#c9a196'] as const

export const VENUE_LIMITS = {
  tables: 40,
  tableName: 60,
  zoneName: 60,
  zones: 8,
  round: { min: 2, max: 12 },
  rect: { min: 2, max: 14 },
} as const

export const ROUND_RADIUS = 0.95
/** Rectangular banquet table: 0.9 m deep, length grows with seats on each long side. */
export const RECT_DEPTH = 0.9
export const SEAT_PITCH = 0.62
export const CHAIR_OFFSET = 0.47

export function rectLength(seats: number): number {
  const perSide = Math.ceil(seats / 2)
  return Math.max(1.2, perSide * SEAT_PITCH + 0.3)
}

/** Half-extents of a table including its chairs, in its own frame. */
export function tableExtents(t: Pick<TableSpec, 'shape' | 'seats'>): { hx: number; hz: number } {
  if (t.shape === 'round') {
    const r = ROUND_RADIUS + CHAIR_OFFSET + 0.25
    return { hx: r, hz: r }
  }
  return { hx: rectLength(t.seats) / 2 + 0.15, hz: RECT_DEPTH / 2 + CHAIR_OFFSET + 0.25 }
}

/** Footprint radius used for bounds and overlap checks (conservative). */
export function footprintRadius(t: Pick<TableSpec, 'shape' | 'seats'>): number {
  const { hx, hz } = tableExtents(t)
  return t.shape === 'round' ? hx : Math.hypot(hx, hz) * 0.82
}

export interface SeatPose {
  readonly x: number
  readonly z: number
  /** Direction the seated guest faces (towards the table). */
  readonly facing: number
}

/** Chair positions in the table's local frame. */
export function seatPoses(t: Pick<TableSpec, 'shape' | 'seats'>): SeatPose[] {
  const out: SeatPose[] = []
  if (t.shape === 'round') {
    const r = ROUND_RADIUS + CHAIR_OFFSET
    for (let i = 0; i < t.seats; i++) {
      const a = (i / t.seats) * Math.PI * 2 + Math.PI / 2
      const x = Math.cos(a) * r
      const z = Math.sin(a) * r
      out.push({ x, z, facing: Math.atan2(-x, -z) })
    }
    return out
  }
  const perSide = Math.ceil(t.seats / 2)
  const len = rectLength(t.seats)
  const z = RECT_DEPTH / 2 + CHAIR_OFFSET - 0.08
  for (let i = 0; i < t.seats; i++) {
    const side = i % 2 === 0 ? 1 : -1
    const k = Math.floor(i / 2)
    const count = side === 1 ? perSide : Math.floor(t.seats / 2)
    const span = (count - 1) * SEAT_PITCH
    const x = -span / 2 + k * SEAT_PITCH
    out.push({ x: Math.max(-len / 2, Math.min(len / 2, x)), z: z * side, facing: side === 1 ? Math.PI : 0 })
  }
  return out
}

/** World position of a seat. */
export function seatWorld(t: TableSpec, index: number): { x: number; z: number; facing: number } {
  const pose = seatPoses(t)[index] ?? { x: 0, z: 0, facing: 0 }
  const c = Math.cos(t.rotation)
  const s = Math.sin(t.rotation)
  return {
    x: t.x + pose.x * c + pose.z * s,
    z: t.z - pose.x * s + pose.z * c,
    facing: pose.facing + t.rotation,
  }
}

export function clampSeats(shape: TableShape, seats: number): number {
  const lim = VENUE_LIMITS[shape]
  return Math.max(lim.min, Math.min(lim.max, Math.round(seats)))
}

/** Keep a table's footprint inside the usable area. */
export function clampToVenue(layout: Pick<VenueLayout, 'width' | 'depth'>, t: TableSpec, x: number, z: number) {
  const r = footprintRadius(t)
  const hx = Math.max(0, layout.width / 2 - r)
  const hz = Math.max(0, layout.depth / 2 - r)
  return { x: Math.max(-hx, Math.min(hx, x)), z: Math.max(-hz, Math.min(hz, z)) }
}

export function totalSeats(layout: VenueLayout): number {
  return layout.tables.reduce((n, t) => n + t.seats, 0)
}

/** Pairs of tables whose footprints overlap (chairs would collide). */
export function overlappingTables(layout: VenueLayout): Set<TableId> {
  const out = new Set<TableId>()
  const ts = layout.tables
  for (let i = 0; i < ts.length; i++)
    for (let j = i + 1; j < ts.length; j++) {
      const a = ts[i]
      const b = ts[j]
      if (Math.hypot(a.x - b.x, a.z - b.z) < footprintRadius(a) + footprintRadius(b) - 0.35) {
        out.add(a.id)
        out.add(b.id)
      }
    }
  return out
}

export function newTableId(): TableId {
  return `table-${typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : Math.random().toString(36).slice(2)}`
}

export function nextTableName(layout: VenueLayout): string {
  const used = new Set(layout.tables.map((t) => t.name.toLowerCase()))
  for (let n = layout.tables.length + 1; ; n++) {
    const name = `Table ${n}`
    if (!used.has(name.toLowerCase())) return name
  }
}

/** A sensible starting room: eight rounds, a head table and two zones. Clearly a demonstration. */
export function demoVenue(): VenueLayout {
  const zones: Zone[] = [
    { id: 'zone-stage', name: 'Near the stage', tone: 0 },
    { id: 'zone-garden', name: 'Garden side', tone: 1 },
  ]
  const t = (
    key: string,
    name: string,
    shape: TableShape,
    seats: number,
    x: number,
    z: number,
    zoneId: ZoneId | null,
    accessible = false,
    rotation = 0,
  ): TableSpec => ({ id: `demo-table-${key}`, name, shape, seats, x, z, rotation, zoneId, accessible, origin: 'demo' })
  return {
    width: 14.8,
    depth: 14.8,
    zones,
    tables: [
      t('head', 'Head table', 'rect', 8, 0, -5.4, 'zone-stage'),
      t('1', 'Jasmine', 'round', 8, -4.3, -1.6, 'zone-stage', true),
      t('2', 'Marigold', 'round', 8, 0, -1.4, 'zone-stage'),
      t('3', 'Lotus', 'round', 8, 4.3, -1.6, 'zone-stage'),
      t('4', 'Peony', 'round', 6, -4.3, 2.9, 'zone-garden', true),
      t('5', 'Magnolia', 'round', 6, 0, 3.1, 'zone-garden'),
      t('6', 'Camellia', 'round', 6, 4.3, 2.9, 'zone-garden'),
    ],
  }
}

export const EMPTY_VENUE: VenueLayout = { width: 14.8, depth: 14.8, tables: [], zones: [] }
