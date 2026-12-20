import { motion } from 'motion/react'
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from 'react'

import { GuestPortrait } from '../portraits/GuestPortrait'
import { backdropFor } from '../portraits/traits'
import { RSVP_LABELS, type Guest, type GuestId, type GuestUniverseData, type Household, type HouseholdId } from '../state/guests/model'
import type { NodeState, UniverseView } from '../universe/types'

/**
 * The Gallery view of the Guest Universe: people first.
 *
 * Households appear as composed portrait collections joined by a fine
 * ribbon; independent guests stand on their own. Relationship threads are
 * drawn behind the portraits, and only for the current selection.
 */

export type GalleryState = NodeState | 'member'

interface GuestGalleryProps {
  readonly data: GuestUniverseData
  /** Focus states per guest (from the shared view model). */
  readonly view: UniverseView
  /** Guests matching search and filters (null = no filter). Others are hidden. */
  readonly matches: ReadonlySet<GuestId> | null
  readonly selectedHouseholdId: HouseholdId | null
  readonly collapsed: ReadonlySet<HouseholdId>
  readonly reducedMotion: boolean
  readonly onToggleHousehold: (id: HouseholdId) => void
  readonly onSelectHousehold: (id: HouseholdId) => void
  readonly onActivate: (id: GuestId) => void
  readonly onBackground: () => void
}

type Item =
  | { readonly kind: 'household'; readonly household: Household; readonly members: readonly Guest[] }
  | { readonly kind: 'single'; readonly guest: Guest }

interface Thread {
  readonly id: string
  readonly kind: 'prefer' | 'mutual' | 'apart' | 'household' | 'preview'
  readonly from: GuestId
  readonly to: GuestId
}

interface DrawnThread extends Thread {
  readonly d: string
  readonly end: { x: number; y: number }
}

