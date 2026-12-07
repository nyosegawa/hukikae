import { useSyncExternalStore } from "react"

/** Whether the window is narrower than `width` CSS pixels: 768 (Tailwind's md) for a phone, 1024 (lg) to include a
 *  tablet held upright. */
export function useIsMobile(width = 768) {
  const query = `(max-width: ${width - 1}px)`
  return useSyncExternalStore(
    (changed) => {
      const m = matchMedia(query)
      m.addEventListener("change", changed)
      return () => m.removeEventListener("change", changed)
    },
    () => matchMedia(query).matches,
  )
}
