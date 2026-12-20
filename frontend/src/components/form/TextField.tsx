import type { HTMLAttributes } from 'react'

interface TextFieldProps {
  readonly id: string
  readonly label: string
  readonly description?: string
  readonly value: string
  readonly onChange: (value: string) => void
  readonly onBlur?: () => void
  readonly error?: string | null
  /** Non-blocking guidance shown beneath the field (e.g. "date is in the past"). */
  readonly notice?: string | null
  readonly required?: boolean
  readonly multiline?: boolean
  readonly rows?: number
  readonly maxLength?: number
  readonly showCount?: boolean
  readonly type?: 'text' | 'date' | 'time'
  readonly inputMode?: HTMLAttributes<HTMLInputElement>['inputMode']
  readonly autoComplete?: string
  readonly placeholder?: string
  /** Id of a <datalist> offering suggestions. */
  readonly list?: string
  /** Visual emphasis: the display variant uses the serif face at a larger size. */
  readonly variant?: 'default' | 'display'
  readonly inputRef?: (el: HTMLInputElement | HTMLTextAreaElement | null) => void
}

/**
 * Labelled text input / textarea with description, inline error and an
 * optional character count. Errors are linked with aria-describedby and
 * flagged with aria-invalid.
 */
export function TextField({
  id,
  label,
  description,
  value,
  onChange,
  onBlur,
  error,
  notice,
  required = false,
  multiline = false,
  rows = 3,
  maxLength,
  showCount = false,
  type = 'text',
  inputMode,
  autoComplete,
  placeholder,
  list,
  variant = 'default',
  inputRef,
}: TextFieldProps) {
  const descId = description ? `${id}-desc` : undefined
  const errorId = error ? `${id}-error` : undefined
  const noticeId = notice && !error ? `${id}-notice` : undefined
  const countId = showCount && maxLength ? `${id}-count` : undefined
  const describedBy = [descId, errorId, noticeId, countId].filter(Boolean).join(' ') || undefined

  const shared = {
    id,
    value,
    required,
    placeholder,
    autoComplete,
    'aria-invalid': error ? true : undefined,
    'aria-describedby': describedBy,
    onBlur,
    className: `field__control field__control--${variant}${multiline ? ' field__control--multiline' : ''}`,
  }

  return (
    <div className={`field${error ? ' field--invalid' : ''}`}>
      <div className="field__head">
        <label className="field__label" htmlFor={id}>
          {label}
        </label>
        {!required && <span className="field__optional">Optional</span>}
      </div>
      {description && (
        <p className="field__description" id={descId}>
          {description}
        </p>
      )}

      {multiline ? (
        <textarea
          {...shared}
          ref={inputRef}
          rows={rows}
          maxLength={maxLength}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <div className="field__control-wrap">
          <input
            {...shared}
            ref={inputRef}
            type={type}
            inputMode={inputMode}
            list={list}
            maxLength={type === 'text' ? maxLength : undefined}
            onChange={(e) => onChange(e.target.value)}
          />
          {/* Champagne rule that draws across from the left on focus. */}
          <span className="field__line" aria-hidden="true" />
        </div>
      )}

      <div className="field__foot">
        {error ? (
          <p className="field__error" id={errorId}>
            {error}
          </p>
        ) : notice ? (
          <p className="field__notice" id={noticeId}>
            {notice}
          </p>
        ) : (
          <span />
        )}
        {countId && (
          <span className="field__count" id={countId} aria-live="off">
            {value.length}/{maxLength}
          </span>
        )}
      </div>
    </div>
  )
}
