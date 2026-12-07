import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type {
  Character, EnvCheck, Language, LineEdit, LinesData, Options, ProjectStatus, Suggestion, Until, Voice,
} from "./types"

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

/** The server answered that what was asked for (a project, most often) does not exist. */
export function isGone(e: unknown) {
  return e instanceof ApiError && e.status === 404
}

async function call<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {}
  const res = await fetch(`/api${path}`, {
    ...rest,
    headers: json !== undefined ? { "Content-Type": "application/json", ...rest.headers } : rest.headers,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  })
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      message = body.error ?? body.detail ?? message
    } catch { /* not JSON */ }
    throw new ApiError(message, res.status)
  }
  return res.json() as Promise<T>
}

export const api = {
  env: () => call<{ root: string; platform: string; key_source: "env" | "file" | null; checks: EnvCheck[] }>("/env"),
  setGeminiKey: (key: string) => call<{ ok: boolean }>("/env/gemini-key", { method: "POST", json: { key } }),
  /** An uploaded video no project was made from; the server keeps one that a project uses. */
  discardUpload: (path: string) => call(`/upload?path=${encodeURIComponent(path)}`, { method: "DELETE" }),
  languages: () => call<Language[]>("/languages"),
  browse: (path: string) =>
    call<{ path: string; parent: string | null; entries: { name: string; path: string; dir: boolean; size?: number }[];
      places: { name: string; path: string }[] }>(`/browse?path=${encodeURIComponent(path)}`),
  projects: () => call<ProjectStatus[]>("/projects"),
  project: (name: string) => call<ProjectStatus>(`/projects/${enc(name)}`),
  create: (body: Omit<Options, "bandit_python"> & { name: string; input: string; until: Until | null }) =>
    call<{ name: string }>("/projects", { method: "POST", json: body }),
  run: (name: string, until: Until | null) => call(`/projects/${enc(name)}/run`, { method: "POST", json: { until } }),
  stop: (name: string) => call(`/projects/${enc(name)}/stop`, { method: "POST" }),
  log: (name: string, since: number) =>
    call<{ text: string; next: number; task: ProjectStatus["task"]; failure: string }>(
      `/projects/${enc(name)}/log?since=${since}`),
  reveal: (name: string, what = "") => call(`/projects/${enc(name)}/reveal?what=${what}`, { method: "POST" }),
  lines: (name: string) => call<LinesData>(`/projects/${enc(name)}/lines`),
  editLine: (name: string, id: string, edit: LineEdit) =>
    call(`/projects/${enc(name)}/lines/${id}`, { method: "PATCH", json: edit }),
  addLine: (name: string, body: { start: number; end: number; speaker_id: string; transcript: string; dub: string;
    reading?: string; style?: string }) => call<{ id: string }>(`/projects/${enc(name)}/lines`, { method: "POST", json: body }),
  setChecked: (name: string, id: string, checked: boolean) =>
    call(`/projects/${enc(name)}/lines/${id}/checked`, { method: "POST", json: { checked } }),
  suggest: (name: string, id: string, hint: string, fit: boolean) =>
    call<{ options: Suggestion[] }>(`/projects/${enc(name)}/lines/${id}/suggest`, { method: "POST", json: { hint, fit } }),
  reading: (name: string, text: string) =>
    call<{ reading: string }>(`/projects/${enc(name)}/reading`, { method: "POST", json: { text } }),
  editCharacter: (name: string, sid: string, body: Partial<Pick<Character, "name" | "voice" | "dub_persona" | "base_style">>) =>
    call<Character>(`/projects/${enc(name)}/characters/${enc(sid)}`, { method: "PATCH", json: body }),
  voices: (name: string) => call<Voice[]>(`/projects/${enc(name)}/voices`),
  sample: (name: string, voice: string, text: string, style = "") =>
    call<{ file: string }>(`/projects/${enc(name)}/voices/sample`, { method: "POST", json: { voice, text, style } }),
  lipsync: (name: string, jobId: string, body: { on?: boolean; retry?: boolean }) =>
    call(`/projects/${enc(name)}/lipsync/${jobId}`, { method: "POST", json: body }),
  review: (name: string, chapters?: number[]) =>
    call(`/projects/${enc(name)}/review`, { method: "POST", json: { chapters: chapters ?? null } }),
}

export function enc(s: string) {
  return encodeURIComponent(s)
}

