import { useCallback, useMemo, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type Message, type RunEvent } from '../api'
import { when } from '../format'
import { AnswerText, Notice, UndoBar } from '../ui'
import ExhibitionSheet from './ExhibitionSheet'

const EXAMPLES = [
  '이번 주에 끝나는 전시 중 놓치면 아쉬운 걸 골라줘',
  '도시와 사라지는 장소를 다루는 전시가 있어?',
  '조용하고 명상적인 회화를 볼 수 있는 곳은?',
]

const DOING: Record<string, string> = {
  mcp__curator__search_exhibitions: '전시 소개 글을 찾는 중…',
  mcp__curator__list_exhibitions: '날짜로 전시를 훑는 중…',
  mcp__curator__get_exhibition: '한 전시를 자세히 읽는 중…',
}

export default function Curator() {
  const { threadId } = useParams()
  const current = Number(threadId) || null
  const navigate = useNavigate()
  const client = useQueryClient()
  const [params, setParams] = useSearchParams()
  const open = Number(params.get('e')) || null

  const threads = useQuery({ queryKey: ['threads'], queryFn: api.threads })
  const thread = useQuery({
    queryKey: ['thread', current],
    queryFn: () => api.thread(current!),
    enabled: current !== null,
    // While the last word is the user's, the answer is on its way.
    refetchInterval: (query) => (query.state.data?.messages.at(-1)?.role === 'user' ? 1500 : false),
  })
  const last = thread.data?.messages.at(-1)
  const waiting = last?.role === 'user'
  // The run answering the last question, kept on the question itself (survives a reload).
  const pendingRun = waiting ? (last?.run_id ?? null) : null
  const run = useQuery({
    queryKey: ['run', pendingRun],
    queryFn: () => api.run(pendingRun!),
    enabled: waiting && pendingRun !== null,
    refetchInterval: 1500,
  })

  // Deleting a question: gone from the list at once, with a few seconds to undo (2026-11-01).
  const [removed, setRemoved] = useState<number | null>(null)
  const remove = useMutation({
    mutationFn: (id: number) => api.deleteThread(id),
    onSuccess: (_, id) => {
      setRemoved(id)
      client.invalidateQueries({ queryKey: ['threads'] })
      if (id === current) navigate('/curator')
    },
  })
  const unremove = useMutation({
    mutationFn: (id: number) => api.restoreThread(id),
    onSuccess: () => {
      setRemoved(null)
      client.invalidateQueries({ queryKey: ['threads'] })
    },
  })

  const stop = useMutation({
    mutationFn: (runId: number) => api.stopRun(runId),
    onSettled: () => client.invalidateQueries({ queryKey: ['thread', current] }),
  })

  const clearRemoved = useCallback(() => setRemoved(null), [])

  const ask = useMutation({
    mutationFn: (question: string) => (current ? api.followUp(current, question) : api.ask(question)),
    onSuccess: ({ thread_id }) => {
      client.invalidateQueries({ queryKey: ['threads'] })
      client.invalidateQueries({ queryKey: ['thread', thread_id] })
      if (thread_id !== current) navigate(`/curator/${thread_id}`)
    },
  })

  return (
    <section className="curator" aria-labelledby="curator-title">
      <div className="page-head">
        <h1 id="curator-title">큐레이터</h1>
        <p className="muted">목록에 담긴 전시의 소개 글을 근거로 답합니다.</p>
      </div>
      <div className="curator-layout">
        <nav className="threads" aria-label="대화">
          <Link to="/curator" className={`new-thread${current ? '' : ' current'}`}>
            새 질문
          </Link>
          {threads.isPending && <p className="muted">불러오는 중…</p>}
          {threads.isError && <p className="error">대화 목록을 불러오지 못했습니다.</p>}
          <ul>
            {threads.data?.map((t) => (
              <li key={t.id}>
                <Link to={`/curator/${t.id}`} aria-current={t.id === current ? 'page' : undefined} title={t.title}>
                  <span className="thread-title">{t.title}</span>
                  <span className="muted thread-when">{when(t.updated_at)}</span>
                </Link>
                <button
                  type="button"
                  className="thread-delete"
                  aria-label={`'${t.title}' 질문 지우기`}
                  title="지우기"
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(t.id)}
                >
                  <svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true">
                    <path d="M2 2l8 8M10 2l-8 8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="square" />
                  </svg>
                </button>
              </li>
            ))}
          </ul>
        </nav>

        <div className="conversation">
          {current === null && (
            <div className="examples">
              <p>예를 들어 이렇게 물어볼 수 있습니다.</p>
              {/* Plain text: clicking an example must not send it (2026-11-01, the user). */}
              <ul>
                {EXAMPLES.map((example) => (
                  <li key={example}>{example}</li>
                ))}
              </ul>
            </div>
          )}
          {current !== null && thread.isPending && <p className="muted">불러오는 중…</p>}
          {thread.isError && <Notice title="이 대화를 불러오지 못했습니다." action={<Link to="/curator">새 질문</Link>} />}
          {thread.data?.messages.map((message) =>
            message.role === 'user' ? (
              <h2 key={message.id} className="question">
                {message.text}
              </h2>
            ) : (
              <Answer key={message.id} message={message} onOpen={(id) => setParams({ e: String(id) })} />
            ),
          )}
          {waiting && <Progress events={run.data?.events ?? []} />}
          <Composer
            busy={ask.isPending || waiting}
            onAsk={(q) => ask.mutate(q)}
            onStop={pendingRun !== null && !stop.isPending ? () => stop.mutate(pendingRun) : undefined}
            stopping={stop.isPending}
            followUp={current !== null}
          />
          {stop.isError && <p role="alert" className="error">멈추지 못했습니다. ({stop.error.message})</p>}
          {ask.isError && <p role="alert" className="error">질문을 보내지 못했습니다. ({ask.error.message})</p>}
        </div>
      </div>
      {removed !== null && (
        <div className="undo-float">
          <UndoBar message="질문을 지웠습니다." onUndo={() => unremove.mutate(removed)} onDone={clearRemoved} />
        </div>
      )}
      {remove.isError && <p role="alert" className="error">지우지 못했습니다. ({remove.error.message})</p>}
      {open && (
        <ExhibitionSheet
          id={open}
          onClose={() => {
            params.delete('e')
            setParams(params)
          }}
        />
      )}
    </section>
  )
}

