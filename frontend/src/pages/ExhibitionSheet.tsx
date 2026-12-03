import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type Exhibition, type Place, type Reaction, type ReactionKind, type Region } from '../api'
import { dateLong, leftLabel, period, when } from '../format'
import { Notice, Sheet, UndoBar, useTitle } from '../ui'
import { useSettings } from '../settings'

const REASONS: Record<string, string> = {
  period_incomplete: '기간이 확인되지 않았습니다',
  period_out_of_order: '시작일이 종료일보다 늦게 적혀 있습니다',
  ended: '이미 끝났습니다',
  period_read_from_a_picture: '기간을 그림에서 읽었습니다',
  place_unknown: '장소를 확인하지 못했습니다',
  dismissed_before: '전에 지운 전시와 같습니다',
}

const FOUND_BY: Record<string, string> = {
  address: '전시 페이지의 주소',
  kakao: '카카오 지도',
  search: '웹 검색',
  osm: '오픈스트리트맵',
  user: '직접 정함',
  judge: 'Jev 추정',
}

/** The map opened on this exhibition's venue, in the list the exhibition is in; null when the venue has no point. */
function mapHref(item: Exhibition): string | null {
  if (!item.place || item.place.lat === null || item.status !== 'candidate') return null
  const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Seoul' }).format(new Date())
  const view = item.permanent ? 'permanent' : item.start_date && item.start_date > today ? 'upcoming' : null
  return `/map?${view ? `view=${view}&` : ''}v=${item.place.venue_id}`
}

/** The venue's address and whether it is in Seoul; unknown or guessed places can be set by hand. */
function PlaceFact({ exhibitionId, place, mapHref, onHidden }: { exhibitionId: number; place: Place; mapHref: string | null; onHidden: () => void }) {
  const client = useQueryClient()
  const [changing, setChanging] = useState(false)
  const set = useMutation({
    mutationFn: (region: Region) => api.setRegion(place.venue_id, region),
    onSuccess: (_, region) => {
      setChanging(false)
      client.invalidateQueries({ queryKey: ['exhibition', exhibitionId] })
      client.invalidateQueries({ queryKey: ['exhibitions'] })
      if (region === 'outside') onHidden()
    },
  })
  // The public demo's list is fixed: nobody places a venue there.
  const readOnly = useSettings().public
  const sure = place.region && place.region_by !== 'judge'
  const ask = !readOnly && (!sure || changing)
  return (
    <>
      {place.address && (
        <span className="note">
          {place.address_url ? (
            <a href={place.address_url} target="_blank" rel="noopener noreferrer">
              {place.address}
            </a>
          ) : (
            place.address
          )}
        </span>
      )}
      {mapHref && (
        <span className="note">
          <Link to={mapHref} className="map-link">
            지도에서 보기
          </Link>
        </span>
      )}
      {sure && !changing && (
        <span className="note">
          {place.region === 'seoul' ? '서울' : '서울 밖'} ({FOUND_BY[place.region_by ?? ''] ?? '확인'}){' '}
          {!readOnly && (
            <button type="button" className="text-button inline" onClick={() => setChanging(true)}>
              바꾸기
            </button>
          )}
        </span>
      )}
      {ask && (
        <span className="place-ask" role="group" aria-label="이 장소의 지역">
          <span className="note">{changing ? '이 장소는 어디에 있나요?' : '서울에 있는 곳인지 확인하지 못했습니다.'}</span>
          <button type="button" className="button small" disabled={set.isPending} onClick={() => set.mutate('seoul')}>
            서울
          </button>
          <button type="button" className="button small ghost" disabled={set.isPending} onClick={() => set.mutate('outside')}>
            서울 밖
          </button>
        </span>
      )}
      {set.isError && <span className="error note" role="alert">저장하지 못했습니다. ({set.error.message})</span>}
    </>
  )
}

const REACTIONS: [ReactionKind, string][] = [
  ['liked', '좋았음'],
  ['disliked', '별로'],
  ['want', '가고 싶음'],
]

/** 좋았음 · 별로 · 가고 싶음 and a line of why: taste records, kept apart from the star (docs/taste-design.md).
 * Pressing the chosen one again takes it back. */
