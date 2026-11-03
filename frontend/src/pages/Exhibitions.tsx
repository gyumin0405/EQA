import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api, type Card, type View } from '../api'
import { daysLeftLabel, period } from '../format'
import { paper } from '../paper'
import { Notice } from '../ui'
import ExhibitionSheet from './ExhibitionSheet'

const VIEWS: { key: View; label: string; hint: string }[] = [
  { key: 'now', label: '지금 볼 수 있음', hint: '끝나는 날이 가까운 순서' },
  { key: 'upcoming', label: '곧 시작', hint: '여는 날이 가까운 순서' },
  { key: 'permanent', label: '상설', hint: '기간이 정해지지 않은 상설·상시 전시. 확인된 날부터 한 달씩 보여 줍니다' },
  { key: 'review', label: '확인 필요', hint: '기간이나 장소를 확인하지 못해 목록에 올리지 않은 전시' },
]
const EAGER = 6

export default function Exhibitions() {
  const [params, setParams] = useSearchParams()
  const view = (VIEWS.find((v) => v.key === params.get('view'))?.key ?? 'now') as View
  const q = params.get('q') ?? ''
  // What is typed is searched only on Enter (2026-11-01: searching on every key was restless).
  const [draft, setDraft] = useState(q)
  useEffect(() => setDraft(q), [q])
  const open = Number(params.get('e')) || null
  const search = useRef<HTMLInputElement>(null)
  const list = useQuery({ queryKey: ['exhibitions', view], queryFn: () => api.exhibitions(view) })

  const set = (changes: Record<string, string | null>, replace = false) => {
    const next = new URLSearchParams(params)
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    setParams(next, { replace })
  }

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      const typing = (event.target as HTMLElement).closest('input, textarea, select, dialog')
      if (event.key === '/' && !typing) {
        event.preventDefault()
        search.current?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const items = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const all = list.data?.items ?? []
    return needle ? all.filter((x) => `${x.title} ${x.venue ?? ''}`.toLowerCase().includes(needle)) : all
  }, [list.data, q])

  const onTabKey = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    const next = VIEWS[(index + step + VIEWS.length) % VIEWS.length]
    set({ view: next.key === 'now' ? null : next.key, e: null })
    document.getElementById(`tab-${next.key}`)?.focus()
  }

  return (
    <section className="exhibitions" aria-labelledby="exhibitions-title">
      <div className="page-head">
        <h1 id="exhibitions-title">전시</h1>
        <div className="toolbar">
          <div role="tablist" aria-label="보기" className="tabs">
            {VIEWS.map((v, i) => (
              <button
                key={v.key}
                id={`tab-${v.key}`}
                type="button"
                role="tab"
                aria-selected={view === v.key}
                aria-controls="exhibition-grid"
                tabIndex={view === v.key ? 0 : -1}
                title={v.hint}
                onClick={() => set({ view: v.key === 'now' ? null : v.key, e: null })}
                onKeyDown={(event) => onTabKey(event, i)}
              >
                {v.label}
                {list.data && <span className="count num">{list.data.counts[v.key]}</span>}
              </button>
            ))}
          </div>
          <form
            className="search"
            role="search"
            onSubmit={(event) => {
              event.preventDefault()
              set({ q: draft.trim() || null })
            }}
          >
            <label>
              <span className="visually-hidden">제목이나 장소로 찾기 (Enter)</span>
              <input
                ref={search}
                type="search"
                name="q"
                autoComplete="off"
                enterKeyHint="search"
                placeholder="제목이나 장소"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
              />
            </label>
          </form>
        </div>
      </div>

      <div id="exhibition-grid" role="tabpanel" aria-labelledby={`tab-${view}`} aria-busy={list.isPending}>
        {list.isPending && <GridSkeleton />}
        {list.isError && (
          <Notice
            title="전시 목록을 불러오지 못했습니다."
            action={
              <button type="button" className="button" onClick={() => list.refetch()}>
                다시 불러오기
              </button>
            }
          >
            앱 서버가 꺼져 있을 수 있습니다. ({list.error.message})
          </Notice>
        )}
        {list.isSuccess && items.length === 0 && q && (
          <Notice title={`‘${q}’에 맞는 전시가 없습니다.`} action={<button type="button" className="text-button" onClick={() => set({ q: null })}>검색어 지우기</button>}>
            제목과 장소에서만 찾습니다. 주제로 찾으려면 큐레이터에게 물어보세요.
          </Notice>
        )}
        {list.isSuccess && items.length === 0 && !q && (
          <Notice
            title={view === 'review' ? '확인할 전시가 없습니다.' : view === 'permanent' ? '상설 전시가 없습니다.' : '아직 이 목록에 전시가 없습니다.'}
            action={view === 'review' ? undefined : <Link to="/spaces">관심 공간 확인하기</Link>}
          >
            {view === 'review' ? '기간과 장소가 확인된 전시는 바로 목록에 올라갑니다.' : '관심 공간을 확인하면 새 전시가 이곳에 모입니다.'}
          </Notice>
        )}
        {items.length > 0 && (
          <>
            <p className="result-count" aria-live="polite">
              <span className="num">{items.length}</span>개
            </p>
            <ul className="grid">
              {items.map((item, i) => (
                <PosterCard key={item.id} item={item} eager={i < EAGER} href={hrefWith(params, item.id)} onOpen={() => set({ e: String(item.id) })} />
              ))}
            </ul>
          </>
        )}
      </div>

      {open && <ExhibitionSheet id={open} onClose={() => set({ e: null })} />}
    </section>
  )
}

export function hrefWith(params: URLSearchParams, id: number) {
  const next = new URLSearchParams(params)
  next.set('e', String(id))
  return `?${next}`
}

export function PosterCard({ item, eager, href, onOpen }: { item: Card; eager: boolean; href: string; onOpen: () => void }) {
  const [loaded, setLoaded] = useState(false)
  const left = item.permanent ? '상설' : daysLeftLabel(item.days_left)
  return (
    <li className="card">
      <a
        href={href}
        onClick={(event) => {
          if (event.metaKey || event.ctrlKey || event.shiftKey) return
          event.preventDefault()
          onOpen()
        }}
      >
        <span className="mat">
          {item.poster ? (
            <img
              src={item.poster}
              alt=""
              width={300}
              height={400}
              loading={eager ? 'eager' : 'lazy'}
              fetchPriority={eager ? 'high' : 'auto'}
              decoding="async"
              data-loaded={loaded}
              onLoad={() => setLoaded(true)}
            />
          ) : (
            <span className="no-poster" aria-hidden="true" style={paper(item.id)}>
              {item.title}
            </span>
          )}
        </span>
        {item.new && <span className="new-mark">새로 찾은 전시</span>}
        <span className="card-title" title={item.title} translate="no">
          {item.title}
        </span>
      </a>
      <span className="label">
        <span className="venue" translate="no" title={item.venue ?? undefined}>
          {item.venue ?? '장소 미확인'}
        </span>
        {left && (
          <span
            className={`days num${!item.permanent && item.days_left !== null && item.days_left <= 7 ? ' soon' : ''}`}
            title={item.permanent ? '상설 전시' : period(item.start_date, item.end_date)}
          >
            {left}
          </span>
        )}
      </span>
    </li>
  )
}

export function GridSkeleton() {
  return (
    <ul className="grid" aria-label="불러오는 중…">
      {Array.from({ length: 12 }, (_, i) => (
        <li key={i} className="card skeleton">
          <span className="mat" />
          <span className="bone" />
          <span className="bone short" />
        </li>
      ))}
    </ul>
  )
}
