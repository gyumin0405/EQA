import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api'
import { daysLeftLabel, period, when } from '../format'
import { Notice, Sheet, UndoBar } from '../ui'

const REASONS: Record<string, string> = {
  period_incomplete: '기간이 확인되지 않았습니다',
  period_out_of_order: '시작일이 종료일보다 늦게 적혀 있습니다',
  ended: '이미 끝났습니다',
  period_read_from_a_picture: '기간을 그림에서 읽었습니다',
  place_unknown: '장소를 확인하지 못했습니다',
  dismissed_before: '전에 지운 전시와 같습니다',
}

export default function ExhibitionSheet({ id, onClose }: { id: number; onClose: () => void }) {
  const client = useQueryClient()
  const detail = useQuery({ queryKey: ['exhibition', id], queryFn: () => api.exhibition(id) })
  const [removed, setRemoved] = useState(false)
  const refresh = () => client.invalidateQueries({ queryKey: ['exhibitions'] })
  const reviewed = useMutation({ mutationFn: () => api.reviewed(id), onSuccess: (data) => { client.setQueryData(['exhibition', id], data); refresh() } })
  const remove = useMutation({ mutationFn: () => api.remove(id), onSuccess: () => { setRemoved(true); refresh() } })
  const restore = useMutation({ mutationFn: () => api.restore(id), onSuccess: (data) => { setRemoved(false); client.setQueryData(['exhibition', id], data); refresh() } })
  const item = detail.data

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
          <h2 translate="no">{item.title}</h2>
          {item.title_aliases.length > 0 && <p className="muted aliases">다른 출처의 제목: {item.title_aliases.join(' / ')}</p>}

          <dl className="facts">
            <dt>기간</dt>
            <dd>
              <span className="num">{period(item.start_date, item.end_date)}</span>
              {daysLeftLabel(item.days_left) && <span className="days num"> {daysLeftLabel(item.days_left)}</span>}
              {item.start_date_assumed && <span className="note">시작일은 발견한 날로 채웠습니다. 실제 시작일은 출처에서 확인하세요.</span>}
              {item.period_from_image && <span className="note">기간을 포스터에서 읽었습니다. 출처에서 확인하세요.</span>}
            </dd>
            <dt>장소</dt>
            <dd translate="no">{item.venue ?? '미확인'}</dd>
            {item.artists.length > 0 && (
              <>
                <dt>작가</dt>
                <dd>{item.artists.join(', ')}</dd>
              </>
            )}
          </dl>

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
            <p className="muted">출처에 전시 소개 글이 없습니다.</p>
          )}

          <section className="pages" aria-label="출처">
            <h3>출처</h3>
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
            <p className="muted">관람 시간과 휴관일은 방문 전에 출처에서 확인하세요.</p>
          </section>

          <div className="detail-actions">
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
          </div>
          {(reviewed.isError || remove.isError) && <p role="alert" className="error">저장하지 못했습니다. 다시 시도해 주세요.</p>}
        </article>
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
