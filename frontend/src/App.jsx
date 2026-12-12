import { useCallback, useEffect, useRef, useState } from 'react'
import {
  AlertTriangle, ArrowLeft, Bookmark, BriefcaseBusiness, ChevronRight,
  CircleHelp, LockKeyhole, MapPin, RefreshCw, RotateCcw, SlidersHorizontal, X,
} from 'lucide-react'
import DismissedList from './components/DismissedList'
import FilterDrawer from './components/FilterDrawer'
import MasterCvEditor from './components/MasterCvEditor'
import SavedList from './components/SavedList'
import SwipeDeck from './components/SwipeDeck'
import Toast from './components/Toast'
import { filterJobsForCurrentExclusions, hasFullJobBatch } from './utils/jobBatches'
import { buildCvPrompt, copyText } from './utils/promptBuilder'
import { DEFAULT_FILTERS, normalizeDismissedJobs, normalizeFilters, normalizeSavedJobs, readStored, snapshotDismissedJob, STORAGE_KEYS, writeStored } from './utils/storage'

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '')

const REFRESH_NOTICES = {
  batch_complete: 'Odśwież ponownie, aby pobrać kolejną partię.',
  complete: 'Wszystkie strony pobrane.',
  busy: 'Import już trwa.',
  rate_limited: 'Limit Jooble — spróbuj po północy UTC.',
  daily_limit: 'Limit dzienny — spróbuj po północy UTC.',
  access_denied: 'Jooble odmówił dostępu (HTTP 403).',
  request_error: 'Import przerwany — odśwież, aby wznowić.',
  refresh_error: 'Import przerwany — odśwież, aby wznowić.',
}

export function formatRefreshNotification(result) {
  const status = result.jooble?.status
  const importIssue = ['busy', 'rate_limited', 'daily_limit', 'access_denied', 'request_error', 'refresh_error'].includes(status)
  const providerIssue = result.provider_errors?.length
  const counts = `Dodano ${result.inserted}, zaktualizowano ${result.updated}; w bazie: ${result.total}.`
  const reason = importIssue ? REFRESH_NOTICES[status]
    : providerIssue ? 'Nie udało się odświeżyć części źródeł.'
      : REFRESH_NOTICES[status]

  return {
    message: [counts, reason].filter(Boolean).join(' '),
    type: providerIssue || importIssue ? 'error' : 'success',
  }
}

function FilterSummary({ filters, onEdit }) {
  const labels = {
    kat_b: 'Kat. B', kat_d: 'Kat. D', kat_c: 'Kat. C', sep: 'SEP', udt: 'UDT', sanepid: 'Sanepid',
    noce_weekendy: 'Noce / weekendy', prowizja_scam: 'Prowizja / B2B', orzeczenie: 'Orzeczenie',
    gastro: 'Gastronomia', magazyn: 'Magazyn', transport: 'Transport', sprzedaz_d2d: 'Sprzedaż D2D',
  }
  const selected = [...filters.blocked_tags, ...filters.blocked_industries]

  return (
    <aside className="sidebar-card filter-summary-card">
      <h2>Aktywne filtry</h2>
      <div className="summary-city">
        <MapPin size={15} />
        <span>{filters.city || 'Cała Polska'}</span>
      </div>
      <div className="summary-divider" />
      <p className="summary-caption">Ukrywam przed swipe’ami</p>
      {selected.length ? (
        <div className="summary-chips">
          {selected.slice(0, 5).map((item) => <span className="summary-chip" key={item}>{labels[item] || item}</span>)}
          {selected.length > 5 && <span className="summary-chip summary-chip-muted">+{selected.length - 5}</span>}
        </div>
      ) : <p className="summary-no-filters">Nie pomijamy żadnych branż ani wymagań.</p>}
      <p className="salary-summary">
        {filters.require_salary ? 'Tylko oferty ze stawką' : 'Także bez podanej stawki'}
      </p>
      <button type="button" className="button-secondary summary-edit" onClick={onEdit}>
        <SlidersHorizontal size={15} /> Dostosuj filtry
      </button>
    </aside>
  )
}

