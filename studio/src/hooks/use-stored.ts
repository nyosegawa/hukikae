import { useState } from "react"

/** A choice kept in localStorage, so it is the same the next time the screen opens. */
export function useStored<T extends string>(key: string, fallback: T): [T, (v: T) => void] {
  const [v, set] = useState<T>(() => (localStorage.getItem(key) as T) ?? fallback)
  return [v, (x: T) => {
    localStorage.setItem(key, x)
    set(x)
  }]
}
