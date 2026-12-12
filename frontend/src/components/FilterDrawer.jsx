import { useEffect, useRef, useState } from 'react'
import { Check, MapPin, RotateCcw, X } from 'lucide-react'
import MasterCvEditor from './MasterCvEditor'
import { DEFAULT_FILTERS, normalizeFilters } from '../utils/storage'

const INDUSTRIES = [
  { id: 'gastro', label: 'Nie chcę pracować w gastronomii' },
  { id: 'magazyn', label: 'Nie chcę pracować na magazynie' },
  { id: 'transport', label: 'Nie chcę pracować w transporcie i dostawach' },
  { id: 'sprzedaz_d2d', label: 'Nie chcę sprzedaży bezpośredniej' },
]

const BARRIERS = [
  { id: 'kat_b', label: 'Nie mam prawa jazdy kat. B' },
  { id: 'sep', label: 'Nie mam uprawnień SEP' },
  { id: 'kat_d', label: 'Nie mam prawa jazdy kat. D' },
  { id: 'kat_c', label: 'Nie mam prawa jazdy kat. C' },
  { id: 'udt', label: 'Nie mam uprawnień UDT' },
  { id: 'sanepid', label: 'Nie mam książeczki sanepidowskiej' },
  { id: 'noce_weekendy', label: 'Nie mogę pracować w nocy lub weekendy' },
  { id: 'prowizja_scam', label: 'Nie chcę prowizji, B2B ani własnej działalności' },
  { id: 'orzeczenie', label: 'Nie mam wymaganego orzeczenia' },
]

const CITIES = ['Kraków', 'Warszawa', 'Wrocław']

function FilterGroup({ title, items, checked, onToggle }) {
  return (
    <section className="filter-group">
      <div className="filter-group-heading">
        <h3>{title}</h3>
      </div>
      <div className="filter-options">
        {items.map((item) => {
          const active = checked.includes(item.id)
          return (
            <label className={`filter-option ${active ? 'is-active' : ''}`} key={item.id}>
              <input
                type="checkbox"
                checked={active}
                onChange={() => onToggle(item.id)}
              />
              <span className="filter-check" aria-hidden="true">{active && <Check size={13} />}</span>
              <span>{item.label}</span>
            </label>
          )
        })}
      </div>
    </section>
  )
}

export default function FilterDrawer({
  open,
  filters,
  masterCv,
  cvStatus,
  dismissedCount,
  onMasterCvChange,
  onResetHistory,
  onClose,
  onApply,
}) {
  const [draft, setDraft] = useState(filters)
  const dialogRef = useRef(null)
  const closeRef = useRef(null)
  const previousFocus = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    previousFocus.current = document.activeElement
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const frame = requestAnimationFrame(() => closeRef.current?.focus())
    const onKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
      }
      if (event.key !== 'Tab') return
      const elements = dialogRef.current?.querySelectorAll(
        'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
      )
      if (!elements?.length) return
      const first = elements[0]
      const last = elements[elements.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      cancelAnimationFrame(frame)
      document.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = previousOverflow
      previousFocus.current?.focus?.()
    }
  }, [open, onClose])

  useEffect(() => {
    if (open) setDraft(normalizeFilters(filters))
  }, [open, filters])

  if (!open) return null

  const toggle = (field, value) => {
    setDraft((current) => ({
      ...current,
      [field]: current[field].includes(value)
        ? current[field].filter((item) => item !== value)
        : [...current[field], value],
    }))
  }

  return (
    <div
      className="drawer-backdrop"
      onMouseDown={(event) => event.target === event.currentTarget && onClose()}
    >
      <section
        className="filter-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="filter-title"
        ref={dialogRef}
      >
        <header className="drawer-header">
          <div>
            <h2 id="filter-title">Co ma znikać z talii?</h2>
          </div>
          <button ref={closeRef} className="icon-button" onClick={onClose} aria-label="Zamknij filtry">
            <X size={20} />
          </button>
        </header>

        <div className="drawer-content">
          <p className="filter-explainer">Zaznacz tylko twarde „nie”. JobSwipe ukryje oferty z tymi wymaganiami, zanim zaczniesz przesuwać — bez ręcznego śledzenia i bez powrotu odrzuconych ogłoszeń po odświeżeniu.</p>
          <section className="filter-group">
            <div className="filter-group-heading"><h3>Miasto</h3></div>
            <label className="city-input-wrap">
              <MapPin size={17} aria-hidden="true" />
              <span className="sr-only">Filtruj po mieście</span>
              <input
                value={draft.city}
                onChange={(event) => setDraft((current) => ({ ...current, city: event.target.value }))}
                placeholder="Każde miasto"
              />
              {draft.city && <button type="button" onClick={() => setDraft((current) => ({ ...current, city: '' }))} aria-label="Wyczyść miasto"><X size={15} /></button>}
            </label>
            <div className="city-chips" aria-label="Popularne miasta">
              {CITIES.map((city) => (
                <button
                  className={`city-chip ${draft.city === city ? 'selected' : ''}`}
                  key={city}
                  type="button"
                  onClick={() => setDraft((current) => ({ ...current, city: current.city === city ? '' : city }))}
                >
                  {city}
                </button>
              ))}
            </div>
          </section>

          <label className="salary-toggle">
            <span className="toggle-copy"><strong>Tylko oferty ze stawką</strong></span>
            <input
              type="checkbox"
              checked={draft.require_salary}
              onChange={(event) => setDraft((current) => ({ ...current, require_salary: event.target.checked }))}
            />
            <span className="switch-track" aria-hidden="true"><span /></span>
          </label>

          <FilterGroup
            title="Branże, których nie chcesz"
            items={INDUSTRIES}
            checked={draft.blocked_industries}
            onToggle={(value) => toggle('blocked_industries', value)}
          />

          <FilterGroup
            title="Wymagania, których nie spełniasz"
            items={BARRIERS}
            checked={draft.blocked_tags}
            onToggle={(value) => toggle('blocked_tags', value)}
          />

          <p className="default-filter-note">
            <span>Domyślnie ukrywamy kat. C/D i oferty prowizyjne, bo najczęściej odpadają już na starcie. Oznaczenia powstają automatycznie z opisu — warto sprawdzić szczegóły przed ostateczną decyzją.</span>
          </p>

          <MasterCvEditor
            id="master-cv-drawer"
            value={masterCv}
            onChange={onMasterCvChange}
            saveStatus={cvStatus}
          />

          <section className="drawer-history">
            <h3>Pominięte oferty</h3>
            <p>{dismissedCount
              ? `${dismissedCount} pominiętych ofert. Możesz przejrzeć je pojedynczo w zakładce Pominięte albo przywrócić wszystkie do odkrywania.`
              : 'Nie ma pominiętych ofert. Odrzucenie nigdy nie usuwa ogłoszenia bezpowrotnie.'}</p>
            <button className="text-button" type="button" onClick={onResetHistory} disabled={!dismissedCount}>
              <RotateCcw size={14} /> Przywróć wszystkie pominięte
            </button>
          </section>
        </div>

        <footer className="drawer-footer">
          <button className="text-button" type="button" onClick={() => setDraft({ ...DEFAULT_FILTERS, blocked_tags: [...DEFAULT_FILTERS.blocked_tags], blocked_industries: [] })}>
            <RotateCcw size={15} /> Przywróć domyślne
          </button>
          <button className="button-primary" type="button" onClick={() => onApply(normalizeFilters(draft))}>
            Pokaż oferty
          </button>
        </footer>
      </section>
    </div>
  )
}
