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

export interface Citation {
  id: string
  exhibition_id: number
  title: string
  passage: string
  pages: string[]
}

export interface Message {
  id: number
  role: 'user' | 'assistant'
  text: string
  citations: Citation[]
  run_id: number | null
  created_at: string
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

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: init?.body ? { 'Content-Type': 'application/json' } : undefined,
  })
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
  opened: (id: number) => post<{ opened: number }>(`/api/exhibitions/${id}/opened`),
  reviewed: (id: number) => post<Exhibition>(`/api/exhibitions/${id}/reviewed`),
  remove: (id: number) => call<{ deleted: number }>(`/api/exhibitions/${id}`, { method: 'DELETE' }),
  restore: (id: number) => post<Exhibition>(`/api/exhibitions/${id}/restore`),
  setRegion: (venueId: number, region: Region | null) => post<Place>(`/api/venues/${venueId}/region`, { region }),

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
  ask: (question: string) => post<{ thread_id: number; run_id: number }>('/api/curator/threads', { question }),
  followUp: (threadId: number, question: string) =>
    post<{ thread_id: number; run_id: number }>(`/api/curator/threads/${threadId}`, { question }),
}
