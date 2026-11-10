import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api, type MapPlace, type View } from '../api'
import { daysLeftLabel, period } from '../format'
import { paper } from '../paper'
import { seoul, type LngLat } from '../seoul'
import { stations } from '../stations'
import { Notice } from '../ui'
import ExhibitionSheet from './ExhibitionSheet'

const VIEWS: { key: View; label: string }[] = [
  { key: 'now', label: '지금 볼 수 있음' },
  { key: 'upcoming', label: '곧 시작' },
  { key: 'permanent', label: '상설' },
]

// The drawing is in kilometres from Seoul's north-west corner, so the scale bar is plain arithmetic.
const WEST = 126.767
const NORTH = 37.6986
const KM_LNG = 88.25 // one degree of longitude at Seoul's latitude
const KM_LAT = 111.0
const WIDTH = 36.9
const HEIGHT = 30.3
const PAD = 1.2
const MAX_ZOOM = 24
const km = ([lng, lat]: LngLat): [number, number] => [(lng - WEST) * KM_LNG, (NORTH - lat) * KM_LAT]
const line = (points: LngLat[]) => points.map((p, i) => `${i ? 'L' : 'M'}${km(p).map((n) => n.toFixed(3)).join(' ')}`).join('')
const DISTRICTS = seoul.districts.map((d) => ({ name: d.name, at: km(d.at), d: d.rings.map((r) => line(r) + 'Z').join('') }))
const RIVER = seoul.river.map(line).join('')
const BAR_STEPS = [0.1, 0.2, 0.5, 1, 2, 5, 10]
// Subway stations as landmarks: the big ones from a middle zoom, the rest close up.
const STATIONS = stations.map((s) => ({ name: s.name, tier: s.tier, at: km(s.at) }))
const STATION_ZOOM = { 1: 2.4, 2: 5 }

interface Mark {
  place: MapPlace
  at: [number, number]
}
/** One circle on the map: a venue, or venues too close to tell apart at this zoom, with their exhibitions counted together. */
interface Group {
  at: [number, number]
  n: number
  members: Mark[]
}
/** Radius in screen pixels: a plain dot for one exhibition, else a circle that holds its number and grows slowly with it. */
const radius = (n: number) => (n === 1 ? 5 : Math.min(26, 7.5 + 2.4 * Math.sqrt(n)))

/**
 * Marks whose circles would overlap at this scale become one, placed at their middle (weighted by
 * exhibitions) and counted together; merging repeats until no two circles overlap. It depends on
 * the scale only, so panning never regroups, and zooming in pulls groups apart again.
 */
function gather(marks: Mark[], scale: number, small: number): Group[] {
  const groups: Group[] = marks.map((m) => ({ at: m.at, n: m.place.exhibitions.length, members: [m] }))
  for (let merged = true; merged; ) {
    merged = false
    search: for (let i = 0; i < groups.length; i++) {
      for (let j = i + 1; j < groups.length; j++) {
        const a = groups[i]
        const b = groups[j]
        const apart = Math.hypot(a.at[0] - b.at[0], a.at[1] - b.at[1]) * scale
        if (apart >= (radius(a.n) + radius(b.n)) * small * OVERLAP) continue
        const n = a.n + b.n
        groups[i] = { at: [(a.at[0] * a.n + b.at[0] * b.n) / n, (a.at[1] * a.n + b.at[1] * b.n) / n], n, members: [...a.members, ...b.members] }
        groups.splice(j, 1)
        merged = true
        break search
      }
    }
  }
  return groups
}
// Circles may touch and overlap a little before they are merged; 1 would merge at first contact.
const OVERLAP = 0.8

interface Camera {
  k: number
  x: number
  y: number
}
const HOME: Camera = { k: 1, x: WIDTH / 2, y: HEIGHT / 2 }
const clamp = (c: Camera): Camera => ({
  k: Math.min(MAX_ZOOM, Math.max(1, c.k)),
  x: Math.min(WIDTH, Math.max(0, c.x)),
  y: Math.min(HEIGHT, Math.max(0, c.y)),
})

