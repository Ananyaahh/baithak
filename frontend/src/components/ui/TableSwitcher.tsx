import { GUESTS_BY_TABLE, TABLES } from '../../data/sampleVenue'
import { useVenue, venueStore } from '../../state/venueStore'

/** Keyboard- and screen-reader-accessible equivalent of clicking tables. */
export function TableSwitcher() {
  const selected = useVenue((s) => s.selectedTableId)
  return (
    <nav className="table-switcher" aria-label="Sample tables">
      <ul className="table-switcher__list">
        {TABLES.map((t) => {
          const count = GUESTS_BY_TABLE.get(t.id)?.length ?? 0
          const active = selected === t.id
          return (
            <li key={t.id}>
              <button
                type="button"
                className="table-switcher__button"
                aria-pressed={active}
                onClick={() => venueStore.toggleTable(t.id)}
                onMouseEnter={() => venueStore.hoverTable(t.id)}
                onMouseLeave={() => venueStore.hoverTable(null)}
                onFocus={() => venueStore.hoverTable(t.id)}
                onBlur={() => venueStore.hoverTable(null)}
              >
                <span className="table-switcher__name">{t.name}</span>
                <span className="table-switcher__meta">
                  {count}/{t.seats}
                </span>
              </button>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
