import { AnimatePresence, MotionConfig, motion } from 'motion/react'
import {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type Dispatch,
  type SetStateAction,
} from 'react'

import { BulkAddDialog } from '../components/guests/BulkAddDialog'
import { CsvImportDialog } from '../components/guests/CsvImportDialog'
import { GuestComposer } from '../components/guests/GuestComposer'
import { GuestPreview } from '../components/guests/GuestPreview'
import { GuestProfile } from '../components/guests/GuestProfile'
import { HouseholdPanel } from '../components/guests/HouseholdPanel'
import { Ledger } from '../components/guests/Ledger'
import { JourneyNav } from '../components/journey/JourneyNav'
import { Roster } from '../components/guests/Roster'
import { SceneBoundary } from '../components/ui/SceneBoundary'
import { demoGuestUniverse } from '../data/demoGuests'
import { GuestGallery } from '../gallery/GuestGallery'
import { usePrefersReducedMotion } from '../hooks/usePrefersReducedMotion'
import { supportsWebGL } from '../lib/webgl'
import { GuestPortrait } from '../portraits/GuestPortrait'
import { backdropFor } from '../portraits/traits'
import { eventTypeLabel, formatDraftDate, parseGuestCount, type EventDraft } from '../state/eventDraft'
import { NO_FILTERS, filtersActive, matchGuests, type GuestFilters, type NeedFilter, type RelationFilter } from '../state/guests/filters'
import { RSVP_LABELS, RSVP_STATUSES, type Guest, type GuestId, type GuestUniverseData, type HouseholdId, type Rsvp } from '../state/guests/model'
import { universeCounts, type GuestAction } from '../state/guests/reducer'
import { relationshipError } from '../state/guests/rules'
import { ChartUniverse } from '../universe/ChartUniverse'
import { computeLayout } from '../universe/layout'
import type { Position2 } from '../universe/types'
import { buildView, type ConnectDraft } from '../universe/view'
import '../components/guests/guests.css'
import '../gallery/gallery.css'
import '../universe/universe.css'
import './GuestUniverse.css'

const SpatialUniverse = lazy(() => import('../universe/SpatialUniverse'))

type DialogKind = { readonly kind: 'add' } | { readonly kind: 'edit'; readonly id: GuestId } | { readonly kind: 'bulk' } | { readonly kind: 'csv' }
type ViewMode = 'gallery' | 'spatial' | 'chart'

const WIDE = '(min-width: 901px)'
function subscribeWide(onChange: () => void) {
  const mql = window.matchMedia(WIDE)
  mql.addEventListener('change', onChange)
  return () => mql.removeEventListener('change', onChange)
}

const EASE = [0.22, 1, 0.36, 1] as const

interface GuestUniverseProps {
  readonly draft: EventDraft
  readonly data: GuestUniverseData
  readonly dispatch: Dispatch<GuestAction>
  readonly positions: Readonly<Record<GuestId, Position2>>
  readonly onPositionsChange: Dispatch<SetStateAction<Readonly<Record<GuestId, Position2>>>>
  readonly onEditEvent: () => void
  readonly onContinue: () => void
  readonly journey: Pick<Parameters<typeof JourneyNav>[0], 'current' | 'status' | 'onNavigate'>
}

/**
 * Page 3 — The Guest Universe.
 *
 * A living gallery of the people who are coming: households as composed
 * portrait collections, relationships traced only for the person or family
 * in focus. The spatial constellation and the chart remain as secondary
 * views. All data stays in memory for this session.
 */
