import { Component, Fragment, type ReactNode, useEffect, useRef, useState } from 'react'

/** One line naming what is empty or broken, why it matters, and the one action that helps. */
export function Notice({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="notice">
      <p className="notice-title">{title}</p>
      {children && <p className="notice-body">{children}</p>}
      {action && <div className="notice-action">{action}</div>}
    </div>
  )
}

/**
 * A part of the screen that failed to draw says so, instead of the whole page going blank
 * (2026-11-01: one bad response emptied the screen). Changing `resetKey` tries again.
 */
export class Boundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state = { error: null as Error | null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidUpdate(previous: { resetKey?: string }) {
    if (previous.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null })
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <Notice
        title="화면을 그리다 문제가 생겼습니다."
        action={
          <button type="button" className="button" onClick={() => window.location.reload()}>
            다시 불러오기
          </button>
        }
      >
        {this.state.error.message}
      </Notice>
    )
  }
}

/** A reversible action already done, with a few seconds to take it back. */
export function UndoBar({ message, onUndo, onDone }: { message: string; onUndo: () => void; onDone: () => void }) {
  useEffect(() => {
    const timer = window.setTimeout(onDone, 6000)
    return () => window.clearTimeout(timer)
  }, [onDone])
  return (
    <div className="undo" role="status">
      <span>{message}</span>
      <button type="button" className="text-button" onClick={onUndo}>
        되돌리기
      </button>
    </div>
  )
}

/** A native modal dialog shown as a side sheet; focus goes in on open and back on close. */
export function Sheet({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    const opener = document.activeElement as HTMLElement | null
    dialog?.showModal()
    return () => {
      dialog?.close()
      opener?.focus?.()
    }
  }, [])
  return (
    <dialog
      ref={ref}
      className="sheet"
      aria-label={label}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      onClick={(event) => {
        if (event.target === ref.current) onClose()
      }}
    >
      <div className="sheet-body">
        <button type="button" className="sheet-close text-button" onClick={onClose}>
          닫기
        </button>
        {children}
      </div>
    </dialog>
  )
}

/**
 * The curator's answer as text, never as HTML: paragraphs, "- " lists, **bold** and [c12] / [t1] / [p3]
 * citations. `anchor` prefixes the evidence ids so several answers on a page do not collide.
 * Citations become numbered links to the evidence list below the answer.
 */
export function AnswerText({ text, numbers, anchor = '' }: { text: string; numbers: Map<string, number>; anchor?: string }) {
  const blocks = text.split(/\n{2,}/)
  return (
    <div className="answer">
      {blocks.map((block, i) => {
        const lines = block.split('\n').filter((line) => line.trim())
        if (lines.length && lines.every((line) => /^\s*[-*] /.test(line))) {
          return (
            <ul key={i}>
              {lines.map((line, j) => (
                <li key={j}>
                  <Inline text={line.replace(/^\s*[-*] /, '')} numbers={numbers} anchor={anchor} />
                </li>
              ))}
            </ul>
          )
        }
        return (
          <p key={i}>
            {lines.map((line, j) => (
              <Fragment key={j}>
                {j > 0 && <br />}
                <Inline text={line.replace(/^#+\s*/, '')} numbers={numbers} anchor={anchor} />
              </Fragment>
            ))}
          </p>
        )
      })}
    </div>
  )
}

function Inline({ text, numbers, anchor }: { text: string; numbers: Map<string, number>; anchor: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|\[[cpt]\d+(?:\s*,\s*[cpt]\d+)*\])/g)
  return (
    <>
      {parts.map((part, i) => {
        if (part.startsWith('**') && part.endsWith('**')) return <strong key={i}>{part.slice(2, -2)}</strong>
        const refs = part.match(/^\[([cpt]\d+(?:\s*,\s*[cpt]\d+)*)\]$/)
        if (refs) {
          return (
            <sup key={i} className="cite">
              {refs[1].split(/\s*,\s*/).map((ref) =>
                numbers.has(ref) ? (
                  <a key={ref} href={`#${anchor}${ref}`} aria-label={`근거 ${numbers.get(ref)}`}>
                    {numbers.get(ref)}
                  </a>
                ) : null,
              )}
            </sup>
          )
        }
        return <Fragment key={i}>{part}</Fragment>
      })}
    </>
  )
}

/** The browser tab's title while this is shown; the earlier one comes back after. */
export function useTitle(title: string | null | undefined) {
  useEffect(() => {
    if (!title) return
    const before = document.title
    document.title = `${title} — EQA`
    return () => {
      document.title = before
    }
  }, [title])
}

/** Re-render every `ms` so relative times ("3분 전") stay true. */
export function useTick(ms: number) {
  const [, setTick] = useState(0)
  useEffect(() => {
    const timer = window.setInterval(() => setTick((n) => n + 1), ms)
    return () => window.clearInterval(timer)
  }, [ms])
}