function PrivacyCard({ onResetHistory, dismissedCount, storageWarning }) {
  return (
    <section className="sidebar-card privacy-card">
      <h3>Prywatność</h3>
      <p>{storageWarning
        ? 'Nie udało się zapisać części zmian w przeglądarce. Mogą zniknąć po odświeżeniu.'
        : 'Zapisane oferty, filtry i Master CV są tylko na tym urządzeniu. Wysyłamy do backendu wyłącznie filtry i identyfikatory ofert już zapisanych lub pominiętych.'}</p>
      <div className="privacy-divider" />
      <p>Prompt kopiujesz do własnego AI. JobSwipe nie łączy się z żadnym modelem.</p>
      <button className="text-button history-reset" type="button" onClick={onResetHistory} disabled={!dismissedCount}>
        <RotateCcw size={14} /> Przywróć wszystkie pominięte
      </button>
      <span className="history-count">{dismissedCount ? `${dismissedCount} pominiętych lokalnie` : 'Lista pominiętych jest pusta'}</span>
    </section>
  )
}

function LoadingCard() {
  return (
    <div className="loading-card" aria-label="Ładowanie ofert" role="status">
      <span className="skeleton skeleton-eyebrow" />
      <span className="skeleton skeleton-salary" />
      <span className="skeleton skeleton-title" />
      <span className="skeleton skeleton-company" />
      <span className="skeleton skeleton-tags" />
      <span className="skeleton skeleton-copy" />
      <span className="skeleton skeleton-copy short" />
    </div>
  )
}

function NoJobs({ error, onRetry, onRefresh, onFilters, onResetHistory, onUndo, canUndo, dismissedCount, refreshing }) {
  if (error) {
    return (
      <div className="empty-deck error-deck" role="alert">
        <span className="empty-icon"><CircleHelp size={22} /></span>
        <h2>Nie udało się pobrać ofert.</h2>
        <p>{error}</p>
        <button className="button-primary" type="button" onClick={onRetry}><RefreshCw size={16} /> Spróbuj ponownie</button>
      </div>
    )
  }
  return (
    <div className="empty-deck">
      <span className="empty-icon"><BriefcaseBusiness size={22} /></span>
      <h2>Brak kolejnych ofert</h2>
      <p>Zmień filtry lub odśwież listę.</p>
      <div className="empty-actions">
        <button className="button-primary" type="button" onClick={onFilters}><SlidersHorizontal size={15} /> Zmień filtry</button>
        <button className="button-secondary" type="button" onClick={onRefresh} disabled={refreshing}><RefreshCw size={15} /> Odśwież oferty</button>
      </div>
      {canUndo && <button className="text-button empty-undo" type="button" onClick={onUndo}><RotateCcw size={14} /> Cofnij ostatnią decyzję</button>}
      {dismissedCount > 0 && <button className="text-button" type="button" onClick={onResetHistory}>Pokaż ponownie pominięte ({dismissedCount})</button>}
    </div>
  )
}

function IntroCard({ onClose, onFilters }) {
  return (
    <section className="intro-card" aria-labelledby="intro-title">
      <button className="intro-close" type="button" onClick={onClose} aria-label="Zamknij wprowadzenie"><X size={16} /></button>
      <div>
        <h2 id="intro-title">Mniej scrollowania. Szybsze decyzje.</h2>
        <p>Zaznacz swoje twarde „nie”, a JobSwipe ukryje oferty, na które i tak nie zaaplikujesz. W lewo przenosisz ofertę do pominiętych, w prawo zapisujesz ją do późniejszej aplikacji.</p>
        <div className="intro-actions">
          <button className="button-primary" type="button" onClick={onFilters}>Ustaw moje ograniczenia</button>
          <span>Możesz to zmienić w każdej chwili.</span>
        </div>
      </div>
    </section>
  )
}

