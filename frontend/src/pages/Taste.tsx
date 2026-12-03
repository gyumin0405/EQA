import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type Principle, type TastePage, type TasteSignal, type TasteSummary } from '../api'
import { dateLong, when } from '../format'
import { Notice, UndoBar } from '../ui'

const KIND: Record<TasteSignal['kind'], string> = {
  interest: '관심 ★',
  liked: '좋았음',
  disliked: '별로',
  want: '가고 싶음',
  note: '메모',
}

type Undo = { what: 'principle' | 'note' | 'claim'; id: number }

const UNDO_TEXT: Record<Undo['what'], string> = {
  principle: '원칙을 지웠습니다.',
  note: '메모를 지웠습니다.',
  claim: '요약에서 뺐습니다.',
}

/** A stored UTC time as its day in Seoul (YYYY-MM-DD). */
const seoulDay = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Seoul' })

/** One page for taste (docs/taste-design.md): principles the user writes, which always win, then
 * the records the agent will summarise from — stars, reactions on exhibitions, free notes. */
export default function Taste() {
  const client = useQueryClient()
  // While Hermes writes the summary, look again every few seconds.
  const page = useQuery({ queryKey: ['taste'], queryFn: api.taste, refetchInterval: (q) => (q.state.data?.summary.running ? 3000 : false) })
  const [undo, setUndo] = useState<Undo | null>(null)
  const done = (data: TastePage) => client.setQueryData(['taste'], data)
  const restore = useMutation({
    mutationFn: (u: Undo) =>
      u.what === 'principle' ? api.restorePrinciple(u.id) : u.what === 'note' ? api.restoreNote(u.id) : api.unreject(u.id),
    onSuccess: (data) => {
      setUndo(null)
      done(data)
    },
  })

  return (
    <section className="taste" aria-labelledby="taste-title">
      <div className="page-head">
        <h1 id="taste-title">취향</h1>
        <p>
          <a className="text-button inline" href="/api/taste/export.md" download="eqa-taste.md">
            Markdown으로 내보내기
          </a>
        </p>
      </div>

      {page.isPending && <p className="muted">불러오는 중…</p>}
      {page.isError && (
        <Notice
          title="취향을 불러오지 못했습니다."
          action={
            <button type="button" className="button" onClick={() => page.refetch()}>
              다시 불러오기
            </button>
          }
        >
          앱 서버가 꺼져 있을 수 있습니다. ({page.error.message})
        </Notice>
      )}
      {page.isSuccess && (
        // Two columns: what the user decided (principles, kept in view) beside what the records taught.
        <div className="taste-layout">
          <aside className="taste-side">
            <Principles items={page.data.principles} onDone={done} onDeleted={(id) => setUndo({ what: 'principle', id })} />
          </aside>
          <div className="taste-main">
            <Summary
              summary={page.data.summary}
              onDone={done}
              onRefresh={() => page.refetch()}
              onRejected={(id) => setUndo({ what: 'claim', id })}
            />
            <Records items={page.data.signals} onDone={done} onDeleted={(id) => setUndo({ what: 'note', id })} />
          </div>
        </div>
      )}

      {undo && (
        <UndoBar
          key={`${undo.what}-${undo.id}`}
          message={UNDO_TEXT[undo.what]}
          onUndo={() => restore.mutate(undo)}
          onDone={() => setUndo(null)}
        />
      )}
    </section>
  )
}

/** What Hermes made of the records. Every claim names its records; the user can delete a claim (undo
 * puts it back for a moment), take it as a principle, or go back to the summary before. */
