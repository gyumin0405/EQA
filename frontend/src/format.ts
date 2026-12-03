const day = new Intl.DateTimeFormat('ko-KR', { month: 'numeric', day: 'numeric', timeZone: 'Asia/Seoul' })
const dayYear = new Intl.DateTimeFormat('ko-KR', { year: 'numeric', month: 'numeric', day: 'numeric', timeZone: 'Asia/Seoul' })
const moment = new Intl.DateTimeFormat('ko-KR', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Seoul' })
const relative = new Intl.RelativeTimeFormat('ko-KR', { numeric: 'auto' })

// YYYY-MM-DD from the API is a Seoul calendar day; noon keeps it on that day in any zone.
const asDay = (iso: string) => new Date(`${iso}T12:00:00+09:00`)

export function period(start: string | null, end: string | null): string {
  const thisYear = new Date().getFullYear()
  const show = (iso: string) => (asDay(iso).getFullYear() === thisYear ? day : dayYear).format(asDay(iso))
  if (start && end) return `${show(start)} – ${show(end)}`
  if (end) return `${show(end)}까지`
  if (start) return `${show(start)}부터`
  return '기간 미확인'
}

export function dateLong(iso: string): string {
  return dayYear.format(asDay(iso))
}

/** What the days-left place says for a card; after closing time on the last day, that it is over. */
export function leftLabel(item: { days_left: number | null; permanent: boolean; closed_today?: boolean }): string | null {
  if (item.permanent) return '상설'
  if (item.closed_today) return '오늘 끝남'
  return daysLeftLabel(item.days_left)
}

/** Red for the last week, unless it is already over for today. */
export function isSoon(item: { days_left: number | null; permanent: boolean; closed_today?: boolean }): boolean {
  return !item.permanent && !item.closed_today && item.days_left !== null && item.days_left <= 7
}

export function daysLeftLabel(days: number | null): string | null {
  if (days === null) return null
  if (days === 0) return '오늘 종료'
  if (days < 0) return '종료'
  return `D-${days}`
}

export function when(iso: string | null): string {
  if (!iso) return '아직 없음'
  const seconds = (new Date(iso).getTime() - Date.now()) / 1000
  const steps: [Intl.RelativeTimeFormatUnit, number][] = [['day', 86400], ['hour', 3600], ['minute', 60]]
  for (const [unit, size] of steps) {
    if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit)
  }
  return '방금'
}

export function exact(iso: string | null): string | undefined {
  return iso ? moment.format(new Date(iso)) : undefined
}

export function elapsed(fromIso: string): string {
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(fromIso).getTime()) / 60000))
  return minutes < 1 ? '방금 시작' : `${minutes}분째`
}