export function GuestUniverse({ draft, data, dispatch, positions, onPositionsChange, onEditEvent, onContinue, journey }: GuestUniverseProps) {
  const reducedMotion = usePrefersReducedMotion()
  const wide = useSyncExternalStore(subscribeWide, () => window.matchMedia(WIDE).matches, () => true)
  const webgl = useMemo(() => supportsWebGL(), [])
  const [mode, setMode] = useState<ViewMode>('gallery')
  const [glFailed, setGlFailed] = useState(false)
  const [selectedRaw, setSelected] = useState<GuestId | null>(null)
  const [householdRaw, setHousehold] = useState<HouseholdId | null>(null)
  const [hoveredId, setHovered] = useState<GuestId | null>(null)
  const [connectRaw, setConnect] = useState<ConnectDraft | null>(null)
  const [filters, setFilters] = useState<GuestFilters>(NO_FILTERS)
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [collapsed, setCollapsed] = useState<ReadonlySet<HouseholdId>>(() => new Set())
  const [dialog, setDialog] = useState<DialogKind | null>(null)
  const [showAllLabels, setShowAllLabels] = useState(() => window.matchMedia(WIDE).matches)
  const [frameToken, setFrameToken] = useState(0)
  const [toast, setToast] = useState<{ id: number; text: string } | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)

  // Guests and households may have been removed; never hold a stale selection.
  const selectedId = selectedRaw && data.guests.some((g) => g.id === selectedRaw) ? selectedRaw : null
  const householdId = !selectedId && householdRaw && data.households.some((h) => h.id === householdRaw) ? householdRaw : null
  const connect = selectedId ? connectRaw : null
  const canSpatial = webgl && !glFailed
  const view3d = mode === 'spatial' && canSpatial

  useEffect(() => {
    heading.current?.focus({ preventScroll: true })
    window.scrollTo({ top: 0 })
  }, [])

  const announce = useCallback((text: string) => setToast({ id: Date.now(), text }), [])
  useEffect(() => {
    if (!toast) return
    const t = window.setTimeout(() => setToast(null), 4200)
    return () => window.clearTimeout(t)
  }, [toast])

  const select = useCallback((id: GuestId | null) => {
    setSelected(id)
    setHousehold(null)
    setConnect(null)
  }, [])
  const selectHousehold = useCallback((id: HouseholdId | null) => {
    setSelected(null)
    setConnect(null)
    setHousehold((cur) => (cur === id ? null : id))
  }, [])

  // Escape steps back: cancel connecting, then deselect. Dialogs handle their own.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || dialog || e.defaultPrevented) return
      if (connect) setConnect(null)
      else if (selectedId) setSelected(null)
      else if (householdId) setHousehold(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [connect, dialog, householdId, selectedId])

  const matches = useMemo(() => matchGuests(data, filters), [data, filters])
  const householdMembers = useMemo(
    () => (householdId ? new Set(data.guests.filter((g) => g.householdId === householdId).map((g) => g.id)) : null),
    [data, householdId],
  )
  const layout = useMemo(() => computeLayout(data), [data])
  const view = useMemo(
    () => buildView(data, layout, positions, { selectedId, connect, matches }),
    [data, layout, positions, selectedId, connect, matches],
  )
  // The spatial and chart views express household focus by highlighting its members.
  const spatialView = useMemo(
    () => (householdMembers ? buildView(data, layout, positions, { selectedId: null, connect: null, matches: householdMembers }) : view),
    [data, householdMembers, layout, positions, view],
  )
  const counts = useMemo(() => universeCounts(data), [data])
  const expected = parseGuestCount(draft.fields.guestCount)
  const hasDemo = data.guests.some((g) => g.origin === 'demo')
  const selectedGuest = data.guests.find((g) => g.id === selectedId)

  const activate = useCallback(
    (id: GuestId) => {
      if (connect && selectedId) {
        if (id === selectedId) return
        const reason = relationshipError(data, connect.kind, selectedId, id, { mutual: connect.mutual })
        if (reason) {
          announce(reason)
          return
        }
        setConnect({ ...connect, targetId: connect.targetId === id ? null : id })
        return
      }
      select(id)
    },
    [announce, connect, data, select, selectedId],
  )
  const onBackground = useCallback(() => {
    if (connect) return
    setSelected(null)
    setHousehold(null)
  }, [connect])
  const onMove = useCallback(
    (moved: Readonly<Record<string, Position2>>) => onPositionsChange((prev) => ({ ...prev, ...moved })),
    [onPositionsChange],
  )
  const toggleHousehold = useCallback((id: HouseholdId) => {
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])
  const renderPreview = useCallback((id: string) => <GuestPreview data={data} id={id} />, [data])
  const connectReason = useMemo(
    () =>
      connect && selectedId
        ? (id: GuestId) => relationshipError(data, connect.kind, selectedId, id, { mutual: connect.mutual })
        : null,
    [connect, data, selectedId],
  )

  const loadDemo = () => {
    dispatch({ type: 'load', data: demoGuestUniverse() })
    onPositionsChange({})
    select(null)
    setCollapsed(new Set())
    setFrameToken((t) => t + 1)
    announce('Demonstration guests loaded. They and their illustrated portraits are fictional, not real attendees.')
  }
  const removeDemo = () => {
    dispatch({ type: 'remove-origin', origin: 'demo' })
    select(null)
    setFrameToken((t) => t + 1)
    announce('Demonstration guests removed.')
  }

  const rendererProps = {
    view: spatialView,
    focusId: selectedId,
    hoveredId,
    reducedMotion,
    showAllLabels,
    frameToken,
    onHover: setHovered,
    onActivate: activate,
    onBackground,
    onMove,
    renderPreview,
    insetLeft: 0,
    insetRight: 0,
  }

  const f = draft.fields
  const eventLine = [f.name.trim() || 'Your event', eventTypeLabel(f.eventType), formatDraftDate(f.date, f.startTime) || null]
    .filter(Boolean)
    .join(' · ')
  const empty = data.guests.length === 0
  const panelOpen = Boolean(selectedId || householdId)
  const chart = <ChartUniverse {...rendererProps} />
  const sheet = !wide

  return (
    <MotionConfig reducedMotion="user">
      <main className="gu" data-mode={mode} data-panel={panelOpen || undefined} data-empty={empty || undefined}>
        {/* ---------------- Top bar ---------------- */}
        <header className="gu__bar">
          <div className="gu__brandline">
            <span className="gu__brand">Baithak</span>
            <button type="button" className="gu__back" onClick={onEditEvent}>
              ← Event details
            </button>
          </div>
          <JourneyNav {...journey} className="gu__journey" />
          <div className="gu__bar-end">
            <span className="gu__local">Local draft · not saved</span>
            <button type="button" className="primebutton gu__next" onClick={onContinue}>
              Venue →
            </button>
          </div>
        </header>

        {/* ---------------- Editorial introduction ---------------- */}
        <section className="gu__intro" aria-labelledby="gu-title">
          <div className="gu__intro-text">
            <p className="gu__eyebrow">{eventLine}</p>
            <h1 id="gu-title" className="gu__heading" ref={heading} tabIndex={-1}>
              The guest universe
            </h1>
            <p className="gu__lede">
              The people you are gathering — families side by side, companions within reach. Choose anyone to see who
              they hope to sit with, and who should be kept apart.
            </p>
          </div>
          {!empty && <Ledger counts={counts} expected={expected} />}
        </section>

        {hasDemo && (
          <p className="gu__demo">
            <span className="gu__demo-tag">Demonstration</span>
            <span>Fictional guests with illustrated portraits — not real attendees or photographs.</span>
            <button type="button" className="textbutton" onClick={removeDemo}>
              Remove demonstration guests
            </button>
          </p>
        )}

        {/* ---------------- Toolbar ---------------- */}
        {!empty && (
          <div className="gu__toolbar">
            <div className="gu__find" role="search">
              <label className="visually-hidden" htmlFor="gu-search">
                Search guests
              </label>
              <input
                id="gu-search"
                className="gu__search"
                type="search"
                placeholder="Search names, households, needs"
                value={filters.query}
                onChange={(e) => setFilters({ ...filters, query: e.target.value })}
              />
              <button
                type="button"
                className="gu__filter-toggle"
                aria-expanded={filtersOpen}
                aria-controls="gu-filters"
                onClick={() => setFiltersOpen((v) => !v)}
              >
                Filters
                {filtersActive({ ...filters, query: '' }) && <span className="gu__filter-dot" aria-label="(active)" />}
              </button>
              <p className="gu__result" aria-live="polite">
                {matches ? `${matches.size} of ${data.guests.length} shown` : `${data.guests.length} ${data.guests.length === 1 ? 'guest' : 'guests'}`}
                {filtersActive(filters) && (
                  <button type="button" className="textbutton" onClick={() => setFilters(NO_FILTERS)}>
                    Clear
                  </button>
                )}
              </p>
            </div>
            <div className="gu__toggle" role="group" aria-label="View">
              <button type="button" aria-pressed={mode === 'gallery'} onClick={() => setMode('gallery')}>
                Gallery
              </button>
              {canSpatial && (
                <button type="button" aria-pressed={mode === 'spatial'} onClick={() => setMode('spatial')}>
                  Spatial
                </button>
              )}
              <button type="button" aria-pressed={mode === 'chart'} onClick={() => setMode('chart')}>
                Chart
              </button>
            </div>
            <div className="gu__actions">
              <button type="button" className="primebutton" onClick={() => setDialog({ kind: 'add' })}>
                Add a guest
              </button>
              <button type="button" className="ghostbutton" onClick={() => setDialog({ kind: 'bulk' })}>
                Add several
              </button>
              <button type="button" className="ghostbutton" onClick={() => setDialog({ kind: 'csv' })}>
                Import CSV or Excel
              </button>
            </div>
            <AnimatePresence initial={false}>
              {filtersOpen && (
                <motion.div
                  id="gu-filters"
                  className="gu__selects"
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: 'auto' }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.3, ease: EASE }}
                >
                  <label>
                    <span className="gu__select-label">RSVP</span>
                    <select value={filters.rsvp} onChange={(e) => setFilters({ ...filters, rsvp: e.target.value as Rsvp | 'all' })}>
                      <option value="all">Any RSVP</option>
                      {RSVP_STATUSES.map((s) => (
                        <option key={s} value={s}>
                          {RSVP_LABELS[s]}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    <span className="gu__select-label">Needs</span>
                    <select value={filters.need} onChange={(e) => setFilters({ ...filters, need: e.target.value as NeedFilter })}>
                      <option value="any">Any needs</option>
                      <option value="accessible">Accessibility</option>
                      <option value="dietary">Dietary</option>
                    </select>
                  </label>
                  <label>
                    <span className="gu__select-label">Connections</span>
                    <select
                      value={filters.relation}
                      onChange={(e) => setFilters({ ...filters, relation: e.target.value as RelationFilter })}
                    >
                      <option value="any">Any connection</option>
                      <option value="household">In a household</option>
                      <option value="prefer">Has companions</option>
                      <option value="apart">Kept apart</option>
                      <option value="unconnected">Unconnected</option>
                    </select>
                  </label>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        )}

        {/* ---------------- Body ---------------- */}
        <div className="gu__body">
          <div className="gu__canvas">
            {empty && (
              <motion.section
                className="gu__empty"
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 1, delay: 0.3, ease: EASE }}
                aria-labelledby="gu-empty-title"
              >
                <div className="gu__empty-frames" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </div>
                <h2 id="gu-empty-title" className="gu__empty-title">
                  The gallery is waiting for its people.
                </h2>
                <p className="gu__empty-text">
                  Every guest takes a place here. Families gather into collections, companions are drawn together, and
                  the people who should be kept apart are marked — only when you ask to see them.
                </p>
                <div className="gu__empty-actions">
                  <button type="button" className="primebutton" onClick={() => setDialog({ kind: 'add' })}>
                    Add your first guest
                  </button>
                  <button type="button" className="ghostbutton" onClick={() => setDialog({ kind: 'bulk' })}>
                    Add several
                  </button>
                  <button type="button" className="ghostbutton" onClick={() => setDialog({ kind: 'csv' })}>
                    Import a CSV or Excel list
                  </button>
                  <button type="button" className="textbutton" onClick={loadDemo}>
                    Explore with demonstration guests
                  </button>
                </div>
              </motion.section>
            )}

            {!empty && mode === 'gallery' && (
              <>
                {matches && matches.size === 0 ? (
                  <p className="gu__nomatch">
                    No guests match these filters.{' '}
                    <button type="button" className="textbutton" onClick={() => setFilters(NO_FILTERS)}>
                      Clear filters
                    </button>
                  </p>
                ) : (
                  <GuestGallery
                    data={data}
                    view={view}
                    matches={matches}
                    selectedHouseholdId={householdId}
                    collapsed={collapsed}
                    reducedMotion={reducedMotion}
                    onToggleHousehold={toggleHousehold}
                    onSelectHousehold={selectHousehold}
                    onActivate={activate}
                    onBackground={onBackground}
                  />
                )}
                <ul className="gu__legend" aria-label="Legend">
                  <li data-key="household">Household</li>
                  <li data-key="prefer">Would like to sit together</li>
                  <li data-key="apart">Keep apart</li>
                  <li data-key="declined">Declined</li>
                  <li className="gu__legend-note">Lines appear when you choose a guest or a household</li>
                </ul>
                <p className="gu__continue">
                  Everyone gathered? Next, set the room.
                  <button type="button" className="primebutton" onClick={onContinue}>
                    Design the venue →
                  </button>
                </p>
              </>
            )}

            {!empty && mode !== 'gallery' && (
              <div className="gu__spatial">
                <div className="gu__stage" aria-hidden="true">
                  {view3d ? (
                    <SceneBoundary fallback={chart} onError={() => setGlFailed(true)}>
                      <Suspense fallback={null}>
                        <SpatialUniverse {...rendererProps} />
                      </Suspense>
                    </SceneBoundary>
                  ) : (
                    chart
                  )}
                </div>
                <p className="visually-hidden">
                  A map of {counts.guests} {counts.guests === 1 ? 'guest' : 'guests'} in {counts.households}{' '}
                  {counts.households === 1 ? 'household' : 'households'}. Use the guest list to explore it with the keyboard.
                </p>
                <aside className="gu__roster" aria-label="Guest list">
                  <Roster
                    data={data}
                    matches={matches}
                    selectedId={selectedId}
                    connectReason={connectReason}
                    targetId={connect?.targetId ?? null}
                    onChoose={activate}
                    onHover={setHovered}
                  />
                </aside>
                <div className="gu__view">
                  {!canSpatial && <span className="gu__note">3D unavailable — showing the chart</span>}
                  <button type="button" className="textbutton" aria-pressed={showAllLabels} onClick={() => setShowAllLabels((v) => !v)}>
                    {showAllLabels ? 'Hide names' : 'Show names'}
                  </button>
                  <button
                    type="button"
                    className="textbutton"
                    onClick={() => {
                      onPositionsChange({})
                      select(null)
                      setFrameToken((t) => t + 1)
                    }}
                  >
                    Reset view
                  </button>
                  <ul className="gu__legend gu__legend--map" aria-label="Legend">
                    <li data-key="confirmed">Confirmed</li>
                    <li data-key="invited">Invited</li>
                    <li data-key="declined">Declined</li>
                    <li data-key="halo">Household</li>
                    <li data-key="prefer">Prefers together</li>
                    <li data-key="apart">Keep apart</li>
                  </ul>
                  {view3d && wide && <p className="gu__hint">Drag to orbit · scroll to zoom · drag a guest or a household halo to move it</p>}
                </div>
              </div>
            )}
          </div>

          {/* ---------------- Selected guest or household ---------------- */}
          <AnimatePresence mode="wait">
            {selectedId && selectedGuest && (
              <motion.aside
                key={`guest-${selectedId}`}
                className="gu__profile"
                aria-label="Selected guest"
                initial={sheet ? { opacity: 0, y: 48 } : { opacity: 0, x: 28 }}
                animate={{ opacity: 1, x: 0, y: 0 }}
                exit={reducedMotion ? { opacity: 0, transition: { duration: 0 } } : sheet ? { opacity: 0, y: 48, transition: { duration: 0.2 } } : { opacity: 0, x: 16, transition: { duration: 0.18 } }}
                transition={reducedMotion ? { duration: 0 } : { duration: 0.5, ease: EASE }}
              >
                <GuestProfile
                  data={data}
                  dispatch={dispatch}
                  guestId={selectedId}
                  connect={connect}
                  onConnectChange={setConnect}
                  onEdit={() => setDialog({ kind: 'edit', id: selectedId })}
                  onClose={() => select(null)}
                  onSelect={select}
                  onAnnounce={announce}
                  media={<ProfilePortrait guest={selectedGuest} reducedMotion={reducedMotion} />}
                />
              </motion.aside>
            )}
            {householdId && (
              <motion.aside
                key={`household-${householdId}`}
                className="gu__profile"
                aria-label="Selected household"
                initial={sheet ? { opacity: 0, y: 48 } : { opacity: 0, x: 28 }}
                animate={{ opacity: 1, x: 0, y: 0 }}
                exit={reducedMotion ? { opacity: 0, transition: { duration: 0 } } : sheet ? { opacity: 0, y: 48, transition: { duration: 0.2 } } : { opacity: 0, x: 16, transition: { duration: 0.18 } }}
                transition={reducedMotion ? { duration: 0 } : { duration: 0.5, ease: EASE }}
              >
                <HouseholdPanel
                  data={data}
                  dispatch={dispatch}
                  householdId={householdId}
                  onSelectGuest={select}
                  onClose={() => setHousehold(null)}
                  onAnnounce={announce}
                />
              </motion.aside>
            )}
          </AnimatePresence>
        </div>

        {/* ---------------- Connect banner, toast ---------------- */}
        <AnimatePresence>
          {connect && selectedGuest && (
            <motion.p
              className="gu__connecting"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 8 }}
              transition={{ duration: 0.25 }}
            >
              Connecting <strong>{selectedGuest.fullName}</strong> — choose the other guest
              {mode === 'gallery' ? ' in the gallery.' : ' in the view or the list.'}
              <span className="gu__esc">Esc to cancel</span>
            </motion.p>
          )}
        </AnimatePresence>

        <AnimatePresence>
          {toast && (
            <motion.p
              key={toast.id}
              className="gu__toast"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 10 }}
              transition={{ duration: 0.3 }}
            >
              {toast.text}
            </motion.p>
          )}
        </AnimatePresence>
        <p className="visually-hidden" role="status" aria-live="polite">
          {toast?.text ?? ''}
        </p>

        {/* ---------------- Dialogs ---------------- */}
        {(dialog?.kind === 'add' || dialog?.kind === 'edit') && (
          <GuestComposer
            data={data}
            dispatch={dispatch}
            editId={dialog.kind === 'edit' ? dialog.id : undefined}
            onClose={() => setDialog(null)}
            onDone={(id, message) => {
              setDialog(null)
              select(id)
              announce(message)
            }}
          />
        )}
        {dialog?.kind === 'bulk' && (
          <BulkAddDialog
            data={data}
            dispatch={dispatch}
            onClose={() => setDialog(null)}
            onDone={(message) => {
              setDialog(null)
              setFrameToken((t) => t + 1)
              announce(message)
            }}
          />
        )}
        {dialog?.kind === 'csv' && (
          <CsvImportDialog
            data={data}
            dispatch={dispatch}
            onClose={() => setDialog(null)}
            onDone={(message) => {
              setDialog(null)
              setFrameToken((t) => t + 1)
              announce(message)
            }}
          />
        )}
      </main>
    </MotionConfig>
  )
}

/** The selected guest's portrait, revealed like a curtain rising. */
function ProfilePortrait({ guest, reducedMotion }: { readonly guest: Guest; readonly reducedMotion: boolean }) {
  return (
    <motion.figure
      className="profile-portrait"
      initial={reducedMotion ? false : { opacity: 0, scale: 1.04, clipPath: 'inset(0% 0% 100% 0% round 999px 999px 12px 12px)' }}
      animate={{ opacity: 1, scale: 1, clipPath: 'inset(0% 0% 0% 0% round 999px 999px 12px 12px)' }}
      transition={{ duration: 0.85, delay: 0.1, ease: EASE }}
    >
      <GuestPortrait guestId={guest.id} backdrop={backdropFor(guest.householdId ?? guest.id)} className="profile-portrait__art" />
      <figcaption className="profile-portrait__caption">{guest.origin === 'demo' ? 'Illustration · fictional' : 'Illustration'}</figcaption>
    </motion.figure>
  )
}
