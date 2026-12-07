import { useState } from "react"
import { media } from "@/lib/api"
import { initials } from "@/lib/speakers"
import { cn } from "@/lib/utils"

/** A character's face from the video, ringed in its colour; initials when no face was found. */
export function SpeakerAvatar({ project, sid, name, color, size = 28, className }: {
  project: string; sid: string; name: string; color?: string; size?: number; className?: string
}) {
  // the speaker it failed for, so an avatar that moves on to another speaker tries again
  const [failedFor, setFailedFor] = useState<string | null>(null)
  const failed = failedFor === sid
  return (
    <span
      className={cn("relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-muted",
        "text-[0.62rem] font-bold text-foreground/80 ring-2 ring-offset-1 ring-offset-panel", className)}
      style={{ width: size, height: size, ["--tw-ring-color" as string]: color ?? "var(--spk-other)" }}
      title={name}
    >
      {failed ? (
        <span style={{ fontSize: Math.max(9, size * 0.36) }}>{initials(name)}</span>
      ) : (
        <img src={media.face(project, sid)} alt="" className="size-full object-cover" loading="lazy"
          onError={() => setFailedFor(sid)} draggable={false}
          ref={(img) => {
            // an image that failed before React listened for it shows nothing and fires no error
            if (img?.complete && img.naturalWidth === 0) setFailedFor(sid)
          }} />
      )}
    </span>
  )
}
