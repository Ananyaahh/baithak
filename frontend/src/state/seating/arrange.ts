import type { Guest, GuestId, GuestUniverseData } from '../guests/model'
import type { TableId, TableSpec, VenueLayout } from '../venue/model'
import { DEFAULT_WEIGHTS, includedGuests, zoneMatches } from './model'

/**
 * In-browser PREVIEW arranger.
 *
 * A small, deterministic greedy heuristic followed by a few improving swaps.
 * It respects the same hard rules as the backend (seat everyone once, table
 * capacity, required households, keep-apart, accessible seating) whenever it
 * can, and leaves a guest unseated rather than break one. It is not the
 * Baithak CP-SAT solver: it proves nothing and may miss better arrangements.
 * Its output is always labelled as a preview.
 */

interface Unit {
  readonly members: readonly Guest[]
  readonly accessible: boolean
}

function buildUnits(data: GuestUniverseData, included: readonly Guest[]): Unit[] {
  const units: Unit[] = []
  const done = new Set<GuestId>()
  for (const h of data.households) {
    if (!h.seatTogether) continue
    const members = included.filter((g) => g.householdId === h.id)
    if (members.length === 0) continue
    members.forEach((m) => done.add(m.id))
    units.push({ members, accessible: members.some((m) => m.requiresAccessibleSeating) })
  }
  // Remaining guests: keep members of an ordinary household adjacent in order.
  const rest = included
    .filter((g) => !done.has(g.id))
    .sort((a, b) => (a.householdId ?? '~').localeCompare(b.householdId ?? '~') || a.id.localeCompare(b.id))
  for (const g of rest) units.push({ members: [g], accessible: g.requiresAccessibleSeating })
  // Hardest first: accessible needs, then larger groups.
  return units.sort(
    (a, b) => Number(b.accessible) - Number(a.accessible) || b.members.length - a.members.length,
  )
}

export function arrangePreview(
  data: GuestUniverseData,
  layout: VenueLayout,
  includeInvited: boolean,
): Map<GuestId, TableId> {
  const included = includedGuests(data, includeInvited)
  const seat = new Map<GuestId, TableId>()
  const load = new Map<TableId, number>(layout.tables.map((t) => [t.id, 0]))
  const apart = new Map<GuestId, Set<GuestId>>()
  for (const k of data.keepApart) {
    if (!apart.has(k.a)) apart.set(k.a, new Set())
    if (!apart.has(k.b)) apart.set(k.b, new Set())
    apart.get(k.a)?.add(k.b)
    apart.get(k.b)?.add(k.a)
  }
  const companions = new Map<GuestId, Set<GuestId>>()
  for (const c of data.companions) {
    if (!companions.has(c.guestId)) companions.set(c.guestId, new Set())
    if (!companions.has(c.companionId)) companions.set(c.companionId, new Set())
    companions.get(c.guestId)?.add(c.companionId)
    companions.get(c.companionId)?.add(c.guestId)
  }
  const atTable = (t: TableId) => [...seat].filter(([, tt]) => tt === t).map(([g]) => g)

  const fits = (t: TableSpec, members: readonly Guest[], ignore?: GuestId) => {
    const used = (load.get(t.id) ?? 0) - (ignore && seat.get(ignore) === t.id ? 1 : 0)
    if (used + members.length > t.seats) return false
    if (members.some((m) => m.requiresAccessibleSeating) && !t.accessible) return false
    const here = atTable(t.id).filter((g) => g !== ignore)
    return !members.some((m) => here.some((g) => apart.get(m.id)?.has(g)))
  }
  const gain = (t: TableSpec, members: readonly Guest[], ignore?: GuestId) => {
    const here = atTable(t.id).filter((g) => g !== ignore)
    let s = 0
    for (const m of members) {
      for (const g of here) if (companions.get(m.id)?.has(g)) s += DEFAULT_WEIGHTS.companion
      for (const g of here) {
        const other = data.guests.find((x) => x.id === g)
        if (m.householdId && other?.householdId === m.householdId) s += 4
      }
      if (zoneMatches(layout, t.id, m.preferredZone)) s += DEFAULT_WEIGHTS.preferred_zone
    }
    return s
  }

  for (const unit of buildUnits(data, included)) {
    let best: TableSpec | null = null
    let bestScore = -Infinity
    for (const t of layout.tables) {
      if (!fits(t, unit.members)) continue
      // Prefer satisfied wishes, then fuller tables (a compact room), then layout order.
      const score = gain(t, unit.members) * 100 + (load.get(t.id) ?? 0)
      if (score > bestScore) {
        best = t
        bestScore = score
      }
    }
    if (!best) continue
    for (const m of unit.members) seat.set(m.id, best.id)
    load.set(best.id, (load.get(best.id) ?? 0) + unit.members.length)
  }

  // Improving moves for guests not bound to a required household.
  const bound = new Set(
    included.filter((g) => g.householdId && data.households.find((h) => h.id === g.householdId)?.seatTogether).map((g) => g.id),
  )
  for (let pass = 0; pass < 3; pass++) {
    let improved = false
    for (const g of included) {
      if (bound.has(g.id)) continue
      const current = seat.get(g.id)
      const from = layout.tables.find((t) => t.id === current)
      const base = from ? gain(from, [g], g.id) : -1
      for (const t of layout.tables) {
        if (t.id === current || !fits(t, [g])) continue
        if (gain(t, [g]) > base) {
          if (current) load.set(current, (load.get(current) ?? 1) - 1)
          seat.set(g.id, t.id)
          load.set(t.id, (load.get(t.id) ?? 0) + 1)
          improved = true
          break
        }
      }
    }
    if (!improved) break
  }
  return seat
}
