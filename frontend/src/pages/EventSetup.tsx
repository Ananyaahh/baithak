import { AnimatePresence, MotionConfig, motion, type Variants } from 'motion/react'
import { useRef, useState, type Dispatch, type FormEvent, type ReactNode } from 'react'

import { ChoiceGroup } from '../components/form/ChoiceGroup'
import { TextField } from '../components/form/TextField'
import { EventPreview } from '../components/setup/EventPreview'
import { EventScene } from '../components/setup/EventScene'
import { KineticText } from '../components/setup/KineticText'
import { JourneyNav } from '../components/journey/JourneyNav'
import { StepProgress } from '../components/setup/StepProgress'
import {
  ATMOSPHERES,
  EVENT_TYPES,
  LIMITS,
  SETUP_STEPS,
  furthestReachableStep,
  isPastDate,
  validateField,
  validateStep,
  type DraftAction,
  type EventDraft,
  type EventDraftFields,
  type EventType,
  type FieldName,
} from '../state/eventDraft'
import '../components/form/form.css'
import '../components/setup/setup.css'
import './EventSetup.css'

const EASE = [0.22, 1, 0.36, 1] as const

/** Story copy for each chapter. */
const CHAPTERS = [
  {
    heading: 'Every gathering begins with a name.',
    lede: 'Tell us what you are celebrating, and the room will begin to take shape.',
  },
  {
    heading: 'Choose the day, and the place.',
    lede: 'Where your guests will arrive, and when the candles will be lit.',
  },
  {
    heading: 'Now, picture the room filled.',
    lede: 'A sense of scale and mood, so that every seat can be considered.',
  },
] as const

/** Presentation-only taglines for the illustrated event-type options. */
const TYPE_TAGLINES: Record<EventType, string> = {
  wedding: 'Candlelit and floral',
  birthday: 'Joyful, never loud',
  corporate: 'Formal and precise',
  'family-gathering': 'Intimate and warm',
  celebration: 'Champagne and sparkle',
  other: 'An occasion of your own',
}

const TYPE_OPTIONS = EVENT_TYPES.map((t) => ({ ...t, hint: TYPE_TAGLINES[t.value] }))

/* ---- Motion ------------------------------------------------------------ */

const chapter: Variants = {
  hidden: {},
  shown: {},
  exit: { transition: { when: 'afterChildren' } },
}

const numeral: Variants = {
  hidden: (dir: number) => ({ opacity: 0, x: dir * 60 }),
  shown: { opacity: 1, x: 0, transition: { duration: 1.4, ease: EASE } },
  exit: (dir: number) => ({ opacity: 0, x: dir * -40, transition: { duration: 0.45, ease: 'easeIn' } }),
}

const rise: Variants = {
  hidden: { opacity: 0, y: 14 },
  shown: (delay: number = 0) => ({ opacity: 1, y: 0, transition: { duration: 0.8, ease: EASE, delay } }),
  exit: { opacity: 0, y: -8, transition: { duration: 0.25 } },
}

const fieldList: Variants = {
  hidden: {},
  shown: { transition: { delayChildren: 0.75, staggerChildren: 0.09 } },
  exit: { transition: { staggerChildren: 0.03, staggerDirection: -1 } },
}

function Reveal({ children }: { readonly children: ReactNode }) {
  return (
    <motion.div className="studio__field" variants={rise}>
      {children}
    </motion.div>
  )
}

/* ---- Page -------------------------------------------------------------- */

interface EventSetupProps {
  readonly draft: EventDraft
  readonly dispatch: Dispatch<DraftAction>
  readonly step: number
  readonly onStepChange: (step: number) => void
  readonly onBackToIntroduction: () => void
  readonly onComplete: () => void
  readonly journey?: JourneyProps
}

type JourneyProps = Pick<Parameters<typeof JourneyNav>[0], 'current' | 'status' | 'onNavigate'>

