import { motion, type Variants } from 'motion/react'
import { Fragment, type Ref } from 'react'

const EASE = [0.22, 1, 0.36, 1] as const

interface KineticTextProps {
  readonly text: string
  readonly as?: 'h1' | 'h2' | 'p'
  readonly className?: string
  readonly id?: string
  readonly tabIndex?: number
  readonly ref?: Ref<HTMLHeadingElement & HTMLParagraphElement>
  /** Seconds before the first word starts. */
  readonly delay?: number
  /** Seconds between words. */
  readonly stagger?: number
  /** 'rise' slides words up from a mask; 'fade' is a softer lift for body copy. */
  readonly effect?: 'rise' | 'fade'
}

/**
 * Word-by-word entrance (and exit) for display typography. Each word sits
 * in an overflow mask and rises into place once; nothing animates
 * continuously. The full sentence is exposed to assistive technology as one
 * string, with the animated word spans hidden from it.
 *
 * Must be rendered inside a motion parent that drives the
 * "hidden" / "shown" / "exit" variant labels (e.g. a keyed AnimatePresence child).
 */
export function KineticText({
  text,
  as = 'h1',
  className,
  id,
  tabIndex,
  ref,
  delay = 0,
  stagger = 0.07,
  effect = 'rise',
}: KineticTextProps) {
  const words = text.split(' ')
  const container: Variants = {
    hidden: {},
    shown: { transition: { delayChildren: delay, staggerChildren: stagger } },
    exit: { transition: { staggerChildren: stagger * 0.35 } },
  }
  const word: Variants =
    effect === 'rise'
      ? {
          hidden: { y: '115%', rotate: 3 },
          shown: { y: '0%', rotate: 0, transition: { duration: 1.05, ease: EASE } },
          exit: { y: '-110%', transition: { duration: 0.4, ease: [0.6, 0, 0.8, 0.4] } },
        }
      : {
          hidden: { opacity: 0, y: 10 },
          shown: { opacity: 1, y: 0, transition: { duration: 0.8, ease: EASE } },
          exit: { opacity: 0, transition: { duration: 0.2 } },
        }

  const Tag = motion[as]
  return (
    <Tag ref={ref} id={id} tabIndex={tabIndex} className={className} variants={container} aria-label={text}>
      {words.map((w, i) => (
        // The space must sit between the inline-block masks: whitespace at the
        // end of an inline-block is trimmed and words would run together.
        <Fragment key={`${w}-${i}`}>
          <span className={`kt__mask kt__mask--${effect}`} aria-hidden="true">
            <motion.span className="kt__word" variants={word}>
              {w}
            </motion.span>
          </span>
          {i < words.length - 1 ? ' ' : null}
        </Fragment>
      ))}
    </Tag>
  )
}