function App() {
  const [filters, setFilters] = useState(() => normalizeFilters(readStored(STORAGE_KEYS.filters, DEFAULT_FILTERS)))
  const [saved, setSaved] = useState(() => normalizeSavedJobs(readStored(STORAGE_KEYS.saved, [])))
  const [dismissed, setDismissed] = useState(() => normalizeDismissedJobs(
    readStored(STORAGE_KEYS.dismissed, readStored(STORAGE_KEYS.legacyDismissed, [])),
  ))
  const [introVisible, setIntroVisible] = useState(() => !readStored(STORAGE_KEYS.introSeen, false))
  const [masterCv, setMasterCv] = useState(() => readStored(STORAGE_KEYS.masterCv, ''))
  const [cvStatus, setCvStatus] = useState('Sprawdzam zapis lokalny…')
  const [activeTab, setActiveTab] = useState('discover')
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [jobs, setJobs] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshing, setRefreshing] = useState(false)
  const [hasMore, setHasMore] = useState(false)
  const [reloadToken, setReloadToken] = useState(0)
  const [toast, setToast] = useState(null)
  const [storageFailures, setStorageFailures] = useState([])
  const toastTimer = useRef(null)
  const savedRef = useRef(saved)
  const dismissedRef = useRef(dismissed)
  const refillInFlightRef = useRef(false)
  const lastSwipeRef = useRef(null)
  const [canUndo, setCanUndo] = useState(false)
  savedRef.current = saved
  dismissedRef.current = dismissed

  const notify = useCallback((message, type = 'success') => {
    window.clearTimeout(toastTimer.current)
    setToast({ message, type })
    toastTimer.current = window.setTimeout(() => setToast(null), 5000)
  }, [])

  const persist = useCallback((key, value, label) => {
    const stored = writeStored(key, value)
    setStorageFailures((current) => stored
      ? current.filter((failedKey) => failedKey !== key)
      : current.includes(key) ? current : [...current, key])
    if (!stored) {
      notify(`${label}: nie udało się zapisać zmian lokalnie. Mogą zniknąć po odświeżeniu.`, 'error')
    }
    return stored
  }, [notify])

  useEffect(() => { persist(STORAGE_KEYS.filters, filters, 'Filtry') }, [filters, persist])
  useEffect(() => { persist(STORAGE_KEYS.saved, saved, 'Zapisane oferty') }, [saved, persist])
  useEffect(() => { persist(STORAGE_KEYS.dismissed, dismissed, 'Lista pominiętych') }, [dismissed, persist])

  useEffect(() => () => window.clearTimeout(toastTimer.current), [])

  useEffect(() => {
    const controller = new AbortController()
    const loadJobs = async () => {
      refillInFlightRef.current = true
      lastSwipeRef.current = null
      setCanUndo(false)
      setLoading(true)
      setError('')
      setHasMore(false)
      const excluded = new Set([
        ...savedRef.current.map((job) => job.hash),
        ...dismissedRef.current.map((job) => job.hash),
      ])
      try {
        const response = await fetch(`${API_BASE}/jobs/search`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            city: filters.city.trim(),
            require_salary: filters.require_salary,
            blocked_tags: filters.blocked_tags,
            blocked_industries: filters.blocked_industries,
            exclude_hashes: [...excluded].filter((hash) => /^[0-9a-f]{16}$/.test(hash)),
          }),
          signal: controller.signal,
        })
        if (!response.ok) throw new Error(`Serwer odpowiedział błędem ${response.status}.`)
        const result = await response.json()
        if (!Array.isArray(result)) throw new Error('Serwer zwrócił nieprawidłową listę ofert.')
        setJobs(filterJobsForCurrentExclusions(result, savedRef.current, dismissedRef.current))
        setHasMore(hasFullJobBatch(result))
      } catch (fetchError) {
        if (fetchError.name !== 'AbortError') {
          setError(fetchError.message || 'Sprawdź połączenie z backendem.')
          setJobs([])
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
          refillInFlightRef.current = false
        }
      }
    }
    loadJobs()
    return () => {
      controller.abort()
      refillInFlightRef.current = false
    }
  }, [filters, reloadToken])

  useEffect(() => {
    if (activeTab !== 'discover' || drawerOpen || loading || error || jobs.length || !hasMore || refillInFlightRef.current) return
    refillInFlightRef.current = true
    setReloadToken((value) => value + 1)
  }, [activeTab, drawerOpen, error, hasMore, jobs.length, loading])

  useEffect(() => {
    let timer
    const stored = persist(STORAGE_KEYS.masterCv, masterCv, 'Master CV')
    setCvStatus(stored ? 'Zapisane na tym urządzeniu' : 'Nie udało się zapisać Master CV')
    if (stored && masterCv) {
      setCvStatus('Zapisuję lokalnie…')
      timer = window.setTimeout(() => setCvStatus('Zapisane na tym urządzeniu'), 450)
    }
    return () => window.clearTimeout(timer)
  }, [masterCv, persist])

  const applyFilters = useCallback((nextFilters) => {
    setFilters(normalizeFilters(nextFilters))
    setDrawerOpen(false)
  }, [])
  const closeFilterDrawer = useCallback(() => setDrawerOpen(false), [])
  const closeIntro = useCallback(() => {
    writeStored(STORAGE_KEYS.introSeen, true)
    setIntroVisible(false)
  }, [])

  const clearDismissed = useCallback(() => {
    if (lastSwipeRef.current?.action === 'dismiss') {
      lastSwipeRef.current = null
      setCanUndo(false)
    }
    dismissedRef.current = []
    setDismissed([])
    setJobs([])
    setReloadToken((value) => value + 1)
    notify('Pominięte oferty wrócą do odkrywania. Zapisane oferty pozostały bez zmian.')
  }, [notify])

  const refreshListings = useCallback(async () => {
    if (refreshing) return
    setRefreshing(true)
    try {
      const response = await fetch(`${API_BASE}/jobs/refresh`, { method: 'POST' })
      if (!response.ok) throw new Error(`Odświeżenie zakończone błędem ${response.status}.`)
      const result = await response.json()
      setReloadToken((value) => value + 1)
      const notification = formatRefreshNotification(result)
      notify(notification.message, notification.type)
    } catch (refreshError) {
      notify(refreshError.message || 'Nie udało się odświeżyć ofert.', 'error')
    } finally {
      setRefreshing(false)
    }
  }, [notify, refreshing])

  const handleSwipe = useCallback((action, job) => {
    setJobs((current) => current.filter((item) => item.hash !== job.hash))
    lastSwipeRef.current = { action, job }
    setCanUndo(true)
    if (action === 'save') {
      const nextSaved = savedRef.current.some((item) => item.hash === job.hash)
        ? savedRef.current
        : [job, ...savedRef.current]
      savedRef.current = nextSaved
      setSaved(nextSaved)
      notify('Oferta dodana do zakładki Zapisane.')
    } else {
      const firstDismissal = dismissedRef.current.length === 0
      const nextDismissed = dismissedRef.current.some((item) => item.hash === job.hash)
        ? dismissedRef.current
        : [snapshotDismissedJob(job), ...dismissedRef.current]
      dismissedRef.current = nextDismissed
      setDismissed(nextDismissed)
      if (firstDismissal) notify('Oferta trafiła do zakładki Pominięte.')
    }
  }, [notify])

  const undoLastSwipe = useCallback(() => {
    const lastSwipe = lastSwipeRef.current
    if (!lastSwipe) return
    lastSwipeRef.current = null
    setCanUndo(false)
    if (lastSwipe.action === 'save') {
      const nextSaved = savedRef.current.filter((item) => item.hash !== lastSwipe.job.hash)
      savedRef.current = nextSaved
      setSaved(nextSaved)
    } else {
      const nextDismissed = dismissedRef.current.filter((item) => item.hash !== lastSwipe.job.hash)
      dismissedRef.current = nextDismissed
      setDismissed(nextDismissed)
    }
    setJobs((current) => current.some((item) => item.hash === lastSwipe.job.hash)
      ? current
      : [lastSwipe.job, ...current])
    notify('Cofnięto ostatnią decyzję.')
  }, [notify])

  const removeSaved = useCallback((job) => {
    const nextSaved = savedRef.current.filter((item) => item.hash !== job.hash)
    savedRef.current = nextSaved
    setSaved(nextSaved)
    notify('Oferta usunięta z zapisanych.')
  }, [notify])

  const restoreDismissed = useCallback((entry) => {
    const nextDismissed = dismissedRef.current.filter((item) => item.hash !== entry.hash)
    dismissedRef.current = nextDismissed
    setDismissed(nextDismissed)

    if (!entry.title) {
      setJobs([])
      setReloadToken((value) => value + 1)
      notify('Oferta przywrócona. Pobieramy ją ponownie do talii.')
      return
    }

    const city = filters.city.trim().toLocaleLowerCase('pl-PL')
    const matchesCity = !city || entry.city?.toLocaleLowerCase('pl-PL').includes(city)
    const matchesSalary = !filters.require_salary || Boolean(entry.salary)
    const matchesBlockedTags = !entry.tags?.some((tag) => filters.blocked_tags.includes(tag))
    const matchesBlockedIndustries = !entry.industries?.some((industry) => filters.blocked_industries.includes(industry))

    if (matchesCity && matchesSalary && matchesBlockedTags && matchesBlockedIndustries) {
      setJobs((current) => current.some((item) => item.hash === entry.hash) ? current : [entry, ...current])
      notify('Oferta wróciła do talii.')
    } else {
      notify('Oferta przywrócona, ale obecne filtry nadal ją ukrywają.')
    }
  }, [filters, notify])

  const copyJobPrompt = useCallback(async (job) => {
    try {
      await copyText(buildCvPrompt(masterCv, job))
      notify(masterCv.trim()
        ? 'Prompt skopiowany. Wklej go do wybranego asystenta AI.'
        : 'Prompt skopiowany. Dodaj Master CV, aby dopasować go do swojej historii.')
    } catch {
      notify('Nie udało się skopiować promptu. Sprawdź uprawnienia schowka.', 'error')
    }
  }, [masterCv, notify])

  const dismissCount = dismissed.length
  const frontJob = jobs[0]
  const activeFilterCount = filters.blocked_tags.length + filters.blocked_industries.length
    + Number(filters.require_salary) + Number(Boolean(filters.city))

  return (
    <div className="app-shell min-h-screen">
      <header className="topbar">
        <a className="brand" href="#home" aria-label="JobSwipe — strona główna" onClick={(event) => { event.preventDefault(); setActiveTab('discover') }}>
          JobSwipe
        </a>
        <nav className="main-nav" aria-label="Główna nawigacja">
          <button className={`nav-tab ${activeTab === 'discover' ? 'active' : ''}`} type="button" aria-current={activeTab === 'discover' ? 'page' : undefined} onClick={() => setActiveTab('discover')}>
            Odkrywaj
          </button>
          <button className={`nav-tab ${activeTab === 'saved' ? 'active' : ''}`} type="button" aria-current={activeTab === 'saved' ? 'page' : undefined} onClick={() => setActiveTab('saved')}>
            Zapisane <span className="saved-count">{saved.length}</span>
          </button>
          <button className={`nav-tab ${activeTab === 'dismissed' ? 'active' : ''}`} type="button" aria-current={activeTab === 'dismissed' ? 'page' : undefined} onClick={() => setActiveTab('dismissed')}>
            Pominięte <span className="saved-count">{dismissed.length}</span>
          </button>
        </nav>
        <div className="topbar-actions">
          <span className={`privacy-status ${storageFailures.length ? 'privacy-status-warning' : ''}`}>
            {storageFailures.length ? <AlertTriangle size={14} /> : <LockKeyhole size={14} />}
            {storageFailures.length ? 'Zapis lokalny niedostępny' : 'Twoje dane są lokalnie'}
          </span>
          <button className="top-filter-button" type="button" onClick={() => setDrawerOpen(true)} aria-label="Otwórz filtry" aria-description={`Aktywne filtry: ${activeFilterCount}`} title="Filtry">
            <SlidersHorizontal size={17} aria-hidden="true" /><span className="filter-label">Filtry</span>
            {activeFilterCount > 0 && <span className="filter-count" aria-hidden="true">{activeFilterCount}</span>}
          </button>
        </div>
      </header>

      {storageFailures.length > 0 && (
        <div className="storage-warning-banner" role="alert">
          <AlertTriangle size={16} />
          Nie udało się zapisać części zmian lokalnie. Mogą zniknąć po odświeżeniu.
        </div>
      )}

      {activeTab === 'discover' ? (
        <main className="discover-layout" id="home">
          <FilterSummary filters={filters} onEdit={() => setDrawerOpen(true)} />

          <section className="discover-center" aria-label="Odkrywaj oferty pracy">
            {introVisible && <IntroCard onClose={closeIntro} onFilters={() => { closeIntro(); setDrawerOpen(true) }} />}
            <div className="deck-heading">
              <div>
                <h1>Oferty pracy</h1>
                <p>{loading ? 'Szukamy ofert…' : `W partii: ${jobs.length}${hasMore ? ' · kolejna automatycznie' : ''}`}</p>
              </div>
              <button className="refresh-button icon-button" type="button" onClick={refreshListings} disabled={refreshing} aria-label="Odśwież oferty z backendu" title="Odśwież oferty">
                <RefreshCw size={18} className={refreshing ? 'spin' : ''} />
              </button>
            </div>
            {loading ? <LoadingCard /> : frontJob ? (
              <SwipeDeck job={frontJob} onSwipe={handleSwipe} onUndo={undoLastSwipe} canUndo={canUndo} disabled={loading} />
            ) : (
              <NoJobs
                error={error}
                onRetry={() => setReloadToken((value) => value + 1)}
                onRefresh={refreshListings}
                onFilters={() => setDrawerOpen(true)}
                onResetHistory={clearDismissed}
                onUndo={undoLastSwipe}
                canUndo={canUndo}
                dismissedCount={dismissCount}
                refreshing={refreshing}
              />
            )}
          </section>

          <aside className="right-sidebar">
            {saved.length > 0 && (
              <section className="sidebar-card saved-preview-card">
                <div className="saved-preview-header"><h3>Zapisane ({saved.length})</h3><Bookmark size={17} /></div>
                <div className="saved-preview-items">
                  {saved.slice(0, 2).map((job) => <div className="saved-preview-job" key={job.hash}><span>{job.title}</span><small>{job.city}</small></div>)}
                  {saved.length > 2 && <span className="preview-more">+{saved.length - 2} więcej</span>}
                </div>
                <button className="text-button preview-open" type="button" onClick={() => setActiveTab('saved')}>Zobacz zapisane <ChevronRight size={15} /></button>
              </section>
            )}

            <MasterCvEditor id="master-cv-sidebar" value={masterCv} onChange={setMasterCv} saveStatus={cvStatus} />
            <PrivacyCard onResetHistory={clearDismissed} dismissedCount={dismissCount} storageWarning={storageFailures.length > 0} />
          </aside>
        </main>
      ) : activeTab === 'saved' ? (
        <main className="saved-page">
          <div className="saved-page-heading">
            <h1>Zapisane oferty</h1>
            <button className="button-secondary" type="button" onClick={() => setActiveTab('discover')}><ArrowLeft size={15} /> Wróć do odkrywania</button>
          </div>
          <SavedList jobs={saved} onRemove={removeSaved} onCopy={copyJobPrompt} />
        </main>
      ) : (
        <main className="saved-page">
          <div className="saved-page-heading">
            <div>
              <h1>Pominięte oferty</h1>
              <p className="page-subtitle">Nic nie znika bezpowrotnie. Przywróć ofertę, jeśli decyzja była zbyt pochopna.</p>
            </div>
            <button className="button-secondary" type="button" onClick={() => setActiveTab('discover')}><ArrowLeft size={15} /> Wróć do odkrywania</button>
          </div>
          <DismissedList jobs={dismissed} onRestore={restoreDismissed} />
        </main>
      )}

      <FilterDrawer
        open={drawerOpen}
        filters={filters}
        masterCv={masterCv}
        cvStatus={cvStatus}
        dismissedCount={dismissCount}
        onMasterCvChange={setMasterCv}
        onResetHistory={clearDismissed}
        onClose={closeFilterDrawer}
        onApply={applyFilters}
      />
      <Toast toast={toast} onClose={() => setToast(null)} />
    </div>
  )
}

export default App
