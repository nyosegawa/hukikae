import { cn } from "@/lib/utils"

/** The hukikae mark: a speech bubble whose voice is swapped for another. */
export function Logo({ className }: { className?: string }) {
  return <img src="/logo.png" alt="" className={cn("size-7 select-none", className)} draggable={false} />
}
