// The backend's API (backend/eqa/web.py, views.py). Types mirror its JSON.

export type View = 'now' | 'upcoming' | 'permanent' | 'review'

export interface Card {
  id: number
  title: string
  venue: string | null
  start_date: string | null
  end_date: string | null
  days_left: number | null
  poster: string | null
  auto_registered: boolean
  review_reasons: string[]
  permanent: boolean
  bookmarked: boolean
  /** Found by a check and not opened yet. */
  new: boolean
  /** Its last day is today and it is past closing time. */
  closed_today: boolean
}

/** A venue with a point on the map and its exhibitions in one list. */
export interface MapPlace {
  venue_id: number
  name: string
  address: string | null
  lat: number
  lng: number
  exhibitions: Card[]
}

export interface Exhibition extends Card {
  status: 'proposed' | 'candidate' | 'deleted'
  artists: string[]
  title_aliases: string[]
  description: string
  start_date_assumed: boolean
  period_from_image: boolean
  reviewed_at: string | null
  pages: { url: string; source: string; last_seen_at: string }[]
  place: Place | null
  /** The user's 좋았음 | 별로 | 가고 싶음 with a line of why (a taste record), or null. */
  reaction: Reaction | null
}

export type ReactionKind = 'liked' | 'disliked' | 'want'

export interface Reaction {
  kind: ReactionKind
  note: string
  at: string
}

/** A principle the user wrote on the taste page; it outranks the agent's summary. */
export interface Principle {
  id: number
  text: string
  ord: number
  created_at: string
  updated_at: string
}

/** A taste record: a star (interest), a reaction on an exhibition, or a free note. */
export interface TasteSignal {
  id: number
  exhibition_id: number | null
  title: string | null
  venue: string | null
  kind: 'interest' | ReactionKind | 'note'
  note: string
  origin: 'star' | 'sheet' | 'chat' | 'page'
  created_at: string
}

/** One line of the agent's taste summary, with the records it rests on. */
export interface TasteClaim {
  id: string
  text: string
  basis: number[]
  /** Not in the summary before this one. */
  new: boolean
  evidence: { id: number; kind: TasteSignal['kind']; title: string | null; note: string; exhibition_id: number | null }[]
}

export interface TasteSummary {
  claims: TasteClaim[]
  created_at: string | null
  run_id: number | null
  /** Claims of the summary before that this one no longer has. */
  dropped: string[]
  can_revert: boolean
  /** Hermes is writing a new one now. */
  running: boolean
  /** Records added or withdrawn since this summary; at refresh_after it is written again. */
  pending_changes: number
  refresh_after: number
  min_records: number
  records: number
}

export interface TastePage {
  principles: Principle[]
  summary: TasteSummary
  signals: TasteSignal[]
}

export type Region = 'seoul' | 'outside'

/** Where the venue is and how that was decided: an address in the text, a map, a web search, the user, or (old) Jev. */
export interface Place {
  venue_id: number
  region: Region | null
  region_by: 'address' | 'kakao' | 'search' | 'osm' | 'user' | 'judge' | null
  address: string | null
  address_url: string | null
  /** The venue's point on the map, when one is known. */
  lat: number | null
  lng: number | null
}

export interface Source {
  id: number
  kind: 'portal' | 'venue_site'
  url: string
  name: string
  status: 'new' | 'learning' | 'active' | 'broken' | 'paused'
  skill_name: string | null
  schedule_days: number
  last_fast_at: string | null
  last_error: string | null
  exhibitions: number
  active_run: number | null
}

export interface Run {
  id: number
  kind: 'learn' | 'repair' | 'fast' | 'curate'
  source_id: number | null
  source_name?: string
  status: 'queued' | 'running' | 'completed' | 'failed' | 'stopped'
  started_at: string
  ended_at: string | null
  tool_calls: number
  error: string | null
}

export interface RunEvent {
  seq: number
  t: number
  type: string
  tool: string | null
  text: string | null
}

/** A passage of an exhibition's text [c12], or the user's taste [p3]/[t1] the answer leaned on.
 * Answers saved before taste citations have no kind (passages). */
export type Citation =
  | { id: string; kind?: 'passage'; exhibition_id: number; title: string; passage: string; pages: string[] }
  | { id: string; kind: 'taste'; exhibition_id: null; title: string; passage: string; pages: string[] }

export interface Message {
  id: number
  role: 'user' | 'assistant'
  text: string
  citations: Citation[]
  run_id: number | null
  created_at: string
  /** A taste the user stated, offered to keep as a record. */
  taste_suggestion?: string | null
  /** The record made when the user kept it. */
  taste_signal_id?: number | null
}

export interface Thread {
  id: number
  title: string
  updated_at: string
  messages: Message[]
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// The public demo tells browsers apart by an id it hands out in this header and the browser sends back
// (backend/eqa/public.py). Not a cookie: the Codespaces port relay mixes cookies between visitors.
const VISITOR_HEADER = 'X-EQA-Visitor'
const VISITOR_KEY = 'eqa-visitor'

function visitorId(): string | null {
  try {
    return localStorage.getItem(VISITOR_KEY)
  } catch {
    return null
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {}
  if (init?.body) headers['Content-Type'] = 'application/json'
  const visitor = visitorId()
  if (visitor) headers[VISITOR_HEADER] = visitor
  const response = await fetch(path, { ...init, headers })
  const issued = response.headers.get(VISITOR_HEADER)
  if (issued && issued !== visitor) {
    try {
      localStorage.setItem(VISITOR_KEY, issued)
    } catch {
      /* private mode without storage: questions still work, the history is not kept */
    }
  }
  if (!response.ok) {
    let detail = response.statusText
    try {
      const body = await response.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* keep the status text */
    }
    throw new ApiError(response.status, detail)
  }
  return response.json() as Promise<T>
}

const post = <T>(path: string, body?: unknown) =>
  call<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })

