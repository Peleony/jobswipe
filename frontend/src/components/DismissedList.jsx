import { Building2, ExternalLink, MapPin, RotateCcw, X } from 'lucide-react'
import { safeExternalUrl } from '../utils/promptBuilder'
import { formatSalaryLabel } from '../utils/salary'

const TAG_LABELS = {
  kat_b: 'Kat. B', kat_d: 'Kat. D', kat_c: 'Kat. C', sep: 'SEP', udt: 'UDT', sanepid: 'Sanepid',
  noce_weekendy: 'Noce / weekendy', prowizja_scam: 'Prowizja / B2B',
  orzeczenie: 'Orzeczenie', zlecenie_student: 'Zlecenie dla studenta',
  bez_doswiadczenia: 'Bez doświadczenia', brak_widelek: 'Brak widełek',
}

export default function DismissedList({ jobs, onRestore }) {
  if (!jobs.length) {
    return (
      <div className="saved-empty">
        <span className="empty-icon"><X size={23} /></span>
        <h2>Nie ma pominiętych ofert</h2>
        <p>Gdy przesuniesz ofertę w lewo, trafi tutaj. Będziesz móc spokojnie wrócić do decyzji.</p>
      </div>
    )
  }

  return (
    <div className="saved-list dismissed-list">
      {jobs.map((job) => {
        const url = job.url ? safeExternalUrl(job.url) : null
        const hasDetails = Boolean(job.title)
        return (
          <article className="saved-card dismissed-card" key={job.hash}>
            <div className="saved-card-head">
              <div className="saved-location-row">
                <span className="saved-city"><MapPin size={14} /> {job.city || 'Lokalizacja niedostępna'}</span>
                {job.source?.toLowerCase().includes('demo') && <span className="saved-demo">Demo · dane fikcyjne</span>}
              </div>
            </div>
            <h3>{job.title || 'Oferta z wcześniejszej historii'}</h3>
            <p className="saved-company"><Building2 size={15} /> {job.company || 'Szczegóły zapisano w starszej wersji aplikacji'}</p>
            {hasDetails && (
              <div className={job.salary ? 'saved-salary' : 'saved-salary salary-hidden-text'}>
                {formatSalaryLabel(job.salary) || 'Stawka ukryta'}
              </div>
            )}
            {!!job.tags?.length && <div className="saved-tags">{job.tags.slice(0, 5).map((tag) => <span className={tag === 'brak_widelek' ? 'saved-tag-missing-salary' : ''} key={tag}>{TAG_LABELS[tag] || tag}</span>)}</div>}
            {job.summary && <p className="saved-summary">{job.summary}</p>}
            <div className="saved-card-actions">
              <button className="button-primary" type="button" onClick={() => onRestore(job)}>
                <RotateCcw size={15} /> Przywróć do talii
              </button>
              {url && <a className="button-secondary" href={url} target="_blank" rel="noopener noreferrer">Otwórz ofertę <ExternalLink size={15} /></a>}
            </div>
          </article>
        )
      })}
    </div>
  )
}
