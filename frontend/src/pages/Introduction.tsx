import { MotionConfig, motion, type Variants } from 'motion/react'
import { Suspense, lazy, useCallback, useEffect, useState } from 'react'

import { SceneBoundary } from '../components/ui/SceneBoundary'
import { usePrefersReducedMotion } from '../hooks/usePrefersReducedMotion'
import { supportsWebGL } from '../lib/webgl'
import './Introduction.css'

const IntroScene = lazy(() => import('../scene/IntroScene'))

/** If the scene never reports its first frame, reveal the page anyway. */
const READY_TIMEOUT_MS = 8000

const EASE = [0.22, 1, 0.36, 1] as const

// Delays (s) after the venue begins to light up.
const TIMELINE = { brand: 2.2, headline: 4.2, lede: 5.3, cta: 6.1 }

const line: Variants = {
  hidden: { y: '110%' },
  shown: (delay: number) => ({ y: '0%', transition: { duration: 1.4, ease: EASE, delay } }),
}

const fade: Variants = {
  hidden: { opacity: 0, y: 10 },
  shown: (delay: number) => ({
    opacity: 1,
    y: 0,
    transition: { duration: 1.1, ease: EASE, delay },
  }),
}

interface IntroductionProps {
  /** Continue into the product. For now this opens a placeholder step. */
  readonly onCreateEvent: () => void
}

export function Introduction({ onCreateEvent }: IntroductionProps) {
  const reducedMotion = usePrefersReducedMotion()
  const webgl = supportsWebGL()
  const [ready, setReady] = useState(!webgl)
  const markReady = useCallback(() => setReady(true), [])

  useEffect(() => {
    if (ready) return
    const id = window.setTimeout(markReady, READY_TIMEOUT_MS)
    return () => window.clearTimeout(id)
  }, [ready, markReady])

  const state = ready ? 'shown' : 'hidden'
  const poster = <div className="intro__poster" aria-hidden="true" />

  return (
    <MotionConfig reducedMotion="user">
      <main className="intro">
        <div className="intro__stage" aria-hidden="true">
          {webgl ? (
            <SceneBoundary fallback={poster} onError={markReady}>
              <Suspense fallback={null}>
                <IntroScene reducedMotion={reducedMotion} onReady={markReady} />
              </Suspense>
            </SceneBoundary>
          ) : (
            poster
          )}
        </div>

        <div className="intro__vignette" aria-hidden="true" />

        {/* Opening darkness: lifts as the venue's light rises. */}
        <motion.div
          className="intro__curtain"
          aria-hidden="true"
          initial={{ opacity: 1 }}
          animate={{ opacity: ready ? 0 : 1 }}
          transition={{ duration: reducedMotion ? 0.4 : 1.6, ease: 'easeInOut' }}
        />

        <motion.p
          className="intro__brand"
          initial="hidden"
          animate={state}
          variants={fade}
          custom={reducedMotion ? 0 : TIMELINE.brand}
        >
          Baithak
        </motion.p>

        <section className="intro__title" aria-labelledby="intro-headline">
          <h1 id="intro-headline" className="intro__headline">
            <span className="intro__line">
              <motion.span
                className="intro__line-inner"
                initial="hidden"
                animate={state}
                variants={line}
                custom={reducedMotion ? 0 : TIMELINE.headline}
              >
                Every seat,
              </motion.span>
            </span>
            <span className="intro__line">
              <motion.span
                className="intro__line-inner intro__line-inner--accent"
                initial="hidden"
                animate={state}
                variants={line}
                custom={reducedMotion ? 0 : TIMELINE.headline + 0.22}
              >
                considered.
              </motion.span>
            </span>
          </h1>

          <motion.p
            className="intro__lede"
            initial="hidden"
            animate={state}
            variants={fade}
            custom={reducedMotion ? 0 : TIMELINE.lede}
          >
            Beautiful gatherings begin with thoughtful seating.
          </motion.p>

          <motion.div
            className="intro__actions"
            initial="hidden"
            animate={state}
            variants={fade}
            custom={reducedMotion ? 0 : TIMELINE.cta}
          >
            <button type="button" className="intro__cta" onClick={onCreateEvent}>
              <span>Create your event</span>
              <svg viewBox="0 0 20 20" aria-hidden="true" className="intro__cta-arrow">
                <path d="M4 10h11M11 5.5 15.5 10 11 14.5" />
              </svg>
            </button>
          </motion.div>
        </section>
      </main>
    </MotionConfig>
  )
}