export function EventSetup({
  draft,
  dispatch,
  step,
  onStepChange,
  onBackToIntroduction,
  onComplete,
  journey,
}: EventSetupProps) {
  const fields = draft.fields
  const [touched, setTouched] = useState<ReadonlySet<FieldName>>(() => new Set())
  const [attempted, setAttempted] = useState<ReadonlySet<number>>(() => new Set())
  const [direction, setDirection] = useState(1)
  const [announcement, setAnnouncement] = useState('')

  const controls = useRef(new Map<FieldName, HTMLElement | null>())
  // Focus the chapter heading once it mounts (on entry and after each step change).
  const focusHeading = useRef(true)
  const headingRef = (el: HTMLElement | null) => {
    if (el && focusHeading.current) {
      focusHeading.current = false
      el.focus({ preventScroll: true })
    }
  }

  const set = <K extends FieldName>(field: K, value: EventDraftFields[K]) =>
    dispatch({ type: 'set', field, value } as DraftAction)
  const touch = (field: FieldName) =>
    setTouched((prev) => (prev.has(field) ? prev : new Set(prev).add(field)))
  const register = (field: FieldName) => (el: HTMLElement | null) => {
    controls.current.set(field, el)
  }
  const errorFor = (field: FieldName): string | null =>
    touched.has(field) || attempted.has(step) ? validateField(field, fields) : null

  const goTo = (next: number) => {
    if (next === step) return
    setDirection(next > step ? 1 : -1)
    setAnnouncement('')
    focusHeading.current = true
    window.scrollTo({ top: 0, behavior: 'smooth' })
    onStepChange(next)
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const errors = validateStep(step, fields)
    const invalid = SETUP_STEPS[step].fields.filter((f) => errors[f])
    if (invalid.length > 0) {
      setAttempted((prev) => new Set(prev).add(step))
      setAnnouncement(
        invalid.length === 1
          ? 'One field needs your attention.'
          : `${invalid.length} fields need your attention.`,
      )
      const first = controls.current.get(invalid[0])
      first?.focus({ preventScroll: true })
      first?.scrollIntoView({ block: 'center', behavior: 'smooth' })
      return
    }
    if (step < SETUP_STEPS.length - 1) goTo(step + 1)
    else onComplete()
  }

  const reachable = furthestReachableStep(fields)
  const copy = CHAPTERS[step]
  const isLast = step === SETUP_STEPS.length - 1
  const next = SETUP_STEPS[step + 1]

  return (
    <MotionConfig reducedMotion="user">
      <div className="studio" data-step={step}>
        {journey && (
          <div className="studio__journey">
            <JourneyNav {...journey} />
          </div>
        )}
        <header className="studio__top">
          <p className="studio__brand">Baithak</p>
          <StepProgress step={step} reachable={reachable} onSelect={goTo} />
          <button type="button" className="studio__back" onClick={onBackToIntroduction}>
            <svg viewBox="0 0 20 20" aria-hidden="true">
              <path d="M16 10H5M9 5.5 4.5 10 9 14.5" />
            </svg>
            <span>Introduction</span>
          </button>
        </header>

        <div className="studio__body">
          <div className="studio__preview-col">
            <div className="studio__preview-sticky">
              <EventPreview fields={fields} />
            </div>
          </div>

          <main className="studio__story">
            <form className="studio__form" noValidate onSubmit={onSubmit} aria-labelledby="studio-heading">
              <AnimatePresence mode="wait" custom={direction}>
                <motion.div
                  key={step}
                  className="studio__chapter"
                  variants={chapter}
                  initial="hidden"
                  animate="shown"
                  exit="exit"
                  custom={direction}
                >
                  <motion.span className="studio__numeral" aria-hidden="true" variants={numeral} custom={direction}>
                    {SETUP_STEPS[step].numeral}
                  </motion.span>

                  <motion.p className="studio__eyebrow" variants={rise} custom={0.05}>
                    Chapter {SETUP_STEPS[step].numeral} — {SETUP_STEPS[step].label}
                  </motion.p>
                  <KineticText
                    text={copy.heading}
                    as="h1"
                    id="studio-heading"
                    className="studio__heading"
                    tabIndex={-1}
                    ref={headingRef}
                    delay={0.12}
                    stagger={0.075}
                  />
                  <KineticText
                    text={copy.lede}
                    as="p"
                    className="studio__lede"
                    effect="fade"
                    delay={0.55}
                    stagger={0.022}
                  />

                  <motion.div className="studio__fields" variants={fieldList}>
                    {step === 0 && (
                      <>
                        <Reveal>
                          <TextField
                            id="event-name"
                            label="Event name"
                            description="How you and your guests will recognise it."
                            placeholder="The Anniversary Dinner"
                            value={fields.name}
                            onChange={(v) => set('name', v)}
                            onBlur={() => touch('name')}
                            error={errorFor('name')}
                            maxLength={LIMITS.name}
                            required
                            variant="display"
                            autoComplete="off"
                            inputRef={register('name')}
                          />
                        </Reveal>
                        <Reveal>
                          <ChoiceGroup
                            name="event-type"
                            legend="The occasion"
                            description="Choose the closest fit — the window beside will change with it."
                            options={TYPE_OPTIONS}
                            value={fields.eventType}
                            onChange={(v) => {
                              set('eventType', v)
                              touch('eventType')
                            }}
                            onBlur={() => touch('eventType')}
                            error={errorFor('eventType')}
                            required
                            layout="scenes"
                            renderVisual={(v) => <EventScene scene={v} />}
                            inputRef={register('eventType')}
                          />
                        </Reveal>
                        <Reveal>
                          <TextField
                            id="event-description"
                            label="Short description"
                            description="A sentence or two for your own reference."
                            value={fields.description}
                            onChange={(v) => set('description', v)}
                            onBlur={() => touch('description')}
                            error={errorFor('description')}
                            multiline
                            rows={2}
                            maxLength={LIMITS.description}
                            showCount
                            inputRef={register('description')}
                          />
                        </Reveal>
                      </>
                    )}

                    {step === 1 && (
                      <>
                        <Reveal>
                          <div className="studio__row">
                            <TextField
                              id="event-date"
                              label="Event date"
                              description="The day your guests will gather."
                              type="date"
                              value={fields.date}
                              onChange={(v) => set('date', v)}
                              onBlur={() => touch('date')}
                              error={errorFor('date')}
                              notice={isPastDate(fields.date) ? 'This date is in the past.' : null}
                              required
                              inputRef={register('date')}
                            />
                            <TextField
                              id="event-time"
                              label="Start time"
                              description="You can add this later."
                              type="time"
                              value={fields.startTime}
                              onChange={(v) => set('startTime', v)}
                              onBlur={() => touch('startTime')}
                              error={errorFor('startTime')}
                              inputRef={register('startTime')}
                            />
                          </div>
                        </Reveal>
                        <Reveal>
                          <TextField
                            id="venue-name"
                            label="Venue name"
                            description="The hall, home or garden hosting your event."
                            placeholder="The Grand Ballroom"
                            value={fields.venueName}
                            onChange={(v) => set('venueName', v)}
                            onBlur={() => touch('venueName')}
                            error={errorFor('venueName')}
                            maxLength={LIMITS.venueName}
                            required
                            variant="display"
                            autoComplete="off"
                            inputRef={register('venueName')}
                          />
                        </Reveal>
                        <Reveal>
                          <TextField
                            id="venue-address"
                            label="Venue location"
                            description="Address or area, if helpful."
                            value={fields.venueAddress}
                            onChange={(v) => set('venueAddress', v)}
                            onBlur={() => touch('venueAddress')}
                            error={errorFor('venueAddress')}
                            maxLength={LIMITS.venueAddress}
                            autoComplete="street-address"
                            inputRef={register('venueAddress')}
                          />
                        </Reveal>
                      </>
                    )}

                    {step === 2 && (
                      <>
                        <Reveal>
                          <TextField
                            id="guest-count"
                            label="Expected number of guests"
                            description="An estimate is fine — you will refine it when you add guests."
                            placeholder="120"
                            value={fields.guestCount}
                            onChange={(v) => set('guestCount', v)}
                            onBlur={() => touch('guestCount')}
                            error={errorFor('guestCount')}
                            inputMode="numeric"
                            required
                            variant="display"
                            autoComplete="off"
                            inputRef={register('guestCount')}
                          />
                        </Reveal>
                        <Reveal>
                          <ChoiceGroup
                            name="atmosphere"
                            legend="Atmosphere"
                            description="The mood you hope to create. It tints the window beside."
                            options={ATMOSPHERES}
                            value={fields.atmosphere}
                            onChange={(v) => set('atmosphere', v)}
                            layout="moods"
                            renderVisual={() => <span className="mood-orb" />}
                            clearable
                            inputRef={register('atmosphere')}
                          />
                        </Reveal>
                        <Reveal>
                          <TextField
                            id="event-notes"
                            label="Additional notes"
                            description="Anything worth remembering as you plan the seating."
                            value={fields.notes}
                            onChange={(v) => set('notes', v)}
                            onBlur={() => touch('notes')}
                            error={errorFor('notes')}
                            multiline
                            rows={3}
                            maxLength={LIMITS.notes}
                            showCount
                            inputRef={register('notes')}
                          />
                        </Reveal>
                      </>
                    )}
                  </motion.div>
                </motion.div>
              </AnimatePresence>

              <p className="visually-hidden" role="status" aria-live="polite">
                {announcement}
              </p>

              <div className="studio__actions">
                {step > 0 ? (
                  <button type="button" className="studio__previous" onClick={() => goTo(step - 1)}>
                    <svg viewBox="0 0 20 20" aria-hidden="true">
                      <path d="M16 10H5M9 5.5 4.5 10 9 14.5" />
                    </svg>
                    {SETUP_STEPS[step - 1].label}
                  </button>
                ) : (
                  <span />
                )}
                <div className="studio__continue-wrap">
                  {next && <span className="studio__next-hint">Next — {next.label}</span>}
                  <button type="submit" className="studio__continue">
                    <span>{isLast ? 'Continue to guests' : 'Continue'}</span>
                    <svg viewBox="0 0 20 20" aria-hidden="true">
                      <path d="M4 10h11M11 5.5 15.5 10 11 14.5" />
                    </svg>
                  </button>
                </div>
              </div>
            </form>
          </main>
        </div>
      </div>
    </MotionConfig>
  )
}