function hash(value: string): number {
  let h = 2166136261
  for (let i = 0; i < value.length; i++) {
    h ^= value.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return h >>> 0
}

/** Households and singles interleaved, so the gallery reads as a composed room, not a table. */
function composeItems(data: GuestUniverseData, matches: ReadonlySet<GuestId> | null): Item[] {
  const visible = (g: Guest) => !matches || matches.has(g.id)
  const households = data.households
    .map((h) => ({ kind: 'household' as const, household: h, members: data.guests.filter((g) => g.householdId === h.id && visible(g)) }))
    .filter((h) => h.members.length > 0)
  const singles = data.guests.filter((g) => !g.householdId && visible(g)).map((g) => ({ kind: 'single' as const, guest: g }))
  const items: Item[] = []
  let s = 0
  households.forEach((h, i) => {
    items.push(h)
    const take = i % 2 === 0 ? 1 : 2
    for (let k = 0; k < take && s < singles.length; k++) items.push(singles[s++])
  })
  while (s < singles.length) items.push(singles[s++])
  return items
}

/** Focus states and the threads to draw, for a selected guest or household. */
function computeFocus(data: GuestUniverseData, view: UniverseView, selectedHouseholdId: HouseholdId | null) {
  const nodeStates = new Map(view.nodes.map((n) => [n.id, n.state]))
  const selectedGuest = view.nodes.find((n) => n.state === 'selected')?.id ?? null

  // Household focus: members lit, their outside relationships traced.
  const householdStates = new Map<GuestId, GalleryState>()
  const threads: Thread[] = []
  if (selectedHouseholdId) {
    const members = new Set(data.guests.filter((g) => g.householdId === selectedHouseholdId).map((g) => g.id))
    for (const id of members) householdStates.set(id, 'member')
    for (const c of data.companions) {
      const inFrom = members.has(c.guestId)
      const inTo = members.has(c.companionId)
      if (inFrom === inTo) continue
      householdStates.set(inFrom ? c.companionId : c.guestId, 'prefer')
      threads.push({ id: c.id, kind: 'prefer', from: c.guestId, to: c.companionId })
    }
    for (const k of data.keepApart) {
      const inA = members.has(k.a)
      const inB = members.has(k.b)
      if (inA === inB) continue
      householdStates.set(inA ? k.b : k.a, 'apart')
      threads.push({ id: k.id, kind: 'apart', from: k.a, to: k.b })
    }
  } else if (selectedGuest) {
    for (const l of view.links) {
      if (l.state !== 'active') continue
      const kind = l.kind.startsWith('preview') ? 'preview' : l.kind === 'apart' ? 'apart' : l.kind === 'mutual' ? 'mutual' : 'prefer'
      threads.push({ id: l.id, kind, from: l.from, to: l.to })
    }
    const sel = data.guests.find((g) => g.id === selectedGuest)
    if (sel?.householdId)
      for (const g of data.guests)
        if (g.householdId === sel.householdId && g.id !== sel.id)
          threads.push({ id: `hh-${g.id}`, kind: 'household', from: sel.id, to: g.id })
  }

  return { nodeStates, selectedGuest, householdStates, threads }
}

const LIFTS = [0, 26, -10, 14, -22, 6, 30, -4]

export const GuestGallery = memo(function GuestGallery({
  data,
  view,
  matches,
  selectedHouseholdId,
  collapsed,
  reducedMotion,
  onToggleHousehold,
  onSelectHousehold,
  onActivate,
  onBackground,
}: GuestGalleryProps) {
  const root = useRef<HTMLDivElement>(null)
  const [drawn, setDrawn] = useState<readonly DrawnThread[]>([])

  const { nodeStates, selectedGuest, householdStates, threads } = useMemo(
    () => computeFocus(data, view, selectedHouseholdId),
    [data, view, selectedHouseholdId],
  )

  const stateOf = (id: GuestId): GalleryState => {
    if (selectedHouseholdId) return householdStates.get(id) ?? 'dim'
    return nodeStates.get(id) ?? 'idle'
  }

  // Measure portrait centres and draw threads between them.
  const measure = useCallback(() => {
    const el = root.current
    if (!el) return
    const box = el.getBoundingClientRect()
    const centre = (id: GuestId) => {
      const frame = el.querySelector<HTMLElement>(`[data-portrait="${CSS.escape(id)}"]`)
      if (!frame) return null
      const r = frame.getBoundingClientRect()
      return { x: r.left - box.left + r.width / 2, y: r.top - box.top + r.height * 0.42 }
    }
    const next: DrawnThread[] = []
    for (const t of threads) {
      const a = centre(t.from)
      const b = centre(t.to)
      if (!a || !b) continue
      const dist = Math.hypot(b.x - a.x, b.y - a.y)
      const bend = t.kind === 'apart' ? 0.22 : -0.22
      const cx = (a.x + b.x) / 2
      const cy = (a.y + b.y) / 2 + dist * bend
      next.push({ ...t, d: `M${a.x.toFixed(1)} ${a.y.toFixed(1)} Q${cx.toFixed(1)} ${cy.toFixed(1)} ${b.x.toFixed(1)} ${b.y.toFixed(1)}`, end: b })
    }
    setDrawn(next)
  }, [threads])

  // Re-measure while layout animations settle, and whenever the gallery resizes.
  useLayoutEffect(() => {
    measure()
    let frame = 0
    const start = performance.now()
    const tick = () => {
      measure()
      if (performance.now() - start < 900) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [measure, collapsed, matches, data])

  useEffect(() => {
    const el = root.current
    if (!el) return
    const ro = new ResizeObserver(() => measure())
    ro.observe(el)
    return () => ro.disconnect()
  }, [measure])

  // Opening the profile column reflows the gallery; keep the chosen person in view.
  const focusKey = selectedGuest ?? selectedHouseholdId
  useEffect(() => {
    const el = root.current
    if (!el || !focusKey) return
    const t = window.setTimeout(
      () => {
        const target =
          el.querySelector<HTMLElement>(`[data-portrait="${CSS.escape(focusKey)}"]`) ??
          el.querySelector<HTMLElement>(`[data-household="${CSS.escape(focusKey)}"]`)
        if (!target) return
        const r = target.getBoundingClientRect()
        const sheet = window.matchMedia('(max-width: 900px)').matches
        const bottom = sheet ? window.innerHeight * 0.45 : window.innerHeight
        if (r.top < 72 || r.bottom > bottom)
          window.scrollBy({ top: r.top + r.height / 2 - (sheet ? bottom * 0.55 : window.innerHeight / 2), behavior: reducedMotion ? 'auto' : 'smooth' })
      },
      reducedMotion ? 0 : 560,
    )
    return () => window.clearTimeout(t)
  }, [focusKey, reducedMotion])

  // Subtle parallax on the ambient light only; portraits stay still and legible.
  const onPointerMove = (e: ReactPointerEvent) => {
    if (reducedMotion || !root.current) return
    const r = root.current.getBoundingClientRect()
    root.current.style.setProperty('--px', ((e.clientX - r.left) / r.width - 0.5).toFixed(3))
    root.current.style.setProperty('--py', ((e.clientY - r.top) / r.height - 0.5).toFixed(3))
  }

  const items = composeItems(data, matches)
  const focus = selectedGuest || selectedHouseholdId ? 'focus' : undefined
  // Entrance order follows reading order through the composition.
  const orderOf = new Map(
    items.flatMap((item) => (item.kind === 'single' ? [item.guest.id] : item.members.map((m) => m.id))).map((id, i) => [id, i]),
  )

  return (
    <div
      ref={root}
      className="gallery"
      data-focus={focus}
      onPointerMove={onPointerMove}
      onClick={(e) => {
        if (e.target === e.currentTarget || (e.target as HTMLElement).classList.contains('gallery__flow')) onBackground()
      }}
    >
      <div className="gallery__ambient" aria-hidden="true">
        {data.households.slice(0, 4).map((h, i) => (
          <span key={h.id} style={{ '--hue': backdropFor(h.id), '--i': i } as CSSProperties} />
        ))}
      </div>

      <svg className="gallery__threads" aria-hidden="true">
        {drawn.map((t) => (
          <g key={`${t.id}-${selectedGuest ?? selectedHouseholdId}`} className="thread" data-kind={t.kind}>
            <path d={t.d} pathLength={1} />
            <circle cx={t.end.x} cy={t.end.y} r={3} />
          </g>
        ))}
      </svg>

      <ul className="gallery__flow">
        {items.map((item, i) => {
          const lift = LIFTS[i % LIFTS.length]
          if (item.kind === 'single') {
            const size = ['md', 'lg', 'md', 'sm'][hash(item.guest.id) % 4]
            return (
              <motion.li
                layout={!reducedMotion}
                key={item.guest.id}
                className="gallery__item gallery__item--single"
                style={{ '--lift': `${lift}px` } as CSSProperties}
              >
                <PortraitCard
                  guest={item.guest}
                  household={null}
                  state={stateOf(item.guest.id)}
                  size={size}
                  order={orderOf.get(item.guest.id) ?? 0}
                  reveal={!reducedMotion}
                  onActivate={onActivate}
                />
              </motion.li>
            )
          }
          const { household, members } = item
          const isCollapsed = collapsed.has(household.id)
          const selected = selectedHouseholdId === household.id
          const anyLit = members.some((m) => {
            const s = stateOf(m.id)
            return s !== 'dim' && s !== 'invalid'
          })
          return (
            <motion.li
              layout={!reducedMotion}
              key={household.id}
              className="gallery__item collection"
              data-household={household.id}
              data-collapsed={isCollapsed || undefined}
              data-selected={selected || undefined}
              data-dim={focus && !anyLit ? true : undefined}
              style={{ '--lift': `${lift}px`, '--hue': backdropFor(household.id) } as CSSProperties}
            >
              <div className="collection__portraits">
                {members.map((m, k) => (
                  <motion.div
                    layout={!reducedMotion}
                    key={m.id}
                    className="collection__member"
                    style={{ '--k': k, '--n': members.length } as CSSProperties}
                  >
                    <PortraitCard
                      guest={m}
                      household={household}
                      state={stateOf(m.id)}
                      size={isCollapsed ? 'xs' : 'md'}
                      order={orderOf.get(m.id) ?? 0}
                      hideName={isCollapsed}
                      reveal={!reducedMotion}
                      onActivate={onActivate}
                    />
                  </motion.div>
                ))}
              </div>
              <svg className="collection__ribbon" viewBox="0 0 100 12" preserveAspectRatio="none" aria-hidden="true">
                <path d="M1 2 Q50 13 99 2" />
              </svg>
              <div className="collection__caption">
                <button
                  type="button"
                  className="collection__name"
                  aria-pressed={selected}
                  onClick={() => onSelectHousehold(household.id)}
                >
                  {household.name}
                </button>
                <span className="collection__meta">
                  {members.length} {members.length === 1 ? 'guest' : 'guests'}
                  {household.seatTogether && <em> · seated together</em>}
                </span>
                <button
                  type="button"
                  className="collection__toggle"
                  aria-expanded={!isCollapsed}
                  onClick={() => onToggleHousehold(household.id)}
                >
                  {isCollapsed ? 'Spread out' : 'Gather'}
                  <span className="visually-hidden"> the {household.name}</span>
                </button>
              </div>
            </motion.li>
          )
        })}
      </ul>
    </div>
  )
})

interface PortraitCardProps {
  readonly guest: Guest
  readonly household: Household | null
  readonly state: GalleryState
  readonly size: string
  readonly order: number
  readonly hideName?: boolean
  /** Play the entrance reveal (off under reduced motion). */
  readonly reveal: boolean
  readonly onActivate: (id: GuestId) => void
}

const STATE_WORDS: Partial<Record<GalleryState, string>> = {
  selected: 'selected',
  prefer: 'connected by a seating wish',
  apart: 'kept apart',
  household: 'same household',
  member: 'in the selected household',
  target: 'chosen for the new connection',
  invalid: 'cannot be connected',
}

const PortraitCard = memo(function PortraitCard({ guest, household, state, size, order, hideName, reveal, onActivate }: PortraitCardProps) {
  const needs = [guest.requiresAccessibleSeating ? 'Accessible seating' : null, ...guest.dietary].filter(Boolean)
  const label = [guest.fullName, RSVP_LABELS[guest.rsvp], household?.name, STATE_WORDS[state]].filter(Boolean).join(', ')
  return (
    <button
      type="button"
      className="portrait"
      data-size={size}
      data-state={state}
      data-rsvp={guest.rsvp}
      aria-pressed={state === 'selected'}
      aria-disabled={state === 'invalid' ? true : undefined}
      aria-label={label}
      onClick={(e) => {
        e.stopPropagation()
        onActivate(guest.id)
      }}
    >
      <motion.span
        className="portrait__mount"
        initial={reveal ? { opacity: 0, y: 18, clipPath: 'inset(100% 0% 0% 0% round 999px 999px 10px 10px)' } : false}
        animate={{ opacity: 1, y: 0, clipPath: 'inset(0% 0% 0% 0% round 999px 999px 10px 10px)', transitionEnd: { clipPath: 'none' } }}
        transition={{ duration: 0.9, delay: 0.15 + Math.min(order, 24) * 0.045, ease: [0.22, 1, 0.36, 1] }}
      >
        <span className="portrait__frame" data-portrait={guest.id}>
          <GuestPortrait guestId={guest.id} backdrop={backdropFor(household?.id ?? guest.id)} className="portrait__art" />
          <span className="portrait__reveal" aria-hidden="true">
            <span>{RSVP_LABELS[guest.rsvp]}</span>
            {needs.length > 0 && <span>{needs.join(' · ')}</span>}
          </span>
        </span>
      </motion.span>
      {!hideName && (
        <span className="portrait__caption" aria-hidden="true">
          <span className="portrait__name">{guest.fullName}</span>
          <span className="portrait__rsvp">{RSVP_LABELS[guest.rsvp]}</span>
        </span>
      )}
    </button>
  )
})