export const api = {
  exhibitions: (view: View) =>
    call<{ view: View; counts: Record<View, number>; items: Card[] }>(`/api/exhibitions?view=${view}`),
  map: (view: View) =>
    call<{ view: View; counts: Record<View, number>; places: MapPlace[]; unplaced: number }>(`/api/map?view=${view}`),
  exhibition: (id: number) => call<Exhibition>(`/api/exhibitions/${id}`),
  bookmarks: () => call<Card[]>('/api/bookmarks'),
  bookmark: (id: number, on: boolean) => call<Exhibition>(`/api/exhibitions/${id}/bookmark`, { method: on ? 'PUT' : 'DELETE' }),
  react: (id: number, kind: ReactionKind, note: string) =>
    call<Exhibition>(`/api/exhibitions/${id}/reaction`, { method: 'PUT', body: JSON.stringify({ kind, note }) }),
  unreact: (id: number) => call<Exhibition>(`/api/exhibitions/${id}/reaction`, { method: 'DELETE' }),
  opened: (id: number) => post<{ opened: number }>(`/api/exhibitions/${id}/opened`),
  reviewed: (id: number) => post<Exhibition>(`/api/exhibitions/${id}/reviewed`),
  remove: (id: number) => call<{ deleted: number }>(`/api/exhibitions/${id}`, { method: 'DELETE' }),
  restore: (id: number) => post<Exhibition>(`/api/exhibitions/${id}/restore`),
  setRegion: (venueId: number, region: Region | null) => post<Place>(`/api/venues/${venueId}/region`, { region }),

  taste: () => call<TastePage>('/api/taste'),
  addPrinciple: (text: string) => post<TastePage>('/api/taste/principles', { text }),
  updatePrinciple: (id: number, text: string) =>
    call<TastePage>(`/api/taste/principles/${id}`, { method: 'PUT', body: JSON.stringify({ text }) }),
  orderPrinciples: (ids: number[]) =>
    call<TastePage>('/api/taste/principles/order', { method: 'PUT', body: JSON.stringify({ ids }) }),
  deletePrinciple: (id: number) => call<TastePage>(`/api/taste/principles/${id}`, { method: 'DELETE' }),
  restorePrinciple: (id: number) => post<TastePage>(`/api/taste/principles/${id}/restore`),
  addNote: (text: string) => post<TastePage>('/api/taste/notes', { text }),
  deleteNote: (id: number) => call<TastePage>(`/api/taste/notes/${id}`, { method: 'DELETE' }),
  restoreNote: (id: number) => post<TastePage>(`/api/taste/notes/${id}/restore`),
  refreshSummary: () => post<{ run_id: number }>('/api/taste/summary/refresh'),
  revertSummary: () => post<TastePage>('/api/taste/summary/revert'),
  rejectClaim: (id: string) => post<TastePage & { rejection_id: number }>(`/api/taste/claims/${id}/reject`),
  unreject: (rejectionId: number) => call<TastePage>(`/api/taste/rejections/${rejectionId}`, { method: 'DELETE' }),
  claimToPrinciple: (id: string) => post<TastePage>(`/api/taste/claims/${id}/principle`),

  sources: () => call<Source[]>('/api/sources'),
  addSource: (body: { url: string; name: string; kind: Source['kind'] }) => post<Source>('/api/sources', body),
  check: (id: number) =>
    post<{ ok: boolean; listed?: number; new?: number; added?: number; seconds?: number; error?: string; busy?: boolean; repair_run?: number }>(
      `/api/sources/${id}/check`,
    ),
  learn: (id: number) => post<{ run_id: number }>(`/api/sources/${id}/learn`),
  repair: (id: number) => post<{ run_id: number }>(`/api/sources/${id}/repair`),
  retry: (id: number) => post<{ run_id: number }>(`/api/sources/${id}/retry`),
  setSchedule: (id: number, days: number) =>
    call<Source>(`/api/sources/${id}`, { method: 'PATCH', body: JSON.stringify({ schedule_days: days }) }),

  activeRuns: () => call<Run[]>('/api/runs'),
  run: (id: number) => call<Run & { events: RunEvent[] }>(`/api/runs/${id}`),
  stopRun: (id: number) => post<{ stopping: boolean }>(`/api/runs/${id}/stop`),

  threads: () => call<{ id: number; title: string; updated_at: string }[]>('/api/curator/threads'),
  thread: (id: number) => call<Thread>(`/api/curator/threads/${id}`),
  deleteThread: (id: number) => call<{ deleted: number }>(`/api/curator/threads/${id}`, { method: 'DELETE' }),
  restoreThread: (id: number) => post<{ restored: number }>(`/api/curator/threads/${id}/restore`),
  keepTaste: (messageId: number, keep: boolean) =>
    call<Thread>(`/api/curator/messages/${messageId}/taste`, { method: keep ? 'PUT' : 'DELETE' }),
  ask: (question: string) => post<{ thread_id: number; run_id: number }>('/api/curator/threads', { question }),
  followUp: (threadId: number, question: string) =>
    post<{ thread_id: number; run_id: number }>(`/api/curator/threads/${threadId}`, { question }),
}
