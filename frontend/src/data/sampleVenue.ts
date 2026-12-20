/**
 * Illustrative sample data for the introduction venue.
 *
 * This is NOT backend data and NOT an optimized seating plan. It is a small,
 * hand-written, deterministic dataset used only to demonstrate the visual
 * language of the venue (tables, guests and relationship preferences).
 */

export type TableId = 'T1' | 'T2' | 'T3' | 'T4'

export interface SampleTable {
  readonly id: TableId
  readonly name: string
  readonly seats: number
  /** Floor position in scene units (x, z). */
  readonly position: readonly [number, number]
}

export interface SampleGuest {
  readonly id: string
  readonly name: string
  readonly tableId: TableId
  /** Seat index around the table, 0-based, counted counter-clockwise. */
  readonly seat: number
}

export type RelationshipKind = 'companion' | 'keep-apart'

export interface SampleRelationship {
  readonly id: string
  readonly kind: RelationshipKind
  readonly a: string
  readonly b: string
}

export const SEATS_PER_TABLE = 6

export const TABLES: readonly SampleTable[] = [
  { id: 'T1', name: 'Table One', seats: SEATS_PER_TABLE, position: [-3.1, -2.4] },
  { id: 'T2', name: 'Table Two', seats: SEATS_PER_TABLE, position: [2.7, -3.3] },
  { id: 'T3', name: 'Table Three', seats: SEATS_PER_TABLE, position: [-2.5, 3.0] },
  { id: 'T4', name: 'Table Four', seats: SEATS_PER_TABLE, position: [3.3, 2.3] },
]

export const GUESTS: readonly SampleGuest[] = [
  { id: 'g01', name: 'Aanya Mehra', tableId: 'T1', seat: 0 },
  { id: 'g02', name: 'Rohan Mehra', tableId: 'T1', seat: 1 },
  { id: 'g03', name: 'Kavya Iyer', tableId: 'T1', seat: 2 },
  { id: 'g04', name: 'Dev Malhotra', tableId: 'T1', seat: 3 },
  { id: 'g05', name: 'Ishita Rao', tableId: 'T1', seat: 4 },

  { id: 'g06', name: 'Arjun Kapoor', tableId: 'T2', seat: 0 },
  { id: 'g07', name: 'Meera Kapoor', tableId: 'T2', seat: 1 },
  { id: 'g08', name: 'Nikhil Sharma', tableId: 'T2', seat: 2 },
  { id: 'g09', name: 'Tara Sharma', tableId: 'T2', seat: 3 },
  { id: 'g10', name: 'Vikram Sethi', tableId: 'T2', seat: 5 },

  { id: 'g11', name: 'Priya Nair', tableId: 'T3', seat: 0 },
  { id: 'g12', name: 'Sameer Nair', tableId: 'T3', seat: 1 },
  { id: 'g13', name: 'Leela Banerjee', tableId: 'T3', seat: 3 },
  { id: 'g14', name: 'Kabir Anand', tableId: 'T3', seat: 4 },

  { id: 'g15', name: 'Zoya Qureshi', tableId: 'T4', seat: 0 },
  { id: 'g16', name: 'Aditya Rao', tableId: 'T4', seat: 1 },
  { id: 'g17', name: 'Nandini Pillai', tableId: 'T4', seat: 3 },
  { id: 'g18', name: 'Harsh Vora', tableId: 'T4', seat: 4 },
]

export const RELATIONSHIPS: readonly SampleRelationship[] = [
  { id: 'r01', kind: 'companion', a: 'g01', b: 'g02' },
  { id: 'r02', kind: 'companion', a: 'g03', b: 'g05' },
  { id: 'r03', kind: 'companion', a: 'g06', b: 'g07' },
  { id: 'r04', kind: 'companion', a: 'g08', b: 'g09' },
  { id: 'r05', kind: 'companion', a: 'g11', b: 'g12' },
  { id: 'r06', kind: 'companion', a: 'g13', b: 'g14' },
  { id: 'r07', kind: 'companion', a: 'g15', b: 'g16' },
  { id: 'r08', kind: 'companion', a: 'g17', b: 'g18' },
  // Companions seated at different tables — shows a cross-table preference.
  { id: 'r09', kind: 'companion', a: 'g05', b: 'g16' },
  { id: 'r10', kind: 'companion', a: 'g10', b: 'g14' },
  // Keep-apart preferences, deliberately at distant tables.
  { id: 'r11', kind: 'keep-apart', a: 'g04', b: 'g18' },
  { id: 'r12', kind: 'keep-apart', a: 'g09', b: 'g11' },
]

/* ----------------------------------------------------------------------------
 * Derived, precomputed lookups (built once at module load).
 * ------------------------------------------------------------------------- */

export const TABLE_BY_ID: ReadonlyMap<TableId, SampleTable> = new Map(
  TABLES.map((t) => [t.id, t]),
)

export const GUEST_BY_ID: ReadonlyMap<string, SampleGuest> = new Map(
  GUESTS.map((g) => [g.id, g]),
)

export const GUESTS_BY_TABLE: ReadonlyMap<TableId, readonly SampleGuest[]> =
  new Map(
    TABLES.map((t) => [
      t.id,
      GUESTS.filter((g) => g.tableId === t.id).sort((x, y) => x.seat - y.seat),
    ]),
  )

const relationsByGuest = new Map<string, SampleRelationship[]>()
for (const r of RELATIONSHIPS) {
  for (const id of [r.a, r.b]) {
    const list = relationsByGuest.get(id) ?? []
    list.push(r)
    relationsByGuest.set(id, list)
  }
}

export function relationshipsOf(guestId: string): readonly SampleRelationship[] {
  return relationsByGuest.get(guestId) ?? []
}

export function otherGuest(r: SampleRelationship, guestId: string): string {
  return r.a === guestId ? r.b : r.a
}

/** How a guest relates to the focused guest, if at all. */
export function relationTo(
  focusId: string,
  guestId: string,
): RelationshipKind | null {
  for (const r of relationshipsOf(focusId)) {
    if (otherGuest(r, focusId) === guestId) return r.kind
  }
  return null
}

/* ----------------------------------------------------------------------------
 * Seat geometry shared by chairs, markers and relationship lines.
 * ------------------------------------------------------------------------- */

export const TABLE_RADIUS = 0.95
export const CHAIR_RADIUS = 1.42
export const MARKER_HEIGHT = 1.55

export function seatAngle(seat: number): number {
  // Offset so that no chair points straight at the default camera.
  return (seat / SEATS_PER_TABLE) * Math.PI * 2 + Math.PI / SEATS_PER_TABLE
}

export function seatPosition(
  table: SampleTable,
  seat: number,
  radius = CHAIR_RADIUS,
): [number, number] {
  const angle = seatAngle(seat)
  return [
    table.position[0] + Math.cos(angle) * radius,
    table.position[1] + Math.sin(angle) * radius,
  ]
}

export function markerPosition(guest: SampleGuest): [number, number, number] {
  const table = TABLE_BY_ID.get(guest.tableId)
  if (!table) throw new Error(`Unknown table ${guest.tableId}`)
  const [x, z] = seatPosition(table, guest.seat)
  return [x, MARKER_HEIGHT, z]
}
