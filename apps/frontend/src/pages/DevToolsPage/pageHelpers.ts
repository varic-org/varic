// Ship-date for the shipped banner: short month + day ("Jun 30"), year appended only
// when it isn't the current year. null when closed_at is missing/unparseable (the
// banner then drops the "· date" segment).
function formatShipDate(iso: string | null | undefined): string | null {
  if (!iso) return null
  const d = new Date(iso)
  if (isNaN(d.getTime())) return null
  const opts: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric' }
  if (d.getFullYear() !== new Date().getFullYear()) opts.year = 'numeric'
  return d.toLocaleDateString('en-US', opts)
}

export { formatShipDate }
