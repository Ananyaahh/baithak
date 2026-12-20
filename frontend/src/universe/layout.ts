import type { GuestId, GuestUniverseData } from '../state/guests/model'
import type { Position2 } from './types'

/**
 * Deterministic force-directed layout for the guest constellation.
 *
 * - Members of a household are drawn to their household's centre (clusters).
 * - Companion wishes act as soft springs; keep-apart rules push guests away.
 * - Everyone repels everyone a little, with weak gravity to the centre.
 *
 * The result is warm-started from the previous layout, so adding one guest
 * does not reshuffle the whole sky. The cache is presentation state only.
 */

export interface LayoutPoint {
  readonly x: number
  readonly y: number
  readonly z: number
}

const cache = new Map<GuestId, Position2>()

function hash(value: string): number {
  let h = 2166136261
  for (let i = 0; i < value.length; i++) {
    h ^= value.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return (h >>> 0) / 4294967296
}

const GOLDEN = Math.PI * (3 - Math.sqrt(5))

let lastKey = ''
let lastResult: ReadonlyMap<GuestId, LayoutPoint> = new Map()

/** Only structure (guests, households, relationships) affects the layout. */
function structureKey(data: GuestUniverseData): string {
  return [
    data.guests.map((g) => `${g.id}:${g.householdId ?? ''}`).join('|'),
    data.companions.map((c) => `${c.guestId}>${c.companionId}`).join('|'),
    data.keepApart.map((k) => `${k.a}x${k.b}`).join('|'),
  ].join('#')
}

/** Layout for the current structure; unchanged structure returns the same result. */
export function computeLayout(data: GuestUniverseData): ReadonlyMap<GuestId, LayoutPoint> {
  const key = structureKey(data)
  if (key === lastKey) return lastResult
  lastKey = key
  lastResult = simulate(data)
  return lastResult
}

function simulate(data: GuestUniverseData): Map<GuestId, LayoutPoint> {
  const guests = data.guests
  const n = guests.length
  const result = new Map<GuestId, LayoutPoint>()
  if (n === 0) {
    cache.clear()
    return result
  }

  const index = new Map(guests.map((g, i) => [g.id, i]))
  const xs = new Float64Array(n)
  const zs = new Float64Array(n)
  const fixedHousehold = new Map<string, Position2>()

  // Initial positions: previous layout, else beside a placed household member,
  // else a slot on a golden-angle spiral (one slot per household or single).
  let warm = 0
  const groups: string[] = []
  for (const g of guests) {
    const key = g.householdId ?? g.id
    if (!groups.includes(key)) groups.push(key)
  }
  guests.forEach((g, i) => {
    const prev = cache.get(g.id)
    if (prev) {
      xs[i] = prev.x
      zs[i] = prev.z
      warm += 1
      if (g.householdId && !fixedHousehold.has(g.householdId)) fixedHousehold.set(g.householdId, prev)
    }
  })
  guests.forEach((g, i) => {
    if (cache.has(g.id)) return
    const jitterA = hash(g.id) * Math.PI * 2
    const jitterR = 0.8 + hash(`${g.id}r`) * 0.8
    const anchor = g.householdId ? fixedHousehold.get(g.householdId) : undefined
    if (anchor) {
      xs[i] = anchor.x + Math.cos(jitterA) * jitterR
      zs[i] = anchor.z + Math.sin(jitterA) * jitterR
      return
    }
    const slot = groups.indexOf(g.householdId ?? g.id)
    const spread = warm > 0 ? Math.max(0, groups.length - 1) : slot
    const r = 2.6 * Math.sqrt(spread + 1)
    const a = (warm > 0 ? spread + hash(g.id) * 3 : slot) * GOLDEN
    xs[i] = Math.cos(a) * r + Math.cos(jitterA) * jitterR * 0.6
    zs[i] = Math.sin(a) * r + Math.sin(jitterA) * jitterR * 0.6
    if (g.householdId && !fixedHousehold.has(g.householdId))
      fixedHousehold.set(g.householdId, { x: xs[i], z: zs[i] })
  })

  const springs: [number, number, number, number][] = [] // a, b, rest, strength
  for (const c of data.companions) {
    const a = index.get(c.guestId)
    const b = index.get(c.companionId)
    if (a !== undefined && b !== undefined) springs.push([a, b, 3.4, 0.03])
  }
  const repulsors: [number, number][] = []
  for (const k of data.keepApart) {
    const a = index.get(k.a)
    const b = index.get(k.b)
    if (a !== undefined && b !== undefined) repulsors.push([a, b])
  }
  const householdOf = guests.map((g) => g.householdId)

  const iterations = warm === n ? 40 : warm > 0 ? 110 : 280
  const fx = new Float64Array(n)
  const fz = new Float64Array(n)
  const centroids = new Map<string, { x: number; z: number; count: number }>()

  for (let it = 0; it < iterations; it++) {
    const alpha = 1 - it / iterations
    fx.fill(0)
    fz.fill(0)

    // Pairwise repulsion; household members tolerate closer company.
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        let dx = xs[j] - xs[i]
        let dz = zs[j] - zs[i]
        let d2 = dx * dx + dz * dz
        if (d2 < 1e-6) {
          dx = hash(`${i}-${j}`) - 0.5
          dz = hash(`${j}-${i}`) - 0.5
          d2 = dx * dx + dz * dz
        }
        if (d2 > 64) continue
        const same = householdOf[i] !== null && householdOf[i] === householdOf[j]
        const f = (same ? 2.3 : 2.6) / Math.max(d2, 0.4)
        const d = Math.sqrt(d2)
        fx[i] -= (dx / d) * f
        fz[i] -= (dz / d) * f
        fx[j] += (dx / d) * f
        fz[j] += (dz / d) * f
      }
    }

    // Household cohesion.
    centroids.clear()
    for (let i = 0; i < n; i++) {
      const h = householdOf[i]
      if (!h) continue
      const c = centroids.get(h) ?? { x: 0, z: 0, count: 0 }
      c.x += xs[i]
      c.z += zs[i]
      c.count += 1
      centroids.set(h, c)
    }
    for (let i = 0; i < n; i++) {
      const h = householdOf[i]
      if (!h) continue
      const c = centroids.get(h)
      if (!c || c.count < 2) continue
      fx[i] += (c.x / c.count - xs[i]) * 0.14
      fz[i] += (c.z / c.count - zs[i]) * 0.14
    }

    for (const [a, b, rest, k] of springs) {
      const dx = xs[b] - xs[a]
      const dz = zs[b] - zs[a]
      const d = Math.sqrt(dx * dx + dz * dz) || 0.01
      const f = (d - rest) * k
      fx[a] += (dx / d) * f
      fz[a] += (dz / d) * f
      fx[b] -= (dx / d) * f
      fz[b] -= (dz / d) * f
    }
    for (const [a, b] of repulsors) {
      const dx = xs[b] - xs[a]
      const dz = zs[b] - zs[a]
      const d = Math.sqrt(dx * dx + dz * dz) || 0.01
      if (d > 10) continue
      const f = (10 - d) * 0.06
      fx[a] -= (dx / d) * f
      fz[a] -= (dz / d) * f
      fx[b] += (dx / d) * f
      fz[b] += (dz / d) * f
    }

    const step = 0.55 * alpha + 0.05
    for (let i = 0; i < n; i++) {
      fx[i] -= xs[i] * 0.012
      fz[i] -= zs[i] * 0.012
      const m = Math.sqrt(fx[i] * fx[i] + fz[i] * fz[i])
      const scale = m > step ? step / m : 1
      xs[i] += fx[i] * scale
      zs[i] += fz[i] * scale
    }
  }

  cache.clear()
  guests.forEach((g, i) => {
    cache.set(g.id, { x: xs[i], z: zs[i] })
    // Height gives the sky depth: each household floats at its own level.
    const level = hash(g.householdId ?? g.id) - 0.5
    const y = level * 2.6 + (hash(`${g.id}y`) - 0.5) * 0.5
    result.set(g.id, { x: xs[i], y, z: zs[i] })
  })
  return result
}