function Summary({
  summary,
  onDone,
  onRefresh,
  onRejected,
}: {
  summary: TasteSummary
  onDone: (d: TastePage) => void
  onRefresh: () => void
  onRejected: (rejectionId: number) => void
}) {
  const refresh = useMutation({ mutationFn: api.refreshSummary, onSuccess: onRefresh })
  const revert = useMutation({ mutationFn: api.revertSummary, onSuccess: onDone })
  const reject = useMutation({
    mutationFn: api.rejectClaim,
    onSuccess: (data) => {
      onDone(data)
      onRejected(data.rejection_id)
    },
  })
  const adopt = useMutation({ mutationFn: api.claimToPrinciple, onSuccess: onDone })
  const busy = refresh.isPending || revert.isPending || reject.isPending || adopt.isPending
  const short = summary.min_records - summary.records
  const error = refresh.error ?? revert.error ?? reject.error ?? adopt.error
  return (
    <section className="taste-block" aria-labelledby="summary-title" aria-busy={summary.running}>
      <div className="taste-head">
        <h2 id="summary-title">요약</h2>
        <span className="row-actions">
          {summary.can_revert && (
            <button type="button" className="text-button" disabled={busy || summary.running} onClick={() => revert.mutate()}>
              이전 요약으로
            </button>
          )}
          <button
            type="button"
            className="button small ghost"
            disabled={busy || summary.running || summary.records === 0}
            onClick={() => refresh.mutate()}
          >
            지금 다시 정리
          </button>
        </span>
      </div>
      <p className="taste-lead">
        {summary.created_at
          ? `Hermes가 기록을 읽고 ${when(summary.created_at)} 정리했습니다. 그 뒤 바뀐 기록은 ${summary.pending_changes}개, `
          : 'Hermes가 기록을 읽고 씁니다. '}
        새 기록이 {summary.refresh_after}개 쌓이면 저절로 다시 씁니다.
      </p>

      {summary.running && (
        <p className="summary-running" role="status">
          요약을 쓰는 중…
        </p>
      )}
      {!summary.running && summary.claims.length === 0 && (
        <p className="muted">
          {short > 0
            ? `기록이 ${short}개 더 쌓이면 요약을 씁니다.`
            : summary.created_at
              ? '요약에 남은 주장이 없습니다.'
              : '아직 요약이 없습니다.'}
        </p>
      )}
      {summary.claims.length > 0 && (
        <ul className="claims">
          {summary.claims.map((claim) => (
            <li key={claim.id}>
              <p className="claim-text">
                {claim.text}
                {claim.new && <span className="claim-new">새로</span>}
              </p>
              <div className="claim-foot">
                <p className="claim-basis note">
                  근거:{' '}
                  {claim.evidence.map((e, i) => (
                    <span key={e.id}>
                      {i > 0 && ', '}
                      {KIND[e.kind]}{' '}
                      {e.kind === 'note' ? (
                        `“${e.note}”`
                      ) : e.exhibition_id ? (
                        <Link to={`/?e=${e.exhibition_id}`} translate="no">
                          {e.title}
                        </Link>
                      ) : (
                        <span translate="no">{e.title ?? '지워진 전시'}</span>
                      )}
                    </span>
                  ))}
                </p>
                <span className="row-actions quiet">
                  <button type="button" className="text-button" disabled={busy} onClick={() => adopt.mutate(claim.id)}>
                    원칙으로
                  </button>
                  <button type="button" className="text-button" disabled={busy} onClick={() => reject.mutate(claim.id)}>
                    빼기
                  </button>
                </span>
              </div>
            </li>
          ))}
        </ul>
      )}
      {summary.dropped.length > 0 && (
        <p className="note">이번에 빠진 주장: {summary.dropped.join(' / ')}</p>
      )}

      {error && (
        <p role="alert" className="error note">
          처리하지 못했습니다. ({error.message})
        </p>
      )}
    </section>
  )
}

function Principles({ items, onDone, onDeleted }: { items: Principle[]; onDone: (d: TastePage) => void; onDeleted: (id: number) => void }) {
  const [text, setText] = useState('')
  const add = useMutation({
    mutationFn: () => api.addPrinciple(text),
    onSuccess: (data) => {
      setText('')
      onDone(data)
    },
  })
  const order = useMutation({ mutationFn: api.orderPrinciples, onSuccess: onDone })
  const move = (index: number, by: number) => {
    const ids = items.map((p) => p.id)
    ;[ids[index], ids[index + by]] = [ids[index + by], ids[index]]
    order.mutate(ids)
  }
  return (
    <section className="taste-block" aria-labelledby="principles-title">
      <h2 id="principles-title">
        원칙 {items.length > 0 && <span className="taste-count num">{items.length}</span>}
      </h2>
      <p className="taste-lead">큐레이터가 꼭 지킬 것. 위에 있을수록 먼저 봅니다.</p>
      {items.length > 0 && (
        <ol className="principles">
          {items.map((p, i) => (
            <PrincipleRow
              key={p.id}
              item={p}
              first={i === 0}
              last={i === items.length - 1}
              busy={order.isPending}
              onMove={(by) => move(i, by)}
              onDone={onDone}
              onDeleted={onDeleted}
            />
          ))}
        </ol>
      )}
      <form
        className="taste-add"
        onSubmit={(event) => {
          event.preventDefault()
          if (text.trim()) add.mutate()
        }}
      >
        <label className="note" htmlFor="principle-new">
          새 원칙
        </label>
        <input
          id="principle-new"
          value={text}
          maxLength={300}
          placeholder="예: 대형 몰입형 미디어아트는 빼 줘"
          onChange={(event) => setText(event.target.value)}
        />
        <button type="submit" className="button small" disabled={!text.trim() || add.isPending}>
          더하기
        </button>
      </form>
      {(add.isError || order.isError) && (
        <p role="alert" className="error note">
          저장하지 못했습니다. ({(add.error ?? order.error)?.message})
        </p>
      )}
    </section>
  )
}

