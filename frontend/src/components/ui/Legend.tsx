/** Key for the marker and line colours used in the venue. */
export function Legend() {
  return (
    <ul className="legend" aria-label="Legend">
      <li>
        <span className="swatch swatch--guest" aria-hidden="true" />
        Guest
      </li>
      <li>
        <span className="swatch swatch--companion" aria-hidden="true" />
        Sit together
      </li>
      <li>
        <span className="swatch swatch--conflict" aria-hidden="true" />
        Keep apart
      </li>
    </ul>
  )
}