function ReactionFact({ exhibitionId, reaction }: { exhibitionId: number; reaction: Reaction | null }) {
  const client = useQueryClient()
  const [note, setNote] = useState(reaction?.note ?? '')
  useEffect(() => setNote(reaction?.note ?? ''), [reaction?.note, reaction?.kind])
  const save = useMutation({
    mutationFn: ({ kind, note }: { kind: ReactionKind | null; note: string }) =>
      kind ? api.react(exhibitionId, kind, note) : api.unreact(exhibitionId),
    onSuccess: (data) => client.setQueryData(['exhibition', exhibitionId], data),
  })
  const kind = save.isPending ? save.variables.kind : (reaction?.kind ?? null)
  const changed = note.trim() !== (reaction?.note ?? '')
  return (
    <section className="reaction" aria-label="이 전시에 대한 내 기록">
      <div role="group" aria-label="이 전시는" className="reaction-kinds">
        {REACTIONS.map(([value, label]) => (
          <button
            key={value}
            type="button"
            className="button small ghost"
            aria-pressed={kind === value}
            disabled={save.isPending}
            onClick={() => save.mutate({ kind: kind === value ? null : value, note: note.trim() })}
          >
            {label}
          </button>
        ))}
      </div>
      {kind && (
        <form
          className="reaction-note"
          onSubmit={(event) => {
            event.preventDefault()
            if (changed) save.mutate({ kind, note: note.trim() })
          }}
        >
          <label className="note" htmlFor={`reaction-note-${exhibitionId}`}>
            왜 그런지 한 줄 (선택)
          </label>
          <input
            id={`reaction-note-${exhibitionId}`}
            value={note}
            maxLength={300}
            placeholder="예: 공간을 비워 둔 배치가 좋았다"
            onChange={(event) => setNote(event.target.value)}
          />
          <button type="submit" className="button small" disabled={!changed || save.isPending}>
            {save.isPending ? '저장하는 중…' : '저장'}
          </button>
        </form>
      )}
      {!kind && <p className="note">관심(★)과 따로, 큐레이터가 취향을 알아 가는 데 쓰입니다.</p>}
      {save.isError && <p role="alert" className="error note">저장하지 못했습니다. ({save.error.message})</p>}
    </section>
  )
}

