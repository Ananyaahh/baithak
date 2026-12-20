import { AnimatePresence, MotionConfig, motion } from 'motion/react'
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type Dispatch } from 'react'

import { JourneyNav, type Stage, type StageStatus } from '../components/journey/JourneyNav'
import { OptimizePanel } from '../components/seating/OptimizePanel'
import { ReviewPanel } from '../components/seating/ReviewPanel'
import { SceneBoundary } from '../components/ui/SceneBoundary'
import { VenuePanel } from '../components/venue/VenuePanel'
import { usePrefersReducedMotion } from '../hooks/usePrefersReducedMotion'
import { supportsWebGL } from '../lib/webgl'
import { PlanView } from '../scene/venue/PlanView'
import type { CameraView, StageGuest, VenueStageProps } from '../scene/venue/VenueStage'
import { parseGuestCount, type EventDraft } from '../state/eventDraft'
import type { GuestId, GuestUniverseData } from '../state/guests/model'
import type { ServerConnection } from '../state/seating/api'
import { checkSeating, inputSignature, seatOrder, type SeatingResult } from '../state/seating/model'
import { overlappingTables, type TableId, type VenueLayout } from '../state/venue/model'
import type { VenueAction } from '../state/venue/reducer'
import '../components/guests/guests.css'
import './Workspace.css'

const VenueStage = lazy(() => import('../scene/venue/VenueStage'))

export type WorkspaceStage = 'venue' | 'optimize' | 'review'

interface WorkspaceProps {
  readonly stage: WorkspaceStage
  readonly draft: EventDraft
  readonly guests: GuestUniverseData
  readonly layout: VenueLayout
  readonly layoutDispatch: Dispatch<VenueAction>
  readonly seating: SeatingResult | null
  readonly onSeating: (r: SeatingResult | null) => void
  readonly includeInvited: boolean
  readonly onIncludeInvited: (v: boolean) => void
  readonly connection: ServerConnection | null
  readonly onConnection: (c: ServerConnection | null) => void
  readonly revision: number | null
  readonly onRevision: (r: number) => void
  readonly journeyStatus: Partial<Record<Stage, StageStatus>>
  readonly onNavigate: (s: Stage) => void
}

type ViewChoice = CameraView | 'plan'

const EMPTY: ReadonlySet<GuestId> = new Set()

/** The panel's width plus its margin on wide screens, px (kept in step with Workspace.css). */
const PANEL_INSET = 420
const WIDE = '(min-width: 901px)'
function subscribeWide(onChange: () => void) {
  const mql = window.matchMedia(WIDE)
  mql.addEventListener('change', onChange)
  return () => mql.removeEventListener('change', onChange)
}

/**
 * Pages 4–6 share one persistent venue: the room stays mounted while the
 * organizer moves between designing it, seating it and reviewing it, so a
 * table keeps its place and identity throughout. Controls float over the
 * room as a single contextual panel.
 */
