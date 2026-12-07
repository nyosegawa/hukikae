import { useEffect, useRef } from "react"

type Handler = (e: KeyboardEvent) => void

/** Open popups that take the keyboard themselves: dialogs, popovers, menus and the lists of selects. */
const POPUPS = ["dialog", "alertdialog", "menu", "listbox"].map((r) => `[role=${r}][data-state=open]`).join(", ")

/** Controls that Enter and Space press: one reached with the keyboard keeps those keys. A click leaves a button
 *  focused too, and Space then still plays and pauses. */
const CONTROLS = ["button", ...["button", "radio", "tab", "option", "checkbox", "switch", "menuitem", "menuitemradio",
  "menuitemcheckbox"].map((r) => `[role=${r}]`)].join(", ")

/** Keys like "space", "arrowup", "enter", "mod+enter", "shift+arrowleft", "?". Ignored while typing in a field
 *  (except combinations with mod, Cmd on macOS and Ctrl elsewhere), while an input method is composing, while a
 *  popup is open, when the focused control has already handled the key, and for Enter and Space on a button
 *  reached with the keyboard. */
export function useHotkeys(map: Record<string, Handler>, enabled = true) {
  const ref = useRef(map)
  useEffect(() => {
    ref.current = map
  })
  useEffect(() => {
    if (!enabled) return
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing || e.keyCode === 229) return
      const el = e.target as HTMLElement | null
      const typing = !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))
      const mod = e.metaKey || e.ctrlKey
      if (typing && !mod) return
      if (!mod && (e.key === "Enter" || e.key === " ") && el?.matches?.(CONTROLS) && el.matches(":focus-visible")) return
      if (document.querySelector(POPUPS)) return
      const key = e.key === " " ? "space" : e.key.toLowerCase()
      const combo = [mod ? "mod" : "", e.shiftKey && key.length > 1 ? "shift" : "", e.altKey ? "alt" : "", key]
        .filter(Boolean).join("+")
      const h = ref.current[combo]
      if (h) {
        e.preventDefault()
        h(e)
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [enabled])
}

export const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform)
export const modKey = isMac ? "⌘" : "Ctrl"
