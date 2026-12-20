import {
  VENUE_LIMITS,
  ZONE_TONES,
  clampSeats,
  clampToVenue,
  newTableId,
  nextTableName,
  type TableId,
  type TableShape,
  type TableSpec,
  type VenueLayout,
  type ZoneId,
} from './model'

export type VenueAction =
  | { readonly type: 'load'; readonly layout: VenueLayout }
  | { readonly type: 'add-table'; readonly shape: TableShape; readonly id?: TableId; readonly x?: number; readonly z?: number }
  | { readonly type: 'move-table'; readonly id: TableId; readonly x: number; readonly z: number }
  | { readonly type: 'rotate-table'; readonly id: TableId; readonly by: number }
  | {
      readonly type: 'update-table'
      readonly id: TableId
      readonly patch: Partial<Pick<TableSpec, 'name' | 'shape' | 'seats' | 'zoneId' | 'accessible'>>
    }
  | { readonly type: 'duplicate-table'; readonly id: TableId }
  | { readonly type: 'remove-table'; readonly id: TableId }
  | { readonly type: 'add-zone'; readonly name: string }
  | { readonly type: 'rename-zone'; readonly id: ZoneId; readonly name: string }
  | { readonly type: 'remove-zone'; readonly id: ZoneId }

/** Find a free spot for a new table, scanning a grid from the centre outwards. */
function freeSpot(layout: VenueLayout, probe: TableSpec): { x: number; z: number } {
  const step = 0.8
  const candidates: { x: number; z: number; d: number }[] = []
  for (let x = -layout.width / 2; x <= layout.width / 2; x += step)
    for (let z = -layout.depth / 2; z <= layout.depth / 2; z += step) candidates.push({ x, z, d: Math.hypot(x, z) })
  candidates.sort((a, b) => a.d - b.d)
  for (const c of candidates) {
    const p = clampToVenue(layout, probe, c.x, c.z)
    const ok = layout.tables.every((t) => Math.hypot(t.x - p.x, t.z - p.z) > 3.1)
    if (ok) return p
  }
  return clampToVenue(layout, probe, 0, 0)
}

function mapTable(layout: VenueLayout, id: TableId, fn: (t: TableSpec) => TableSpec): VenueLayout {
  return { ...layout, tables: layout.tables.map((t) => (t.id === id ? fn(t) : t)) }
}

export function venueReducer(layout: VenueLayout, action: VenueAction): VenueLayout {
  switch (action.type) {
    case 'load':
      return action.layout
    case 'add-table': {
      if (layout.tables.length >= VENUE_LIMITS.tables) return layout
      const probe: TableSpec = {
        id: action.id ?? newTableId(),
        name: nextTableName(layout),
        shape: action.shape,
        seats: 8,
        x: 0,
        z: 0,
        rotation: 0,
        zoneId: null,
        accessible: false,
        origin: 'manual',
      }
      const at =
        action.x !== undefined && action.z !== undefined
          ? clampToVenue(layout, probe, action.x, action.z)
          : freeSpot(layout, probe)
      return { ...layout, tables: [...layout.tables, { ...probe, ...at }] }
    }
    case 'move-table':
      return mapTable(layout, action.id, (t) => ({ ...t, ...clampToVenue(layout, t, action.x, action.z) }))
    case 'rotate-table':
      return mapTable(layout, action.id, (t) => {
        const turn = Math.PI * 2
        return { ...t, rotation: (((t.rotation + action.by) % turn) + turn) % turn }
      })
    case 'update-table':
      return mapTable(layout, action.id, (t) => {
        const shape = action.patch.shape ?? t.shape
        const seats = clampSeats(shape, action.patch.seats ?? t.seats)
        const name = action.patch.name !== undefined ? action.patch.name.slice(0, VENUE_LIMITS.tableName) : t.name
        const next = { ...t, ...action.patch, name, shape, seats }
        // A longer table may now cross the boundary.
        return { ...next, ...clampToVenue(layout, next, next.x, next.z) }
      })
    case 'duplicate-table': {
      const src = layout.tables.find((t) => t.id === action.id)
      if (!src || layout.tables.length >= VENUE_LIMITS.tables) return layout
      const copy: TableSpec = { ...src, id: newTableId(), name: nextTableName(layout), origin: 'manual' }
      return { ...layout, tables: [...layout.tables, { ...copy, ...freeSpot(layout, copy) }] }
    }
    case 'remove-table':
      return { ...layout, tables: layout.tables.filter((t) => t.id !== action.id) }
    case 'add-zone': {
      const name = action.name.trim().slice(0, VENUE_LIMITS.zoneName)
      if (!name || layout.zones.length >= VENUE_LIMITS.zones) return layout
      if (layout.zones.some((z) => z.name.toLowerCase() === name.toLowerCase())) return layout
      const tone = layout.zones.length % ZONE_TONES.length
      const id = `zone-${newTableId().slice(6)}`
      return { ...layout, zones: [...layout.zones, { id, name, tone }] }
    }
    case 'rename-zone': {
      const name = action.name.trim().slice(0, VENUE_LIMITS.zoneName)
      if (!name) return layout
      return { ...layout, zones: layout.zones.map((z) => (z.id === action.id ? { ...z, name } : z)) }
    }
    case 'remove-zone':
      return {
        ...layout,
        zones: layout.zones.filter((z) => z.id !== action.id),
        tables: layout.tables.map((t) => (t.zoneId === action.id ? { ...t, zoneId: null } : t)),
      }
  }
}
