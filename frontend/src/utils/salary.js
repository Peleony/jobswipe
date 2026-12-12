export function formatSalaryLabel(salary) {
  if (!salary) return ''
  const label = salary.display_label || [salary.minimum, salary.maximum].filter((value) => value != null).join('–')
  if (!label) return ''
  if (/(?:\/|\bh\b|godz|mies\.?|miesiąc|miesiac|hour|month)/i.test(label)) return label
  if (salary.period === 'hour') return `${label}/h`
  if (salary.period === 'month') return `${label}/mies.`
  return label
}