function PrincipleRow({
  item,
  first,
  last,
  busy,
  onMove,
  onDone,
  onDeleted,
}: {
  item: Principle
  first: boolean
  last: boolean
  busy: boolean
  onMove: (by: number) => void
  onDone: (d: TastePage) => void
  onDeleted: (id: number) => void
}) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(item.text)
  const save = useMutation({
    mutationFn: () => api.updatePrinciple(item.id, text),
    onSuccess: (data) => {
      setEditing(false)
      onDone(data)
    },
  })
  const remove = useMutation({
    mutationFn: () => api.deletePrinciple(item.id),
    onSuccess: (data) => {
      onDone(data)
      onDeleted(item.id)
    },
  })
  if (editing)
    return (
      <li>
        <form
          className="taste-add"
          onSubmit={(event) => {
            event.preventDefault()
            if (text.trim()) save.mutate()
          }}
        >
          <label className="visually-hidden" htmlFor={`principle-${item.id}`}>
            원칙 고치기
          </label>
          <input id={`principle-${item.id}`} value={text} maxLength={300} autoFocus onChange={(event) => setText(event.target.value)} />
          <span className="row-actions">
            <button type="submit" className="button small" disabled={!text.trim() || save.isPending}>
              저장
            </button>
            <button
              type="button"
              className="text-button"
              onClick={() => {
                setText(item.text)
                setEditing(false)
              }}
            >
              취소
            </button>
          </span>
        </form>
        {save.isError && <p role="alert" className="error note">저장하지 못했습니다. ({save.error.message})</p>}
      </li>
    )
  return (
    <li>
      <span className="principle-text">{item.text}</span>
      <span className="row-actions quiet">
        <button type="button" className="text-button" aria-label={`위로: ${item.text}`} disabled={first || busy} onClick={() => onMove(-1)}>
          ↑
        </button>
        <button type="button" className="text-button" aria-label={`아래로: ${item.text}`} disabled={last || busy} onClick={() => onMove(1)}>
          ↓
        </button>
        <button type="button" className="text-button" onClick={() => setEditing(true)}>
          고치기
        </button>
        <button type="button" className="text-button" disabled={remove.isPending} onClick={() => remove.mutate()}>
          지우기
        </button>
      </span>
    </li>
  )
}

function Records({ items, onDone, onDeleted }: { items: TasteSignal[]; onDone: (d: TastePage) => void; onDeleted: (id: number) => void }) {
  const [text, setText] = useState('')
  const add = useMutation({
    mutationFn: () => api.addNote(text),
    onSuccess: (data) => {
      setText('')
      onDone(data)
    },
  })
  const remove = useMutation({
    mutationFn: (id: number) => api.deleteNote(id),
    onSuccess: (data, id) => {
      onDone(data)
      onDeleted(id)
    },
  })
  // Stars already have their own screen (관심 전시); here only what the user said in words or as a
  // judgement. Stars still count as records for the summary.
  const stars = items.filter((s) => s.kind === 'interest').length
  const shown = items.filter((s) => s.kind !== 'interest')
  return (
    <section className="taste-block" aria-labelledby="records-title">
      <h2 id="records-title">
        메모와 반응 {shown.length > 0 && <span className="taste-count num">{shown.length}</span>}
      </h2>
      <form
        className="taste-add"
        onSubmit={(event) => {
          event.preventDefault()
          if (text.trim()) add.mutate()
        }}
      >
        <label className="note" htmlFor="note-new">
          이런 전시가 좋다 (특정 전시 없이)
        </label>
        <input
          id="note-new"
          value={text}
          maxLength={300}
          placeholder="예: 빛과 그림자를 쓰는 설치가 좋다"
          onChange={(event) => setText(event.target.value)}
        />
        <button type="submit" className="button small" disabled={!text.trim() || add.isPending}>
          남기기
        </button>
      </form>
      {(add.isError || remove.isError) && (
        <p role="alert" className="error note">
          저장하지 못했습니다. ({(add.error ?? remove.error)?.message})
        </p>
      )}
      {shown.length === 0 ? (
        <p className="taste-lead">아직 메모와 반응이 없습니다. 전시를 열어 좋았음, 별로, 가고 싶음을 남길 수 있습니다.</p>
      ) : (
        <ul className="records">
          {shown.map((s) => (
            <li key={s.id}>
              <span className="record-kind">{KIND[s.kind]}</span>
              <span className="record-body">
                {s.kind === 'note' ? (
                  <span>{s.note}</span>
                ) : (
                  <>
                    {s.exhibition_id ? (
                      <Link to={`/?e=${s.exhibition_id}`} translate="no">
                        {s.title}
                      </Link>
                    ) : (
                      <span translate="no">{s.title ?? '지워진 전시'}</span>
                    )}
                    {s.venue && <span className="record-sub">{s.venue}</span>}
                    {s.note && <span className="record-note">“{s.note}”</span>}
                  </>
                )}
              </span>
              <span className="record-meta quiet">
                <span className="muted num">{dateLong(seoulDay.format(new Date(s.created_at)))}</span>
                {s.kind === 'note' && (
                  <button type="button" className="text-button" disabled={remove.isPending} onClick={() => remove.mutate(s.id)}>
                    지우기
                  </button>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="taste-lead">
        반응은 전시를 열어 바꿉니다.
        {stars > 0 && (
          <>
            {' '}
            별표한 전시 {stars}개는{' '}
            <Link className="text-button inline" to="/starred">
              관심 전시
            </Link>
            에서 봅니다.
          </>
        )}
      </p>
    </section>
  )
}
