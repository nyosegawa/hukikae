// Shapes of the studio API (hukikae/studio/server.py), which returns what hukikae/workdir.py reads.

export type StageId =
  | "ingest" | "separate" | "bedvox" | "languages" | "transcribe" | "chapters"
  | "listen" | "timing" | "script" | "cast" | "synth" | "mix"
  | "track" | "assign" | "prepare" | "lipsync" | "paste"

export type StageState = "done" | "todo" | "stale" | "partial" | "running" | "skip"
export type Until = "script" | "audio"
export type Reached = "script" | "audio" | "end" | null

export interface Stage { id: StageId; scope: "video" | "chapter"; state: StageState }

export interface FileInfo { path: string; size: number; mtime: number }

export interface Options {
  source: string; target: string; chapter_sec: number; remote: boolean; lipsync: boolean
  yaw_max: number; gpus: number
}

export interface VideoInfo {
  video: string; width: number; height: number; rate: string; fps: number; n_frames: number; duration: number
}

export interface Task { kind: "dub" | "review"; started: number; running: boolean; exit: number | null; until: string | null }

export interface ProjectStatus {
  name: string
  dir: string
  input: string | null
  options: Options | null
  languages: { source: string; target: string } | null
  video: VideoInfo | null
  stages: Stage[]
  chapters: { index: number; t0: number; t1: number; stages: Partial<Record<StageId, StageState>> }[]
  running: { pid: number; started: number; until: string | null } | null
  reached: Reached
  outputs: { dubbed: FileInfo | null; lipsync: FileInfo | null; mix: FileInfo | null }
  jobs: { done: number; failed: number; todo: number; off: number }
  edited: number
  lines: number
  cost: { gemini: number; models: Record<string, { calls: number; input: number; output: number; usd: number }> }
  task: Task | null
  modified?: number
  error?: string
}

export type IssueKind =
  | "misread" | "fast" | "long" | "shortened" | "energy" | "music_rise" | "music_lowered" | "no_take"
  | "lipsync_failed" | "review"

export type ReviewKind =
  | "original_left" | "missing" | "timing" | "level_jump" | "energy" | "voice" | "translation" | "other"

export interface Issue {
  kind: IssueKind
  level: "warn" | "info"
  heard?: string
  cer?: number
  ratio?: number
  over?: number
  cut?: boolean
  db?: number
  reasons?: string[]
  review?: ReviewKind
  detail?: string
  severity?: number
}

export interface Attempt { text: string; style: "base" | "rapid" | "shortened"; dur: number; target_length?: number }

export interface Take {
  text: string
  said?: string | null
  reading?: string
  final_dur: number
  slot: number
  stretch?: number | null
  cer?: number | null
  asr?: string | null
  attempts?: Attempt[] | null
  take_db?: number | null
  resynth?: boolean | null
  made?: number
}

export interface Line {
  id: string
  chapter: number
  i: number
  start: number
  end: number
  speaker_id: string
  transcript: string
  dub: string
  reading: string
  say: string
  style: string
  emotion: string
  delivery: string
  original: boolean
  mute: boolean
  added: boolean
  take_no: number
  loudness: string | null
  level_db: number | null
  bed_voice: boolean
  bed_why: string[]
  edited: boolean
  checked: boolean
  visible: boolean | null
  track: string | null
  take: Take | null
  energy: { accepted: boolean; before_db: number; after_db: number } | null
  issues: Issue[]
  jobs: string[]
}

export interface Character {
  speaker_id: string
  name: string | null
  gender: "male" | "female" | "neutral" | null
  age_range: string | null
  personality: string | null
  original_voice: string | null
  dub_persona: string | null
  base_style: string | null
  voice_candidates: string[] | null
  voice: string | null
  casting_reason: string | null
  lines: number
  samples: { chapter: number | null; original: boolean; voices: string[] }
}

export interface ChapterSummary {
  index: number
  t0: number
  t1: number
  summary: string
  acoustics: { environment?: string; reverb?: string; mic_distance?: string; background?: string }
}

export interface Dropped { chapter: number; start: number; end: number; text: string; speaker: string | null; reason: string | null }

export interface ReviewNote {
  chapter: number; time: number; kind: ReviewKind; detail: string; severity: number; of: string; made: number
  /** the line it is about, when one is near */
  line?: string
  /** the line was changed after the review, so the note is about what it was then */
  outdated?: boolean
}

export interface Job {
  id: string
  chapter: number
  name: string
  track: string
  f0: number
  f1: number
  start: number
  end: number
  lines: string[]
  speakers: string[]
  state: "done" | "failed" | "todo" | "off"
  error: string | null
  yaw: number | null
  has_output: boolean
  /** when the jobs were planned */
  planned: number
  /** the piece the job belongs to (its first job's id): the jobs of one shot that share a line, shown together
   *  over the whole of their lines, from piece_start to piece_end */
  piece: string
  piece_start: number
  piece_end: number
}

export interface LinesData {
  duration: number
  fps: number
  target: { code: string; unit: "mora" | "syllable" | "char"; rate: number }
  chapters: ChapterSummary[]
  characters: Character[]
  lines: Line[]
  dropped: Dropped[]
  cuts: number[]
  review: ReviewNote[]
  scores: { chapter: number; of: string; scores: { sync?: number; mix?: number; acting?: number }; overall: string; made: number }[]
  jobs: Job[]
}

export interface Voice {
  id: string
  display_name?: string
  gender?: string
  pitch?: string
  accent?: string
  persona?: string
  description?: string
}

export interface Language { code: string; name: string; name_ja: string; tts: string | null; timed: boolean }

export interface EnvCheck { id: "ffmpeg" | "speech" | "gemini" | "modal" | "bandit"; ok: boolean; required: boolean }

export interface Suggestion { dub: string; reading: string; style: string; note: string }

export interface LineEdit {
  dub?: string
  reading?: string
  say?: string
  style?: string
  speaker_id?: string
  start?: number
  end?: number
  mode?: "dub" | "original" | "mute"
  retake?: boolean
}
