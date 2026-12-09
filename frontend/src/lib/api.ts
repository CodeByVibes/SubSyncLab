export type SubtitleInfo = {
  name: string
  path: string
  ext: string
  lang: string | null
  flags: string[]
  size: number
  mtime: number
}

export type Entry = {
  name: string
  path: string
  kind: 'dir' | 'video'
  size: number | null
  mtime: number | null
  subtitles: SubtitleInfo[]
}

export type Listing = { path: string; parent: string | null; entries: Entry[] }

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export type JobOptions = {
  encoding?: string | null
  embedded_subtitles?: boolean | null
  lang?: string | null
  shift_ms?: number | null
  config?: Record<string, unknown>
}

export type Job = {
  id: string
  status: JobStatus
  tool: string
  video_path: string
  subtitle_path: string
  options: JobOptions
  progress: number
  message: string | null
  output_path: string | null
  backups: { original: string; backup: string }[]
  needs_review: boolean
  elapsed_ms: number | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export type LogRow = { seq: number; ts: string; line: string }

export type JobCreate = {
  video_path: string
  subtitle_path?: string
  upload_id?: string
  tool: string
  options: JobOptions
}

export type MediaInfo = {
  duration: number | null
  video_codec: string | null
  audio_codec: string | null
  direct_play: boolean
}

export type Cue = { start: number; end: number; text: string }

export type Track = { label: string; path: string; editable: boolean }

export const TOOLS = [
  { id: 'alass', label: 'alass', hint: 'Fastest. Great for matching a subtitle to another cut.' },
  { id: 'ffsubsync', label: 'ffsubsync', hint: 'Upstream default. Reliable for most films.' },
  { id: 'autosubsync', label: 'autosubsync', hint: 'Machine-learning based alignment.' },
  { id: 'lapse', label: 'lapse', hint: 'Slowest. Can use Whisper to ignore music and noise.' },
  { id: 'suba', label: 'suba', hint: 'Matches when people speak. Handles drift, cut scenes and ad breaks; refuses when unsure.' },
  { id: 'shift', label: 'Manual shift', hint: 'Move every line by a fixed number of milliseconds.' },
] as const

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init)
  if (!response.ok) {
    let detail = response.statusText
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      /* keep the status text */
    }
    throw new Error(detail)
  }
  return response.json() as Promise<T>
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'content-type': 'application/json' },
  body: JSON.stringify(body),
})

export const api = {
  roots: () => request<string[]>('/api/library/roots'),
  browse: (path?: string) =>
    request<Listing>('/api/library/browse' + (path ? `?path=${encodeURIComponent(path)}` : '')),
  search: (q: string) => request<Entry[]>(`/api/library/search?q=${encodeURIComponent(q)}`),
  uploadSubtitle: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<{ upload_id: string; name: string; size: number; path: string }>('/api/uploads/subtitle', {
      method: 'POST',
      body: form,
    })
  },
  createJob: (payload: JobCreate) => request<Job>('/api/jobs', json('POST', payload)),
  jobs: () => request<Job[]>('/api/jobs?limit=50'),
  logs: (id: string) => request<LogRow[]>(`/api/jobs/${id}/logs`),
  clearJobs: () => request<{ deleted: number }>('/api/jobs', { method: 'DELETE' }),
  logUrl: '/api/log?download=true',
  cancel: (id: string) => request<Job>(`/api/jobs/${id}/cancel`, { method: 'POST' }),
  restore: (id: string) => request<Job>(`/api/jobs/${id}/restore`, { method: 'POST' }),
  mediaInfo: (path: string) => request<MediaInfo>(`/api/media/info?path=${encodeURIComponent(path)}`),
  cues: (path: string) => request<Cue[]>(`/api/media/subtitle?path=${encodeURIComponent(path)}`),
  videoUrl: (path: string) => `/api/media/video?path=${encodeURIComponent(path)}`,
  transcodeUrl: (path: string, start: number) =>
    `/api/media/transcode?path=${encodeURIComponent(path)}&start=${start.toFixed(3)}`,
  downloadUrl: (id: string) => `/api/jobs/${id}/download`,
}

export const isRestored = (job: Job) => job.message?.startsWith('original subtitle restored') ?? false

export const isActive = (job: Job) => job.status === 'queued' || job.status === 'running'

export function basename(path: string): string {
  return path.split('/').filter(Boolean).pop() ?? path
}

export function formatSize(bytes: number | null): string {
  if (bytes == null) return ''
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit++
  }
  return `${value >= 10 || unit === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[unit]}`
}

export function formatDuration(ms: number | null): string {
  if (ms == null) return ''
  const s = Math.round(ms / 1000)
  if (s < 60) return `${s}s`
  return `${Math.floor(s / 60)}m ${s % 60}s`
}

export function formatClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const pad = (n: number) => String(n).padStart(2, '0')
  return h ? `${h}:${pad(m)}:${pad(s % 60)}` : `${m}:${pad(s % 60)}`
}

/** Escape everything, then allow back the three harmless formatting tags. */
export function cueHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/&lt;(\/?[ibu])>/gi, '<$1>')
    .replace(/\n/g, '<br>')
}