/** URLs of media the server streams (with range requests). v busts the cache when a file is made again. */
export const media = {
  video: (name: string, kind: "source" | "dubbed" | "lipsync", v?: number) =>
    `/api/projects/${enc(name)}/video/${kind}${v ? `?v=${Math.round(v)}` : ""}`,
  audio: (name: string, kind: "original" | "dub" | "speech", v?: number) =>
    `/api/projects/${enc(name)}/audio/${kind}${v ? `?v=${Math.round(v)}` : ""}`,
  take: (name: string, id: string, v?: string | number) => `/api/projects/${enc(name)}/take/${id}${v ? `?v=${v}` : ""}`,
  casting: (name: string, chapter: number, file: string) => `/api/projects/${enc(name)}/casting/${chapter}/${enc(file)}`,
  sample: (name: string, file: string) => `/api/projects/${enc(name)}/sample/${enc(file)}`,
  job: (name: string, jobId: string, which: "in" | "out", v?: number) =>
    `/api/projects/${enc(name)}/job/${jobId}/${which}${v ? `?v=${v}` : ""}`,
  /** the piece of a job (its lines whole, within the shot) cut from the source or the lip-synced video, with its
   *  sound and without the crop's blurring; v and planned name the versions of the video and of the jobs */
  jobClip: (name: string, jobId: string, which: "source" | "final", v?: number, planned?: number) => {
    const q = new URLSearchParams()
    if (v) q.set("v", String(Math.round(v)))
    if (planned) q.set("p", String(planned))
    return `/api/projects/${enc(name)}/job/${jobId}/clip/${which}${q.size ? `?${q}` : ""}`
  },
  peaks: (name: string, kind: "original" | "dub") => `/api/projects/${enc(name)}/peaks/${kind}`,
  poster: (name: string) => `/api/projects/${enc(name)}/poster`,
  face: (name: string, sid: string) => `/api/projects/${enc(name)}/face/${enc(sid)}`,
  srt: (name: string, original = false) => `/api/projects/${enc(name)}/subtitles.srt${original ? "?original=true" : ""}`,
}

export const keys = {
  projects: ["projects"] as const,
  project: (name: string) => ["project", name] as const,
  lines: (name: string) => ["lines", name] as const,
  voices: (name: string, target: string) => ["voices", name, target] as const,
  env: ["env"] as const,
  languages: ["languages"] as const,
}

export function isBusy(p?: ProjectStatus | null) {
  return Boolean(p && (p.running || p.task?.running))
}

export function useProjects() {
  return useQuery({
    queryKey: keys.projects,
    queryFn: api.projects,
    refetchInterval: (q) => (q.state.data?.some(isBusy) ? 2000 : 15000),
  })
}

/** The project list for a menu: fetched when the menu opens, not polled, since every screen has the menu. */
export function useProjectMenu(open: boolean) {
  return useQuery({ queryKey: keys.projects, queryFn: api.projects, enabled: open })
}

export function useProject(name: string) {
  return useQuery({
    queryKey: keys.project(name),
    queryFn: () => api.project(name),
    // a deleted project is not polled, though its last data, kept on an error, may say it is busy
    refetchInterval: (q) => (isGone(q.state.error) ? false : isBusy(q.state.data) ? 1500 : 10000),
    retry: (n, e) => !isGone(e) && n < 1,
  })
}

export function useLines(name: string, enabled = true) {
  return useQuery({ queryKey: keys.lines(name), queryFn: () => api.lines(name), enabled, staleTime: 5000 })
}

/** The voices of the dub's language. Until the project's languages are known the server would answer with
 *  Japanese voices, so they are fetched only after that, and kept per language. */
export function useVoices(name: string, target: string | undefined) {
  return useQuery({
    queryKey: keys.voices(name, target ?? ""), queryFn: () => api.voices(name), enabled: Boolean(target),
    staleTime: Infinity,
  })
}

export function useEnv() {
  return useQuery({ queryKey: keys.env, queryFn: api.env, staleTime: 30000 })
}

export function useLanguages() {
  return useQuery({ queryKey: keys.languages, queryFn: api.languages, staleTime: Infinity })
}

/** Start or resume a run; refreshes the project at once so the screen shows it running. */
export function useRun(name: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (until: Until | null) => api.run(name, until),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.project(name) }),
  })
}

export function useStop(name: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.stop(name),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.project(name) }),
  })
}
