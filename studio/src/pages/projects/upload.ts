// Uploading a video to the studio server, and the small rules the new-dub dialog shares with the page.

export const VIDEO_EXT = [".mp4", ".mov", ".mkv", ".m4v", ".webm", ".avi"] as const
export const VIDEO_ACCEPT = ["video/*", ...VIDEO_EXT].join(",")

export function isVideoName(name: string) {
  const lower = name.toLowerCase()
  return VIDEO_EXT.some((e) => lower.endsWith(e))
}

/** The file name without its folder and extension. */
export function stem(path: string) {
  const base = path.split(/[\\/]/).pop() ?? path
  const dot = base.lastIndexOf(".")
  return dot > 0 ? base.slice(0, dot) : base
}

/** The server takes names matching ^[^/\\._][^/\\]{0,79}$ (a folder starting with "." or "_" is not a project);
 *  spaces become underscores so the folder is easy to type. */
export const NAME_RE = /^[^/\\._][^/\\]{0,79}$/

export function projectName(path: string) {
  return stem(path)
    .replace(/[/\\]+/g, "-")
    .replace(/\s+/g, "_")
    .replace(/^[.\-_]+/, "")
    .slice(0, 80)
}

export interface Upload {
  promise: Promise<{ path: string; size: number }>
  abort: () => void
}

export class UploadAborted extends Error {}

/** POST /api/upload with progress, which fetch cannot report for a request body. */
export function upload(file: File, onProgress: (fraction: number) => void): Upload {
  const xhr = new XMLHttpRequest()
  const promise = new Promise<{ path: string; size: number }>((resolve, reject) => {
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total)
    }
    xhr.onload = () => {
      let body: { path?: string; size?: number; error?: string; detail?: unknown } = {}
      try {
        body = JSON.parse(xhr.responseText)
      } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300 && body.path) resolve({ path: body.path, size: body.size ?? file.size })
      else reject(new Error(body.error ?? (typeof body.detail === "string" ? body.detail : `${xhr.status} ${xhr.statusText}`)))
    }
    xhr.onerror = () => reject(new Error("network error"))
    xhr.onabort = () => reject(new UploadAborted())
    const form = new FormData()
    form.append("file", file)
    xhr.open("POST", "/api/upload")
    xhr.send(form)
  })
  return { promise, abort: () => xhr.abort() }
}
