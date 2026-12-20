import { useEffect, useId, useRef, type ReactNode } from 'react'

interface DialogProps {
  readonly eyebrow?: string
  readonly title: string
  readonly onClose: () => void
  readonly children: ReactNode
  readonly wide?: boolean
}

/**
 * Modal built on the native <dialog> element: the rest of the page becomes
 * inert, Escape closes it, and focus returns to the opener afterwards.
 */
export function Dialog({ eyebrow, title, onClose, children, wide = false }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  useEffect(() => {
    const dialog = ref.current
    const opener = document.activeElement as HTMLElement | null
    if (dialog && !dialog.open) dialog.showModal()
    return () => {
      dialog?.close()
      if (opener?.isConnected) opener.focus({ preventScroll: true })
    }
  }, [])

  return (
    <dialog
      ref={ref}
      className={`gdialog${wide ? ' gdialog--wide' : ''}`}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
    >
      <div className="gdialog__inner">
        <header className="gdialog__head">
          <div>
            {eyebrow && <p className="gdialog__eyebrow">{eyebrow}</p>}
            <h2 id={titleId} className="gdialog__title">
              {title}
            </h2>
          </div>
          <button type="button" className="gdialog__close" onClick={onClose}>
            <span aria-hidden="true">×</span>
            <span className="visually-hidden">Close</span>
          </button>
        </header>
        {children}
      </div>
    </dialog>
  )
}
