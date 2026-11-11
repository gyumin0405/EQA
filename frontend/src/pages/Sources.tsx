import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type Run, type RunEvent, type Source } from '../api'
import { elapsed, exact, when } from '../format'
import { Notice, useTick } from '../ui'

const KIND: Record<Source['kind'], string> = { portal: '포털', venue_site: '공간' }
// Plain words for what the agent does (2026-11-01: '학습'·'수리' did not say what happens).
const STATUS: Record<Source['status'], string> = {
  new: '새로 추가',
  learning: '읽는 법 익히는 중',
  active: '정상',
  broken: '탐색 실패',
  paused: '멈춤',
}
// How often the agent looks at a source again on its own (2026-11-01, the user picks it).
const EVERY: [number, string][] = [
  [1, '매일'],
  [3, '3일마다'],
  [7, '1주마다'],
  [14, '2주마다'],
  [30, '한 달마다'],
]
const RUN_KIND: Record<string, string> = { learn: '읽는 법 익히는 중', repair: '읽는 법 고치는 중' }

type CheckResult = Awaited<ReturnType<typeof api.check>>

export default function Sources() {
  const client = useQueryClient()
  const [params, setParams] = useSearchParams()
  const watching = Number(params.get('run')) || null
  const [results, setResults] = useState<Record<number, CheckResult | { failed: string }>>({})
  useTick(30_000)

  const sources = useQuery({ queryKey: ['sources'], queryFn: api.sources, refetchInterval: 5000 })
  const runs = useQuery({ queryKey: ['runs'], queryFn: api.activeRuns, refetchInterval: 3000 })
  const refresh = () => {
    client.invalidateQueries({ queryKey: ['sources'] })
    client.invalidateQueries({ queryKey: ['runs'] })
  }

  // A finished check shows how the count changed, "22 (+2)", for a few seconds instead of a line of
  // timings (2026-11-03); new exhibitions carry a 새로 찾은 전시 mark on the grid until opened.
  const [added, setAdded] = useState<Record<number, number>>({})
  const timers = useRef<Record<number, number>>({})
  useEffect(() => () => Object.values(timers.current).forEach((t) => window.clearTimeout(t)), [])
  const flash = (id: number, delta: number) => {
    setAdded((all) => ({ ...all, [id]: delta }))
    window.clearTimeout(timers.current[id])
    timers.current[id] = window.setTimeout(() => setAdded((all) => without(all, id)), 5000)
  }
  const check = useMutation({
    mutationFn: (id: number) => api.check(id),
    onMutate: (id) => setResults((all) => without(all, id)),
    onSuccess: async (result, id) => {
      client.invalidateQueries({ queryKey: ['runs'] })
      if (result.repair_run) setParams({ run: String(result.repair_run) })
      if (result.new) {
        client.invalidateQueries({ queryKey: ['exhibitions'] })
        client.invalidateQueries({ queryKey: ['bookmarks'] })
      }
      await client.refetchQueries({ queryKey: ['sources'] })
      if (result.ok) flash(id, result.added ?? 0)
      else setResults((all) => ({ ...all, [id]: result }))
    },
    onError: (error, id) => setResults((all) => ({ ...all, [id]: { failed: error.message } })),
  })
  const schedule = useMutation({
    mutationFn: ({ id, days }: { id: number; days: number }) => api.setSchedule(id, days),
    onSuccess: refresh,
  })
  const agent = useMutation({
    mutationFn: (id: number) => api.retry(id),
    onSuccess: ({ run_id }) => {
      refresh()
      setParams({ run: String(run_id) })
    },
  })

  return (
    <section className="sources" aria-labelledby="sources-title">
      <div className="page-head">
        <h1 id="sources-title">관심 공간</h1>
        <p className="muted">새 전시 소식을 받아 보는 곳입니다. 전시 페이지를 등록해두면 에이전트가 빠르게 확인합니다.</p>
      </div>

      <AddSource onAdded={refresh} />

      {runs.data && runs.data.length > 0 && (
        <ul className="run-banner" role="status">
          {runs.data.map((run) => (
            <RunLine key={run.id} run={run} onWatch={() => setParams({ run: String(run.id) })} />
          ))}
        </ul>
      )}

      {sources.isPending && <TableSkeleton />}
      {sources.isError && (
        <Notice
          title="관심 공간 목록을 불러오지 못했습니다."
          action={
            <button type="button" className="button" onClick={() => sources.refetch()}>
              다시 불러오기
            </button>
          }
        >
          앱 서버가 꺼져 있을 수 있습니다. ({sources.error.message})
        </Notice>
      )}
      {sources.isSuccess && sources.data.length === 0 && (
        <Notice title="아직 관심 공간이 없습니다.">위 칸에 전시 목록이 있는 페이지 주소를 넣으면 에이전트가 읽는 법을 배웁니다.</Notice>
      )}
      {sources.isSuccess && sources.data.length > 0 && (
        <div className="table-wrap">
          {/* Fixed columns: a row's changing text (탐색 중…, 방금) must not move the others.
              The schedule column takes the slack (2026-11-01). */}
          <table className="fixed">
            <colgroup>
              <col className="w-name" />
              <col className="w-kind" />
              <col className="w-status" />
              <col className="w-count" />
              <col className="w-when" />
              <col />
              <col className="w-actions" />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">이름</th>
                <th scope="col">종류</th>
                <th scope="col">상태</th>
                <th scope="col" className="num">전시</th>
                <th scope="col">마지막 탐색</th>
                <th scope="col" className="end">탐색 주기</th>
                <th scope="col">
                  <span className="visually-hidden">동작</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {sources.data.map((source) => (
                <SourceRow
                  key={source.id}
                  source={source}
                  result={results[source.id]}
                  added={added[source.id]}
                  checking={check.isPending && check.variables === source.id}
                  starting={agent.isPending && agent.variables === source.id}
                  onCheck={() => check.mutate(source.id)}
                  onRetry={() => agent.mutate(source.id)}
                  onSchedule={(days) => schedule.mutate({ id: source.id, days })}
                  onWatch={(run) => setParams({ run: String(run) })}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {schedule.isError && <p role="alert" className="error">탐색 주기를 바꾸지 못했습니다. ({schedule.error.message})</p>}
      {agent.isError && <p role="alert" className="error">에이전트를 시작하지 못했습니다. ({agent.error.message})</p>}

      {watching && <RunLog id={watching} onClose={() => setParams({})} onEnded={refresh} />}
    </section>
  )
}

function without<T>(all: Record<number, T>, id: number) {
  const rest = { ...all }
  delete rest[id]
  return rest
}

function SourceRow({
  source,
  result,
  added,
  checking,
  starting,
  onCheck,
  onRetry,
  onSchedule,
  onWatch,
}: {
  source: Source
  result?: CheckResult | { failed: string }
  added?: number
  checking: boolean
  starting: boolean
  onCheck: () => void
  onRetry: () => void
  onSchedule: (days: number) => void
  onWatch: (run: number) => void
}) {
  const busy = source.active_run !== null
  const learned = source.skill_name !== null
  // Learning and repairing start on their own; this shows only when that work failed.
  const failed = !busy && (source.status === 'broken' || !learned)
  return (
    <>
      <tr>
        <th scope="row">
          <a href={source.url} target="_blank" rel="noopener noreferrer" translate="no" title={source.name}>
            {source.name}
          </a>
        </th>
        <td>{KIND[source.kind]}</td>
        <td>
          <span className={`status status-${source.status}`}>{STATUS[source.status]}</span>
          {source.last_error && source.status === 'broken' && (
            <span className="muted status-why" title={source.last_error}>
              {source.last_error}
            </span>
          )}
        </td>
        <td className="num">
          {source.exhibitions}
          {added !== undefined && (
            <span className={`delta${added === 0 ? ' none' : ''}`} role="status" title={added === 0 ? '새로 찾은 전시가 없습니다' : `새로 찾은 전시 ${added}건`}>
              ({added >= 0 ? '+' : '−'}
              {Math.abs(added)})<span className="visually-hidden">{added === 0 ? ' 새 전시 없음' : ' 새 전시'}</span>
            </span>
          )}
        </td>
        <td title={exact(source.last_fast_at)}>{when(source.last_fast_at)}</td>
        <td className="end">
          <select
            className="every"
            aria-label={`${source.name} 탐색 주기`}
            value={source.schedule_days}
            onChange={(event) => onSchedule(Number(event.target.value))}
          >
            {/* A period set some other way still shows as itself. */}
            {!EVERY.some(([days]) => days === source.schedule_days) && <option value={source.schedule_days}>{source.schedule_days}일마다</option>}
            {EVERY.map(([days, label]) => (
              <option key={days} value={days}>
                {label}
              </option>
            ))}
          </select>
        </td>
        <td className="actions">
          {busy && (
            <button type="button" className="box-button" onClick={() => onWatch(source.active_run!)}>
              작업 보기
            </button>
          )}
          {!busy && learned && source.status !== 'broken' && (
            <button type="button" className="box-button" aria-disabled={checking || undefined} onClick={() => !checking && onCheck()}>
              {checking ? '탐색 중…' : '탐색'}
            </button>
          )}
          {failed && (
            <button type="button" className="box-button" disabled={starting} onClick={onRetry}>
              다시 시도
            </button>
          )}
        </td>
      </tr>
      {result && (
        <tr className="result-row">
          <td colSpan={7}>
            <CheckLine result={result} />
          </td>
        </tr>
      )}
    </>
  )
}

function CheckLine({ result }: { result: CheckResult | { failed: string } }) {
  if ('failed' in result) return <p className="error" role="alert">탐색하지 못했습니다. ({result.failed})</p>
  if (result.busy) return <p className="muted">이미 탐색하는 중입니다.</p>
  if (!result.ok)
    return (
      <p className="error">
        {result.repair_run ? '사이트를 읽지 못해 에이전트가 읽는 법을 고치고 있습니다.' : '사이트를 읽지 못했습니다.'} ({result.error})
      </p>
    )
  return null
}

function RunLine({ run, onWatch }: { run: Run; onWatch: () => void }) {
  return (
    <li>
      <span>
        {RUN_KIND[run.kind] ?? run.kind}: <span translate="no">{run.source_name}</span>
      </span>
      <span className="muted num">
        {run.status === 'queued' ? '차례를 기다리는 중' : `${elapsed(run.started_at)}, 도구 ${run.tool_calls}회`}
      </span>
      <button type="button" className="text-button" onClick={onWatch}>
        보기
      </button>
    </li>
  )
}

function AddSource({ onAdded }: { onAdded: () => void }) {
  const [url, setUrl] = useState('')
  const [name, setName] = useState('')
  const [kind, setKind] = useState<Source['kind']>('portal')
  const add = useMutation({
    mutationFn: () => api.addSource({ url: url.trim(), name: name.trim(), kind }),
    onSuccess: () => {
      setUrl('')
      setName('')
      onAdded()
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (url.trim() && name.trim()) add.mutate()
  }
  return (
    <form className="add-source" onSubmit={submit} aria-label="관심 공간 추가">
      <div className="field grow">
        <label htmlFor="source-url">전시 목록 페이지 주소</label>
        <input
          id="source-url"
          name="url"
          type="url"
          inputMode="url"
          autoComplete="off"
          spellCheck={false}
          required
          placeholder="https://example.org/exhibitions…"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor="source-name">이름</label>
        <input id="source-name" name="name" autoComplete="off" required placeholder="예: 아트선재센터…" value={name} onChange={(event) => setName(event.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="source-kind">종류</label>
        <select id="source-kind" name="kind" value={kind} onChange={(event) => setKind(event.target.value as Source['kind'])}>
          <option value="portal">포털 (여러 공간의 전시)</option>
          <option value="venue_site">공간 (한 곳의 전시)</option>
        </select>
      </div>
      <button type="submit" className="button" disabled={add.isPending}>
        {add.isPending ? '추가하는 중…' : '추가'}
      </button>
      {add.isError && (
        <p className="error field-error" role="alert">
          추가하지 못했습니다. 주소를 확인해 주세요. ({add.error.message})
        </p>
      )}
    </form>
  )
}

const TOOL: Record<string, string> = {
  skill_view: '스킬 읽기',
  skill_manage: '스킬 관리',
  terminal: '터미널',
  read_file: '파일 읽기',
  write_file: '파일 쓰기',
  patch: '파일 고치기',
  browser_exec: '브라우저',
  web_extract: '페이지 읽기',
  mcp__eqa__test_site_script: '스크립트 시험',
  mcp__eqa__register_skill: '스킬 등록',
  mcp__eqa__save_exhibition: '전시 저장',
  mcp__eqa__judge_posters: '포스터 판정',
  mcp__eqa__list_saved: '저장 목록',
}
const END: Record<string, string> = { completed: '끝났습니다.', failed: '실패했습니다.', stopped: '멈췄습니다.' }

/** The agent's run as it happens: one line per tool call, streamed over SSE. */
function RunLog({ id, onClose, onEnded }: { id: number; onClose: () => void; onEnded: () => void }) {
  const [events, setEvents] = useState<RunEvent[]>([])
  const [ended, setEnded] = useState<string | null>(null)
  const [lost, setLost] = useState(false)
  const box = useRef<HTMLOListElement>(null)
  const follow = useRef(true)
  const stop = useMutation({ mutationFn: () => api.stopRun(id) })

  useEffect(() => {
    setEvents([])
    setEnded(null)
    setLost(false)
    const source = new EventSource(`/api/runs/${id}/events`)
    source.onmessage = (message) => {
      const event: RunEvent = JSON.parse(message.data)
      setEvents((all) => [...all, event])
    }
    source.addEventListener('end', (message) => {
      setEnded(JSON.parse((message as MessageEvent).data).status ?? 'completed')
      source.close()
      onEnded()
    })
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) setLost(true)
    }
    return () => source.close()
    // onEnded is a fresh closure each render; the stream only depends on the run.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  useEffect(() => {
    const list = box.current
    if (list && follow.current) list.scrollTop = list.scrollHeight
  }, [events])

  const calls = events.filter((e) => e.type === 'tool.started')
  return (
    <section className="run-log" aria-labelledby="run-log-title">
      <div className="run-log-head">
        <h2 id="run-log-title">
          실행 기록 <span className="num muted">#{id}</span>
        </h2>
        <span className="muted num">도구 {calls.length}회</span>
        {!ended && (
          <button type="button" className="text-button" disabled={stop.isPending || stop.isSuccess} onClick={() => stop.mutate()}>
            {stop.isSuccess ? '멈추는 중…' : '멈추기'}
          </button>
        )}
        <button type="button" className="text-button" onClick={onClose}>
          닫기
        </button>
      </div>
      <ol
        ref={box}
        className="log"
        role="log"
        aria-live="polite"
        onScroll={(event) => {
          const list = event.currentTarget
          follow.current = list.scrollHeight - list.scrollTop - list.clientHeight < 24
        }}
      >
        {events.length === 0 && !ended && <li className="muted">기록을 기다리는 중…</li>}
        {calls.map((event) => (
          <li key={event.seq}>
            <span className="num muted t">{formatT(event.t)}</span>
            <span className="tool">{event.tool ? TOOL[event.tool] ?? event.tool : ''}</span>
            <span className="what" title={event.text ?? undefined}>
              {event.text}
            </span>
          </li>
        ))}
      </ol>
      {ended && <p role="status">{END[ended] ?? ended}</p>}
      {lost && !ended && <p className="error">기록 연결이 끊겼습니다. 닫았다가 다시 열어 보세요.</p>}
      {stop.isError && <p className="error" role="alert">멈추지 못했습니다. ({stop.error.message})</p>}
    </section>
  )
}

function formatT(seconds: number) {
  const s = Math.floor(seconds)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

function TableSkeleton() {
  return (
    <div className="table-wrap" aria-label="불러오는 중…">
      {Array.from({ length: 6 }, (_, i) => (
        <span key={i} className="bone row" />
      ))}
    </div>
  )
}
