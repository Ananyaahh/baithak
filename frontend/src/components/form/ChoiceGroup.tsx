import type { ReactNode } from 'react'

interface ChoiceOption<T extends string> {
  readonly value: T
  readonly label: string
  readonly hint?: string
}

interface ChoiceGroupProps<T extends string> {
  readonly name: string
  readonly legend: string
  readonly description?: string
  readonly options: readonly ChoiceOption<T>[]
  readonly value: T | null
  readonly onChange: (value: T | null) => void
  readonly onBlur?: () => void
  readonly error?: string | null
  readonly required?: boolean
  /** Offer a "Clear" action (only meaningful for optional groups). */
  readonly clearable?: boolean
  readonly layout?: 'pills' | 'tiles' | 'scenes' | 'moods'
  /** Optional visual rendered inside each option, above its title. */
  readonly renderVisual?: (value: T) => ReactNode
  /** Receives the first radio input, so callers can move focus to the group. */
  readonly inputRef?: (el: HTMLInputElement | null) => void
}

/**
 * Single-choice group built on native radio inputs (fieldset + legend), so
 * arrow keys, Tab and screen readers behave as users expect. The inputs are
 * visually hidden and the labels carry the visual styling.
 */
export function ChoiceGroup<T extends string>({
  name,
  legend,
  description,
  options,
  value,
  onChange,
  onBlur,
  error,
  required = false,
  clearable = false,
  layout = 'pills',
  renderVisual,
  inputRef,
}: ChoiceGroupProps<T>) {
  const descId = description ? `${name}-desc` : undefined
  const errorId = error ? `${name}-error` : undefined
  const describedBy = [descId, errorId].filter(Boolean).join(' ') || undefined

  return (
    <fieldset
      className={`field choice${error ? ' field--invalid' : ''}`}
      aria-describedby={describedBy}
      aria-invalid={error ? true : undefined}
      aria-required={required || undefined}
      onBlur={(e) => {
        // Only report blur when focus leaves the whole group.
        if (onBlur && !e.currentTarget.contains(e.relatedTarget as Node | null)) onBlur()
      }}
    >
      <div className="field__head">
        <legend className="field__label">{legend}</legend>
        {!required && <span className="field__optional">Optional</span>}
      </div>
      {description && (
        <p className="field__description" id={descId}>
          {description}
        </p>
      )}

      <div className={`choice__options choice__options--${layout}`}>
        {options.map((option, i) => {
          const id = `${name}-${option.value}`
          return (
            <div className="choice__option" key={option.value} data-value={option.value}>
              <input
                className="choice__input"
                type="radio"
                id={id}
                name={name}
                value={option.value}
                checked={value === option.value}
                onChange={() => onChange(option.value)}
                ref={i === 0 ? inputRef : undefined}
              />
              <label className="choice__label" htmlFor={id}>
                {renderVisual && (
                  <span className="choice__visual" aria-hidden="true">
                    {renderVisual(option.value)}
                  </span>
                )}
                <span className="choice__title">{option.label}</span>
                {option.hint && <span className="choice__hint">{option.hint}</span>}
              </label>
            </div>
          )
        })}
      </div>

      <div className="field__foot">
        {error ? (
          <p className="field__error" id={errorId}>
            {error}
          </p>
        ) : (
          <span />
        )}
        {clearable && value !== null && (
          <button type="button" className="choice__clear" onClick={() => onChange(null)}>
            Clear selection
          </button>
        )}
      </div>
    </fieldset>
  )
}
