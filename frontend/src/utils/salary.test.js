import { describe, expect, it } from 'vitest'
import { formatSalaryLabel } from './salary'

describe('formatSalaryLabel', () => {
  it('keeps an explicit pay period unchanged', () => {
    expect(formatSalaryLabel({ display_label: '30 zł/h', period: 'hour' })).toBe('30 zł/h')
    expect(formatSalaryLabel({ display_label: '4 500 zł/mies.', period: 'month' })).toBe('4 500 zł/mies.')
  })

  it('adds the inferred period when the source label is ambiguous', () => {
    expect(formatSalaryLabel({ display_label: '38 zł', period: 'hour' })).toBe('38 zł/h')
    expect(formatSalaryLabel({ display_label: '4 500–5 500 zł', period: 'month' })).toBe('4 500–5 500 zł/mies.')
  })

  it('falls back to numeric bounds and empty labels', () => {
    expect(formatSalaryLabel({ minimum: 30, maximum: 35, period: 'hour' })).toBe('30–35/h')
    expect(formatSalaryLabel(null)).toBe('')
  })
})