export default function ExhibitionSheet({ id, onClose }: { id: number; onClose: () => void }) {
  const client = useQueryClient()
  const readOnly = useSettings().public
  const detail = useQuery({ queryKey: ['exhibition', id], queryFn: () => api.exhibition(id) })
  const [removed, setRemoved] = useState(false)
  const refresh = () => client.invalidateQueries({ queryKey: ['exhibitions'] })
  const reviewed = useMutation({ mutationFn: () => api.reviewed(id), onSuccess: (data) => { client.setQueryData(['exhibition', id], data); refresh() } })
  const remove = useMutation({ mutationFn: () => api.remove(id), onSuccess: () => { setRemoved(true); refresh() } })
  const restore = useMutation({ mutationFn: () => api.restore(id), onSuccess: (data) => { setRemoved(false); client.setQueryData(['exhibition', id], data); refresh() } })
  const [hidden, setHidden] = useState(false)
  const unplace = useMutation({
    mutationFn: (venueId: number) => api.setRegion(venueId, null),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ['exhibition', id] })
      refresh()
    },
  })
  const item = detail.data
  useTitle(item?.title)
  const navigate = useNavigate()
  // Starring fills the star, then goes to 관심 전시 a moment later so the fill is seen (2026-11-03).
  const star = useMutation({
    mutationFn: (on: boolean) => api.bookmark(id, on),
    onSuccess: (data, on) => {
      client.setQueryData(['exhibition', id], data)
      client.invalidateQueries({ queryKey: ['bookmarks'] })
      if (on)
        window.setTimeout(() => {
          navigate('/starred')
          window.scrollTo(0, 0)
        }, 450)
    },
  })
  const starred = star.isPending ? star.variables : item?.bookmarked
  // Opening a newly found exhibition takes its 새로 찾은 전시 mark off.
  const isNew = item?.new
  useEffect(() => {
    if (!isNew) return
    api.opened(id).then(() => {
      client.invalidateQueries({ queryKey: ['exhibitions'] })
      client.invalidateQueries({ queryKey: ['bookmarks'] })
    }, () => {})
  }, [id, isNew, client])

  return (
    <Sheet label={item?.title ?? '전시'} onClose={onClose}>
      {detail.isPending && <p className="muted">불러오는 중…</p>}
      {detail.isError && <Notice title="이 전시를 불러오지 못했습니다." action={<button type="button" className="button" onClick={() => detail.refetch()}>다시 불러오기</button>} />}
      {item && (
        <article className="detail">
          {item.poster && (
            <figure className="detail-poster">
              <img src={item.poster} alt={`${item.title} 포스터`} width={600} height={800} />
            </figure>
          )}
          <div className="detail-title">
            <h2 translate="no">{item.title}</h2>
            {!readOnly && <button
              type="button"
              className="star"
              aria-pressed={!!starred}
              aria-label={starred ? '관심 전시에서 빼기' : '관심 전시에 담기'}
              title={starred ? '관심 전시에서 빼기' : '관심 전시에 담기'}
              disabled={star.isPending}
              onClick={() => star.mutate(!item.bookmarked)}
            >
              <svg viewBox="0 0 24 24" width="28" height="28" aria-hidden="true">
                <path d="M12 2.8l2.84 5.76 6.36.92-4.6 4.49 1.09 6.33L12 17.31l-5.69 2.99 1.09-6.33-4.6-4.49 6.36-.92z" />
              </svg>
            </button>}
          </div>
          {item.title_aliases.length > 0 && <p className="muted aliases">다른 사이트의 제목: {item.title_aliases.join(' / ')}</p>}

          <dl className="facts">
            <dt>기간</dt>
            <dd>
              {item.permanent && !item.start_date ? (
                <>
                  <span>상설</span>
                  <span className="note">
                    기간이 정해지지 않은 전시라, 마지막으로 확인된 날부터 한 달({dateLong(item.end_date!)}까지) 보여 줍니다. 다시
                    확인되면 한 달이 이어집니다.
                  </span>
                </>
              ) : (
                <>
                  <span className="num">{period(item.start_date, item.end_date)}</span>
                  {item.permanent && <span className="days"> 상설</span>}
                  {!item.permanent && leftLabel(item) && <span className={`days num${item.closed_today ? ' done' : ''}`}> {leftLabel(item)}</span>}
                  {item.start_date_assumed && <span className="note">시작일은 발견한 날로 채웠습니다. 실제 시작일은 전시 페이지에서 확인하세요.</span>}
                </>
              )}
              {item.period_from_image && <span className="note">기간을 포스터에서 읽었습니다. 전시 페이지에서 확인하세요.</span>}
            </dd>
            <dt>장소</dt>
            <dd>
              <span translate="no">{item.venue ?? '미확인'}</span>
              {item.place && <PlaceFact exhibitionId={id} place={item.place} mapHref={mapHref(item)} onHidden={() => setHidden(true)} />}
            </dd>
            {item.artists.length > 0 && (
              <>
                <dt>작가</dt>
                <dd>{item.artists.join(', ')}</dd>
              </>
            )}
          </dl>

          {!readOnly && item.status === 'candidate' && <ReactionFact exhibitionId={id} reaction={item.reaction} />}

          {item.review_reasons.length > 0 && (
            <p className="review-reasons">확인이 필요한 이유: {item.review_reasons.map((r) => REASONS[r] ?? r).join(', ')}</p>
          )}

          {item.description ? (
            <div className="description">
              {item.description.split(/\n+/).filter(Boolean).map((paragraph, i) => (
                <p key={i}>{paragraph}</p>
              ))}
            </div>
          ) : (
            <p className="muted">전시 페이지에 소개 글이 없습니다.</p>
          )}

          <section className="pages" aria-label="전시 페이지">
            <h3>전시 페이지</h3>
            <ul>
              {item.pages.map((page) => (
                <li key={page.url}>
                  <a href={page.url} target="_blank" rel="noopener noreferrer">
                    {page.source}
                  </a>
                  <span className="muted"> 마지막 확인 {when(page.last_seen_at)}</span>
                </li>
              ))}
            </ul>
            <p className="muted">관람 시간과 휴관일은 방문 전에 전시 페이지에서 확인하세요.</p>
          </section>

          {!readOnly && <div className="detail-actions">
            {item.auto_registered && !item.reviewed_at && item.status === 'candidate' && (
              <button type="button" className="button" disabled={reviewed.isPending} onClick={() => reviewed.mutate()}>
                {reviewed.isPending ? '저장하는 중…' : '확인했어요'}
              </button>
            )}
            {item.status !== 'deleted' && !removed && (
              <button type="button" className="text-button" disabled={remove.isPending} onClick={() => remove.mutate()}>
                목록에서 지우기
              </button>
            )}
          </div>}
          {star.isError && <p role="alert" className="error">관심 전시를 저장하지 못했습니다. ({star.error.message})</p>}
          {(reviewed.isError || remove.isError) && <p role="alert" className="error">저장하지 못했습니다. 다시 시도해 주세요.</p>}
        </article>
      )}
      {hidden && item?.place && (
        <UndoBar
          message="서울 밖 장소로 정했습니다. 이 장소의 전시는 목록에서 빠집니다."
          onUndo={() => {
            setHidden(false)
            unplace.mutate(item.place!.venue_id)
          }}
          onDone={onClose}
        />
      )}
      {removed && (
        <UndoBar
          message="목록에서 지웠습니다. 다시 수집되어도 올라오지 않습니다."
          onUndo={() => restore.mutate()}
          onDone={onClose}
        />
      )}
    </Sheet>
  )
}
