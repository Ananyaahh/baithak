import { nameKey, type GuestId, type GuestUniverseData, type Rsvp } from './model'

export type NeedFilter = 'any' | 'accessible' | 'dietary'
export type RelationFilter = 'any' | 'prefer' | 'apart' | 'household' | 'unconnected'

export interface GuestFilters {
  readonly query: string
  readonly rsvp: Rsvp | 'all'
  readonly need: NeedFilter
  readonly relation: RelationFilter
}

export const NO_FILTERS: GuestFilters = { query: '', rsvp: 'all', need: 'any', relation: 'any' }

export function filtersActive(f: GuestFilters): boolean {
  return nameKey(f.query) !== '' || f.rsvp !== 'all' || f.need !== 'any' || f.relation !== 'any'
}

/** Guests matching search and filters, or null when nothing is being filtered. */
export function matchGuests(data: GuestUniverseData, f: GuestFilters): ReadonlySet<GuestId> | null {
  if (!filtersActive(f)) return null
  const key = nameKey(f.query)
  const households = new Map(data.households.map((h) => [h.id, nameKey(h.name)]))
  const prefer = new Set(data.companions.flatMap((c) => [c.guestId, c.companionId]))
  const apart = new Set(data.keepApart.flatMap((k) => [k.a, k.b]))
  const result = new Set<GuestId>()
  for (const g of data.guests) {
    if (key) {
      const hay = [nameKey(g.fullName), households.get(g.householdId ?? '') ?? '', nameKey(g.dietary.join(' ')), nameKey(g.preferredZone)]
      if (!hay.some((h) => h.includes(key))) continue
    }
    if (f.rsvp !== 'all' && g.rsvp !== f.rsvp) continue
    if (f.need === 'accessible' && !g.requiresAccessibleSeating && !g.accessibilityNotes) continue
    if (f.need === 'dietary' && g.dietary.length === 0) continue
    if (f.relation === 'prefer' && !prefer.has(g.id)) continue
    if (f.relation === 'apart' && !apart.has(g.id)) continue
    if (f.relation === 'household' && !g.householdId) continue
    if (f.relation === 'unconnected' && (g.householdId || prefer.has(g.id) || apart.has(g.id))) continue
    result.add(g.id)
  }
  return result
}
