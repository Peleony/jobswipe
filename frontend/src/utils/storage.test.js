import { describe, expect, it } from 'vitest'
import { DEFAULT_FILTERS, normalizeDismissedHashes, normalizeDismissedJobs, normalizeFilters, normalizeSavedJobs, readStored, snapshotDismissedJob, writeStored } from './storage'

function failingStorage() {
  return {
    getItem() { throw new Error('blocked') },
    setItem() { throw new Error('quota') },
  }
}

describe('local state storage', () => {
  it('safely returns the fallback for invalid JSON and unavailable storage', () => {
    const storage = { getItem: () => '{broken' }
    expect(readStored('jobswipe.saved.v1', [], storage)).toEqual([])
    expect(readStored('jobswipe.filters.v1', DEFAULT_FILTERS, failingStorage())).toEqual(DEFAULT_FILTERS)
    expect(writeStored('jobswipe.saved.v1', [], failingStorage())).toBe(false)
    expect(writeStored('jobswipe.saved.v1', [], {})).toBe(false)
  })

  it('persists a versioned value when storage is available', () => {
    const values = new Map()
    const storage = { setItem: (key, value) => values.set(key, value) }
    expect(writeStored('jobswipe.filters.v1', { city: 'Łódź' }, storage)).toBe(true)
    expect(JSON.parse(values.get('jobswipe.filters.v1'))).toEqual({ city: 'Łódź' })
  })

  it('normalizes filter state and retains the sensible defaults', () => {
    expect(normalizeFilters({ city: 'Łódź', require_salary: false })).toEqual({
      city: 'Łódź',
      blocked_tags: ['kat_d', 'kat_c', 'prowizja_scam'],
      blocked_industries: [],
      require_salary: false,
    })
  })

  it('discards malformed saved snapshots and dismissal identifiers', () => {
    expect(normalizeSavedJobs(['bad', { hash: 'x' }, { hash: 'h', title: 'Praca', company: 'Firma', city: 'Łódź', url: 'https://example.org' }])).toHaveLength(1)
    expect(normalizeDismissedHashes(['abc', 4, null])).toEqual(['abc'])
  })

  it('keeps reviewable dismissal snapshots and migrates legacy hashes', () => {
    const legacy = { hash: 'legacy' }
    const detailed = { hash: 'detail', title: 'Barista', company: 'Kawiarnia', city: 'Kraków' }
    expect(normalizeDismissedJobs(['legacy', detailed, 4, null])).toEqual([legacy, detailed])

    const snapshot = snapshotDismissedJob({
      ...detailed,
      url: 'https://example.org/oferta',
      source: 'Test',
      summary: 'Praca w kawiarni',
      description: 'Pełny opis oferty',
      tags: ['gastro'],
      industries: ['gastro'],
      salary: { display_label: '30 zł/h' },
    })
    expect(snapshot).toMatchObject({ ...detailed, url: 'https://example.org/oferta', summary: 'Praca w kawiarni' })
    expect(snapshot.description).toBe('Pełny opis oferty')
    expect(snapshot.dismissedAt).toEqual(expect.any(String))
  })
})