export function Workspace(props: WorkspaceProps) {
  const { stage, draft, guests, layout, layoutDispatch, seating, onSeating } = props
  const reducedMotion = usePrefersReducedMotion()
  const wide = useSyncExternalStore(subscribeWide, () => window.matchMedia(WIDE).matches, () => true)
  const webgl = useMemo(() => supportsWebGL(), [])
  const [glFailed, setGlFailed] = useState(false)
  const [view, setView] = useState<ViewChoice>(webgl ? 'perspective' : 'plan')
  const [selectedTableId, setSelectedTableId] = useState<TableId | null>(null)
  // Highlights and the sheet's open state belong to the page they were made on.
  const [highlightState, setHighlightState] = useState<{ stage: WorkspaceStage; ids: ReadonlySet<GuestId> }>({
    stage,
    ids: new Set(),
  })
  const highlight = highlightState.stage === stage ? highlightState.ids : EMPTY
  const setHighlight = (ids: ReadonlySet<GuestId>) => setHighlightState({ stage, ids })
  const [token, setToken] = useState(0)
  const [panelState, setPanelState] = useState<{ stage: WorkspaceStage; open: boolean }>({ stage, open: true })
  const panelOpen = panelState.stage === stage ? panelState.open : true
  const setPanelOpen = (open: boolean) => setPanelState({ stage, open })
  const [toast, setToast] = useState<{ id: number; text: string } | null>(null)
  const panelRef = useRef<HTMLDivElement>(null)

  const selected = selectedTableId && layout.tables.some((t) => t.id === selectedTableId) ? selectedTableId : null
  const announce = useCallback((text: string) => setToast({ id: Date.now(), text }), [])
  useEffect(() => {
    if (!toast) return
    const t = window.setTimeout(() => setToast(null), 4200)
    return () => window.clearTimeout(t)
  }, [toast])

  // Each page opens on its own heading.
  useEffect(() => {
    panelRef.current?.querySelector('.ws__panel-body')?.scrollTo({ top: 0 })
    document.getElementById('workspace-title')?.focus({ preventScroll: true })
  }, [stage])

  // Keyboard: Escape deselects; R / Shift+R rotates the selected table on the venue page.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement
      if (el.closest('input, textarea, select, [contenteditable]')) return
      if (e.key === 'Escape') {
        setSelectedTableId(null)
        setHighlightState((h) => ({ ...h, ids: EMPTY }))
      }
      if (stage === 'venue' && selected && (e.key === 'r' || e.key === 'R'))
        layoutDispatch({ type: 'rotate-table', id: selected, by: (e.shiftKey ? -1 : 1) * (Math.PI / 12) })
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [layoutDispatch, selected, stage])

  const check = useMemo(
    () => (seating ? checkSeating(guests, layout, seating.assignments, seating.includeInvited) : null),
    [guests, layout, seating],
  )
  const stale = !!seating && seating.inputKey !== inputSignature(guests, layout)
  const overlaps = useMemo(() => overlappingTables(layout), [layout])
  const showSeating = stage !== 'venue' && !!seating

  const stageGuests = useMemo<StageGuest[]>(() => {
    if (!seating) return []
    const out: StageGuest[] = []
    for (const [tableId, ids] of seatOrder(guests, seating.assignments)) {
      ids.forEach((id, seat) => {
        const g = guests.guests.find((x) => x.id === id)
        if (g) out.push({ id, name: g.fullName, backdropKey: g.householdId ?? g.id, tableId, seat })
      })
    }
    return out
  }, [guests, seating])

  const conflictTables = useMemo(() => {
    if (stage === 'venue') return overlaps
    const s = new Set<TableId>()
    for (const v of check?.violations ?? []) if (v.tableId) s.add(v.tableId)
    return s
  }, [check, overlaps, stage])

  const stageProps: VenueStageProps = {
    layout,
    mode: showSeating ? 'seating' : 'edit',
    view: view === 'overhead' ? 'overhead' : 'perspective',
    selectedTableId: selected,
    conflictTableIds: conflictTables,
    guests: showSeating ? stageGuests : [],
    highlightGuests: highlight,
    seatingToken: token,
    reducedMotion,
    onSelectTable: (id) => {
      setSelectedTableId(id)
      if (id) setPanelOpen(true)
    },
    onMoveTable: stage === 'venue' ? (id, x, z) => layoutDispatch({ type: 'move-table', id, x, z }) : undefined,
    insetLeft: wide ? PANEL_INSET : 0,
    insetBottom: wide ? 0 : panelOpen ? Math.round(window.innerHeight * 0.45) : 0,
  }
  const plan = <PlanView {...stageProps} />
  const canSpatial = webgl && !glFailed
  const expected = parseGuestCount(draft.fields.guestCount)
  const attending = guests.guests.filter((g) => g.rsvp !== 'declined').length

  const setResult = (r: SeatingResult | null) => {
    onSeating(r)
    setSelectedTableId(null)
    setToken((t) => t + 1)
  }

  return (
    <MotionConfig reducedMotion="user">
      <main className="ws" data-stage={stage} data-panel={panelOpen || undefined}>
        <div className="ws__stage" aria-hidden={view !== 'plan'}>
          {view === 'plan' || !canSpatial ? (
            plan
          ) : (
            <SceneBoundary fallback={plan} onError={() => setGlFailed(true)}>
              <Suspense fallback={<div className="ws__loading">Setting the room…</div>}>
                <VenueStage {...stageProps} />
              </Suspense>
            </SceneBoundary>
          )}
        </div>
        <div className="ws__veil" aria-hidden="true" />

        <header className="ws__bar">
          <span className="gu__brand">Baithak</span>
          <JourneyNav current={stage} status={props.journeyStatus} onNavigate={props.onNavigate} className="ws__journey" />
          <div className="ws__views" role="group" aria-label="View">
            {canSpatial && (
              <>
                <button type="button" aria-label="Three-quarter view" aria-pressed={view === 'perspective'} onClick={() => setView('perspective')}>
                  <span className="ws__long">Three-quarter</span>
                  <span className="ws__short" aria-hidden="true">3D</span>
                </button>
                <button type="button" aria-label="Overhead view" aria-pressed={view === 'overhead'} onClick={() => setView('overhead')}>
                  <span className="ws__long">Overhead</span>
                  <span className="ws__short" aria-hidden="true">Top</span>
                </button>
              </>
            )}
            <button type="button" aria-pressed={view === 'plan' || !canSpatial} onClick={() => setView('plan')}>
              Plan
            </button>
          </div>
        </header>
        {!canSpatial && <p className="ws__note">3D is unavailable on this device — showing the floor plan.</p>}

        <aside className="ws__panel" ref={panelRef} aria-label="Controls">
          <button
            type="button"
            className="ws__sheet-toggle"
            aria-expanded={panelOpen}
            onClick={() => setPanelOpen(!panelOpen)}
          >
            {panelOpen ? 'Show the room' : 'Show controls'}
          </button>
          <div className="ws__panel-body">
            {stale && stage !== 'venue' && (
              <p className="ws__stale" role="status">
                Guests or tables changed after this arrangement was made. Arrange again for an up-to-date plan.
              </p>
            )}
            {stage === 'venue' && (
              <VenuePanel
                layout={layout}
                dispatch={layoutDispatch}
                selectedTableId={selected}
                onSelect={setSelectedTableId}
                overlaps={overlaps}
                expected={expected}
                attending={attending}
                onAnnounce={announce}
              />
            )}
            {stage === 'optimize' && (
              <OptimizePanel
                draft={draft}
                data={guests}
                layout={layout}
                includeInvited={props.includeInvited}
                onIncludeInvited={props.onIncludeInvited}
                seating={seating}
                onResult={setResult}
                connection={props.connection}
                onConnection={props.onConnection}
                revision={props.revision}
                onRevision={props.onRevision}
                onReplay={() => {
                  setSelectedTableId(null)
                  setToken((t) => t + 1)
                }}
                onContinue={() => props.onNavigate('review')}
                onAnnounce={announce}
              />
            )}
            {stage === 'review' &&
              (seating ? (
                <ReviewPanel
                  draft={draft}
                  data={guests}
                  layout={layout}
                  seating={seating}
                  onChange={onSeating}
                  selectedTableId={selected}
                  onSelectTable={setSelectedTableId}
                  onHighlight={(ids) => setHighlight(new Set(ids))}
                  revision={props.revision}
                  onRevision={props.onRevision}
                  onAnnounce={announce}
                />
              ) : (
                <div className="wpanel__head">
                  <p className="wpanel__eyebrow">Stage V</p>
                  <h1 className="wpanel__title" tabIndex={-1} id="workspace-title">
                    Review and publish
                  </h1>
                  <p className="wpanel__lede">There is no arrangement to review yet.</p>
                  <button type="button" className="primebutton" onClick={() => props.onNavigate('optimize')}>
                    Optimize the seating
                  </button>
                </div>
              ))}
          </div>
          <footer className="ws__foot">
            {stage === 'venue' && (
              <>
                <button type="button" className="textbutton" onClick={() => props.onNavigate('guests')}>
                  ← Guests
                </button>
                <button type="button" className="primebutton" onClick={() => props.onNavigate('optimize')}>
                  Continue to seating →
                </button>
              </>
            )}
            {stage === 'optimize' && (
              <>
                <button type="button" className="textbutton" onClick={() => props.onNavigate('venue')}>
                  ← Venue
                </button>
                <span className="gu__local">Local draft · not saved</span>
              </>
            )}
            {stage === 'review' && (
              <>
                <button type="button" className="textbutton" onClick={() => props.onNavigate('optimize')}>
                  ← Seating
                </button>
                <span className="gu__local">Local draft · not saved</span>
              </>
            )}
          </footer>
        </aside>

        {stage === 'venue' && view !== 'plan' && canSpatial && (
          <p className="ws__hint">Drag a table to move it · drag the floor to orbit · scroll to zoom · R rotates</p>
        )}

        <AnimatePresence>
          {toast && (
            <motion.p
              key={toast.id}
              className="ws__toast"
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
      </main>
    </MotionConfig>
  )
}