/** Seoul drawn as 25 districts and the river, with a mark at every venue that has an exhibition in the chosen list. */
export default function SeoulMap() {
  const [params, setParams] = useSearchParams()
  const view = (VIEWS.find((v) => v.key === params.get('view'))?.key ?? 'now') as View
  const open = Number(params.get('e')) || null
  const chosen = Number(params.get('v')) || null
  const places = useQuery({ queryKey: ['exhibitions', 'map', view], queryFn: () => api.map(view) })

  const set = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params)
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    setParams(next)
  }

  const frame = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [camera, setCamera] = useState<Camera>(HOME)
  const [hover, setHover] = useState<number | null>(null)
  useEffect(() => {
    const element = frame.current
    if (!element) return
    // Measured once at once: an observer reports only when the page is next drawn, and a zoom before that would divide by zero.
    const measure = () => setSize({ w: element.clientWidth, h: element.clientHeight })
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // Pixels per kilometre: the whole city fits at zoom 1.
  const base = Math.min(size.w / (WIDTH + PAD * 2), size.h / (HEIGHT + PAD * 2)) || 1
  const scale = base * camera.k
  const left = camera.x - size.w / 2 / scale
  const top = camera.y - size.h / 2 / scale

  const zoomAt = (factor: number, px = size.w / 2, py = size.h / 2) =>
    setCamera((c) => {
      if (!size.w) return c
      const k = Math.min(MAX_ZOOM, Math.max(1, c.k * factor))
      const before = base * c.k
      const after = base * k
      // The point under the pointer stays under it.
      const wx = c.x + (px - size.w / 2) / before
      const wy = c.y + (py - size.h / 2) / before
      return clamp({ k, x: wx - (px - size.w / 2) / after, y: wy - (py - size.h / 2) / after })
    })

  // The wheel zooms the map instead of scrolling the page; React's wheel listener cannot prevent that.
  const zoomRef = useRef(zoomAt)
  zoomRef.current = zoomAt
  useEffect(() => {
    const element = frame.current
    if (!element) return
    const onWheel = (event: WheelEvent) => {
      event.preventDefault()
      const box = element.getBoundingClientRect()
      zoomRef.current(Math.exp(-event.deltaY * 0.0015), event.clientX - box.left, event.clientY - box.top)
    }
    element.addEventListener('wheel', onWheel, { passive: false })
    return () => element.removeEventListener('wheel', onWheel)
  }, [])

  const drag = useRef<{ x: number; y: number; moved: boolean } | null>(null)
  const [dragging, setDragging] = useState(false)
  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0 || (event.target as HTMLElement).closest('button')) return
    drag.current = { x: event.clientX, y: event.clientY, moved: false }
  }
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const from = drag.current
    if (!from) return
    const dx = event.clientX - from.x
    const dy = event.clientY - from.y
    if (!from.moved && Math.hypot(dx, dy) < 4) return
    if (!from.moved) {
      event.currentTarget.setPointerCapture(event.pointerId)
      setDragging(true)
      setHover(null)
    }
    drag.current = { x: event.clientX, y: event.clientY, moved: true }
    setCamera((c) => clamp({ ...c, x: c.x - dx / scale, y: c.y - dy / scale }))
  }
  const onPointerUp = () => {
    // A click that ends a drag is not a click on what lies under it.
    window.setTimeout(() => (drag.current = null), 0)
    setDragging(false)
  }

  const marks = useMemo(
    () =>
      (places.data?.places ?? [])
        .map((p) => ({ place: p, at: km([p.lng, p.lat]) }))
        // Big marks first, so a single exhibition next door is drawn on top and stays reachable.
        .sort((a, b) => b.place.exhibitions.length - a.place.exhibitions.length),
    [places.data],
  )
  const total = marks.reduce((sum, m) => sum + m.place.exhibitions.length, 0)

  const choose = (id: number | null, focusMap: boolean) => {
    set({ v: id ? String(id) : null, e: null })
    const mark = marks.find((m) => m.place.venue_id === id)
    if (!mark) return
    if (focusMap) setCamera((c) => clamp({ k: Math.max(c.k, 5), x: mark.at[0], y: mark.at[1] }))
    else document.getElementById(`place-${id}`)?.scrollIntoView({ block: 'nearest' })
  }

  // Arriving with a venue in the address (the sheet's "지도에서 보기", a kept link) opens the map on it, once.
  const arrived = useRef(false)
  useEffect(() => {
    if (arrived.current || !marks.length) return
    arrived.current = true
    const mark = marks.find((m) => m.place.venue_id === chosen)
    if (mark) setCamera(clamp({ k: 5, x: mark.at[0], y: mark.at[1] }))
  }, [marks, chosen])

  const onTabKey = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    const next = VIEWS[(index + step + VIEWS.length) % VIEWS.length]
    set({ view: next.key === 'now' ? null : next.key, v: null, e: null })
    document.getElementById(`map-tab-${next.key}`)?.focus()
  }

  const barKm = [...BAR_STEPS].reverse().find((step) => step * scale <= 140) ?? BAR_STEPS[0]
  const px = (n: number) => n / scale // a length in screen pixels, in the drawing's kilometres
  const small = Math.min(1, Math.max(0.7, size.w / 640)) // marks shrink a little on a narrow map
  const groups = useMemo(() => gather(marks, scale, small), [marks, scale, small])
  const has = (group: Group, id: number | null) => id !== null && group.members.some((m) => m.place.venue_id === id)
  const pointed = groups.find((g) => has(g, hover))
  const pointedPlace = pointed?.members.find((m) => m.place.venue_id === hover)?.place
  // The list follows the map: only venues inside the frame are listed, so moving the map to a
  // neighbourhood is how one asks what is on there. The chosen venue stays listed wherever the map goes.
  const right = left + size.w / scale
  const bottom = top + size.h / scale
  const inView = new Set(
    marks.filter((m) => !size.w || (m.at[0] >= left && m.at[0] <= right && m.at[1] >= top && m.at[1] <= bottom)).map((m) => m.place.venue_id),
  )
  const listed = (places.data?.places ?? []).filter((place) => inView.has(place.venue_id) || place.venue_id === chosen)
  const partial = inView.size < marks.length
  const seen = marks.reduce((sum, m) => sum + (inView.has(m.place.venue_id) ? m.place.exhibitions.length : 0), 0)

  return (
    <section className="map-page" aria-labelledby="map-title">
      <div className="page-head">
        <h1 id="map-title">지도</h1>
        <div className="toolbar">
          <div role="tablist" aria-label="보기" className="tabs">
            {VIEWS.map((v, i) => (
              <button
                key={v.key}
                id={`map-tab-${v.key}`}
                type="button"
                role="tab"
                aria-selected={view === v.key}
                aria-controls="map-panel"
                tabIndex={view === v.key ? 0 : -1}
                onClick={() => set({ view: v.key === 'now' ? null : v.key, v: null, e: null })}
                onKeyDown={(event) => onTabKey(event, i)}
              >
                {v.label}
                {places.data && <span className="count num">{places.data.counts[v.key]}</span>}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div id="map-panel" role="tabpanel" aria-labelledby={`map-tab-${view}`} aria-busy={places.isPending} className="map-layout">
        <div
          ref={frame}
          className={`map-frame${dragging ? ' dragging' : ''}`}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onDoubleClick={(event) => {
            if ((event.target as HTMLElement).closest('button')) return
            const box = event.currentTarget.getBoundingClientRect()
            zoomAt(2, event.clientX - box.left, event.clientY - box.top)
          }}
        >
          {size.w > 0 && (
            <svg viewBox={`${left} ${top} ${size.w / scale} ${size.h / scale}`} width={size.w} height={size.h} role="img" aria-label={`서울 지도. 전시가 있는 장소 ${marks.length}곳. 장소는 옆 목록에서 고를 수 있습니다.`}>
              <g className="land">
                {DISTRICTS.map((d) => (
                  <path key={d.name} d={d.d} />
                ))}
              </g>
              <path className="river" d={RIVER} />
              <g className="district-names" aria-hidden="true" fontSize={px(Math.max(9.5, (camera.k < 2 ? 11 : 13) * small))}>
                {DISTRICTS.map((d) => (
                  <text key={d.name} x={d.at[0]} y={d.at[1]}>
                    {d.name}
                  </text>
                ))}
              </g>
              <g className="stations" aria-hidden="true" fontSize={px(11 * small)}>
                {STATIONS.filter((s) => camera.k >= STATION_ZOOM[s.tier]).map((s) => (
                  <g key={s.name} transform={`translate(${s.at[0]} ${s.at[1]})`}>
                    <rect x={px(-3)} y={px(-3)} width={px(6)} height={px(6)} strokeWidth={px(1.5)} />
                    <text x={px(7)} dy="0.35em" strokeWidth={px(3)}>
                      {s.name}
                    </text>
                  </g>
                ))}
              </g>
              <g aria-hidden="true">
                {/* The chosen or pointed mark is drawn last, on top of its neighbours. */}
                {[...groups.filter((g) => !has(g, chosen) && !has(g, hover)), ...groups.filter((g) => has(g, chosen) || has(g, hover))].map((group) => {
                  const first = group.members[0].place
                  const alone = group.members.length === 1
                  return (
                    <g
                      key={`${first.venue_id}-${group.members.length}`}
                      className={`mark${has(group, chosen) || has(group, hover) ? ' active' : ''}`}
                      transform={`translate(${group.at[0]} ${group.at[1]})`}
                      onPointerEnter={() => !drag.current?.moved && setHover(first.venue_id)}
                      onPointerLeave={() => setHover(null)}
                      onClick={() => {
                        if (drag.current?.moved) return
                        // A venue is chosen; a group is opened by zooming in on it until it comes apart.
                        if (alone || camera.k >= MAX_ZOOM) choose(first.venue_id === chosen ? null : first.venue_id, false)
                        else setCamera((c) => clamp({ k: c.k * 2.5, x: group.at[0], y: group.at[1] }))
                      }}
                    >
                      <circle className="hit" r={px(Math.max(14, radius(group.n) * small))} />
                      <circle className="dot" r={px(radius(group.n) * small)} strokeWidth={px(2 * small)} />
                      {group.n > 1 && (
                        <text fontSize={px((group.n > 99 ? 11 : 12) * small)} dy="0.36em">
                          {group.n}
                        </text>
                      )}
                    </g>
                  )
                })}
              </g>
            </svg>
          )}

          {pointed && pointedPlace && (
            <p className="map-tip" style={{ left: (pointed.at[0] - left) * scale, top: (pointed.at[1] - top) * scale - radius(pointed.n) * small }} translate="no">
              {pointedPlace.name}
              {pointed.members.length > 1 ? ` 외 ${pointed.members.length - 1}곳` : ''}
              {pointed.members.length > 1 ? <span>전시 {pointed.n}개. 누르면 가까이 봅니다</span> : pointed.n === 1 && <span>{pointedPlace.exhibitions[0].title}</span>}
            </p>
          )}

          <p className="scale-bar num" aria-label={`축척: 막대 길이가 ${barKm < 1 ? `${barKm * 1000}미터` : `${barKm}킬로미터`}`}>
            <span style={{ width: barKm * scale }} />
            {barKm < 1 ? `${barKm * 1000} m` : `${barKm} km`}
          </p>

          <div className="map-zoom">
            <button type="button" aria-label="크게 보기" disabled={camera.k >= MAX_ZOOM} onClick={() => zoomAt(1.8)}>
              +
            </button>
            <button type="button" aria-label="작게 보기" disabled={camera.k <= 1} onClick={() => zoomAt(1 / 1.8)}>
              −
            </button>
            <button type="button" className="whole" disabled={camera.k === 1 && camera.x === HOME.x && camera.y === HOME.y} onClick={() => setCamera(HOME)}>
              서울 전체
            </button>
          </div>
        </div>

        <div className="map-side">
          {places.isPending && (
            <div aria-label="불러오는 중…">
              {Array.from({ length: 8 }, (_, i) => (
                <span key={i} className="bone row" />
              ))}
            </div>
          )}
          {places.isError && (
            <Notice
              title="지도에 올릴 전시를 불러오지 못했습니다."
              action={
                <button type="button" className="button" onClick={() => places.refetch()}>
                  다시 불러오기
                </button>
              }
            >
              앱 서버가 꺼져 있거나 예전 버전일 수 있습니다. ({places.error.message})
            </Notice>
          )}
          {places.isSuccess && marks.length === 0 && (
            <Notice title="지도에 올릴 전시가 없습니다." action={<Link to="/spaces">관심 공간 확인하기</Link>}>
              {places.data.unplaced > 0 ? `전시 ${places.data.unplaced}개는 장소의 위치를 몰라 지도에 없습니다.` : '이 목록에 전시가 없습니다.'}
            </Notice>
          )}
          {places.isSuccess && marks.length > 0 && (
            <>
              <p className="map-count" aria-live="polite">
                {partial ? '지도에 보이는 ' : ''}
                <span className="num">{partial ? inView.size : marks.length}</span>곳, 전시 <span className="num">{partial ? seen : total}</span>개
                {partial && (
                  <span className="note">
                    서울 전체는 <span className="num">{marks.length}</span>곳, 전시 <span className="num">{total}</span>개입니다.{' '}
                    <button type="button" className="text-button inline" onClick={() => setCamera(HOME)}>
                      서울 전체 보기
                    </button>
                  </span>
                )}
                {!partial && places.data.unplaced > 0 && (
                  <span className="note">
                    위치를 모르는 장소의 전시 <span className="num">{places.data.unplaced}</span>개는 지도에 없습니다. <Link to={view === 'now' ? '/' : `/?view=${view}`}>전체 목록</Link>
                  </span>
                )}
              </p>
              {listed.length === 0 && <p className="place-none">지도의 이 범위에는 전시가 없습니다. 지도를 옮기거나 작게 보면 목록이 채워집니다.</p>}
              <ul className="place-list">
                {listed.map((place) => (
                  <PlaceRow
                    key={place.venue_id}
                    place={place}
                    open={place.venue_id === chosen}
                    onToggle={() => choose(place.venue_id === chosen ? null : place.venue_id, true)}
                    onHover={setHover}
                    hrefFor={(id) => {
                      const next = new URLSearchParams(params)
                      next.set('e', String(id))
                      return `?${next}`
                    }}
                    onOpen={(id) => set({ e: String(id) })}
                  />
                ))}
              </ul>
            </>
          )}
        </div>
      </div>

      {open && <ExhibitionSheet id={open} onClose={() => set({ e: null })} />}
    </section>
  )
}

function PlaceRow({
  place,
  open,
  onToggle,
  onHover,
  hrefFor,
  onOpen,
}: {
  place: MapPlace
  open: boolean
  onToggle: () => void
  onHover: (id: number | null) => void
  hrefFor: (id: number) => string
  onOpen: (id: number) => void
}) {
  return (
    <li id={`place-${place.venue_id}`} className={open ? 'open' : undefined} onPointerEnter={() => onHover(place.venue_id)} onPointerLeave={() => onHover(null)}>
      <button type="button" className="place-head" aria-expanded={open} onClick={onToggle}>
        <span className="place-name" translate="no">
          {place.name}
        </span>
        <span className="place-n num">{place.exhibitions.length}</span>
      </button>
      {open && (
        <div className="place-body">
          {place.address && <p className="note">{place.address}</p>}
          <ul>
            {place.exhibitions.map((item) => {
              const left = item.permanent ? '상설' : daysLeftLabel(item.days_left)
              return (
                <li key={item.id}>
                  <a
                    href={hrefFor(item.id)}
                    onClick={(event) => {
                      if (event.metaKey || event.ctrlKey || event.shiftKey) return
                      event.preventDefault()
                      onOpen(item.id)
                    }}
                  >
                    <span className="thumb">
                      {item.poster ? <img src={item.poster} alt="" width={60} height={80} loading="lazy" decoding="async" /> : <span style={paper(item.id)} />}
                    </span>
                    <span className="place-text">
                      <span className="place-title" translate="no">
                        {item.title}
                      </span>
                      <span className="place-when">
                        {item.permanent ? '상설 전시' : period(item.start_date, item.end_date)}
                        {left && !item.permanent && <span className={`num${item.days_left !== null && item.days_left <= 7 ? ' soon' : ''}`}>{left}</span>}
                      </span>
                    </span>
                  </a>
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </li>
  )
}