function Answer({ message, onOpen }: { message: Message; onOpen: (id: number) => void }) {
  const numbers = useMemo(() => new Map(message.citations.map((c, i) => [c.id, i + 1])), [message.citations])
  return (
    <article className="reply">
      <AnswerText text={message.text} numbers={numbers} />
      {message.citations.length > 0 && (
        <section className="evidence" aria-label="근거">
          <h3>근거</h3>
          <ol>
            {message.citations.map((c) => (
              <li key={c.id} id={c.id}>
                <button type="button" className="text-button evidence-title" onClick={() => onOpen(c.exhibition_id)} translate="no">
                  {c.title}
                </button>
                <blockquote>{c.passage}</blockquote>
              </li>
            ))}
          </ol>
        </section>
      )}
    </article>
  )
}

function Progress({ events }: { events: RunEvent[] }) {
  const steps = events.filter((e) => e.type === 'tool.started' && e.tool && DOING[e.tool])
  const last = steps.at(-1)
  return (
    <div className="progress" role="status" aria-live="polite">
      <p>{last ? DOING[last.tool!] : '질문을 읽는 중…'}</p>
      {steps.length > 1 && <p className="muted num">자료를 {steps.length}번 살폈습니다.</p>}
    </div>
  )
}

function Composer({
  busy,
  onAsk,
  onStop,
  stopping,
  followUp,
}: {
  busy: boolean
  onAsk: (q: string) => void
  onStop?: () => void
  stopping: boolean
  followUp: boolean
}) {
  const [text, setText] = useState('')
  const box = useRef<HTMLTextAreaElement>(null)
  const submit = (event?: FormEvent) => {
    event?.preventDefault()
    const question = text.trim()
    if (!question || busy) return
    onAsk(question)
    setText('')
  }
  return (
    <form className="composer" onSubmit={submit}>
      <label htmlFor="question">{followUp ? '이어서 묻기' : '질문'}</label>
      <textarea
        id="question"
        ref={box}
        name="question"
        rows={2}
        value={text}
        placeholder={followUp ? '그중 지금 바로 볼 수 있는 건?…' : '주제, 작가, 기간으로 물어보세요…'}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) submit(event)
        }}
      />
      {busy ? (
        <button type="button" className="button stop" disabled={!onStop} onClick={onStop}>
          {stopping ? '멈추는 중…' : '정지'}
        </button>
      ) : (
        <button type="submit" className="button">
          보내기
        </button>
      )}
    </form>
  )
}
