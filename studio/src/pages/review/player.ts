import { useCallback, useEffect, useRef, useState } from "react"

export type Source = "dub" | "original"

/**
 * Playback for the review screen. The picture plays muted and is the clock; the original audio and the dubbed
 * mix play along with it, and only the chosen one is heard, so switching between them is instant and keeps the
 * place. A take can also be heard on its own over the picture. Audio that drifts from the picture by more than
 * a frame or two is put back in place.
 */
export function usePlayer() {
  const video = useRef<HTMLVideoElement | null>(null)
  const original = useRef<HTMLAudioElement | null>(null)
  const dub = useRef<HTMLAudioElement | null>(null)
  const take = useRef<HTMLAudioElement | null>(null)
  const [time, setTimeState] = useState(0)
  // the place as the screen knows it, also while the picture is loading a new file and reports 0
  const clock = useRef(0)
  const setTime = useCallback((t: number) => {
    clock.current = t
    setTimeState(t)
  }, [])
  const [playing, setPlaying] = useState(false)
  const [source, setSourceState] = useState<Source>("dub")
  const [hasDub, setHasDub] = useState(false)
  const [volume, setVolumeState] = useState(() => Number(localStorage.getItem("hukikae.volume") ?? 0.9))
  const [rate, setRateState] = useState(1)
  const stopAt = useRef<number | null>(null)
  const takeMode = useRef(false)
  const raf = useRef(0)
  const sourceRef = useRef<Source>("dub")
  // the source chosen for playback, while a line is heard from the other one until it stops
  const chosen = useRef<Source | null>(null)

  const heard = useCallback((): HTMLAudioElement | null => {
    if (takeMode.current) return take.current
    return sourceRef.current === "dub" && dub.current?.src ? dub.current : original.current
  }, [])

  const applyMute = useCallback(() => {
    const h = heard()
    for (const a of [original.current, dub.current, take.current]) {
      if (!a) continue
      a.muted = a !== h
      a.volume = volume
    }
  }, [heard, volume])

  const audios = () => [original.current, dub.current].filter(Boolean) as HTMLAudioElement[]

  const pauseAll = useCallback(() => {
    cancelAnimationFrame(raf.current)
    stopAt.current = null
    video.current?.pause()
    for (const a of [original.current, dub.current, take.current]) a?.pause()
    if (takeMode.current) {
      takeMode.current = false
      applyMute()
    }
    if (chosen.current) {
      sourceRef.current = chosen.current
      setSourceState(chosen.current)
      chosen.current = null
      applyMute()
    }
    setPlaying(false)
    // a picture that is loading a new file has no place of its own yet
    if (video.current && video.current.readyState > 0) setTime(video.current.currentTime)
  }, [applyMute, setTime])
  const pauseRef = useRef(pauseAll)
  useEffect(() => {
    pauseRef.current = pauseAll
  }, [pauseAll])

  const tick = useCallback(function step() {
    const v = video.current
    if (!v) return
    const t = v.currentTime
    setTime(t)
    if (!takeMode.current) {
      for (const a of [original.current, dub.current]) {
        if (a && !a.paused && Math.abs(a.currentTime - t) > 0.07) a.currentTime = t
      }
    }
    if (stopAt.current !== null && t >= stopAt.current) {
      pauseRef.current()
      return
    }
    raf.current = requestAnimationFrame(step)
  }, [setTime])

  const play = useCallback(async () => {
    const v = video.current
    if (!v) return
    applyMute()
    const t = v.currentTime
    for (const a of audios()) {
      a.currentTime = t
      a.playbackRate = v.playbackRate
      a.play().catch(() => {})
    }
    try {
      await v.play()
    } catch {
      // The picture cannot play (a codec this browser lacks, say), so the sound stops with it; unless a newer
      // play has started the picture since.
      if (v.paused) pauseAll()
      return
    }
    setPlaying(true)
    cancelAnimationFrame(raf.current)
    raf.current = requestAnimationFrame(tick)
  }, [applyMute, tick, pauseAll])

  const seek = useCallback((t: number) => {
    const v = video.current
    if (!v) return
    const d = Number.isFinite(v.duration) ? v.duration : Infinity
    t = Math.max(0, Math.min(t, d - 0.01))
    v.currentTime = t
    for (const a of audios()) a.currentTime = t
    setTime(t)
  }, [setTime])

  const toggle = useCallback(() => {
    if (playing) pauseAll()
    else play()
  }, [playing, pauseAll, play])

  /** Play from t0 and stop at t1, heard from the given source (or the current one); once it stops, playback is
   *  heard from the source chosen before. */
  const playRange = useCallback((t0: number, t1: number, from?: Source) => {
    pauseAll()
    if (from && from !== sourceRef.current) {
      chosen.current = sourceRef.current
      sourceRef.current = from
      setSourceState(from)
    }
    seek(t0)
    stopAt.current = t1
    play()
  }, [pauseAll, seek, play])

  /** A take on its own, over the picture from where its line starts. */
  const playTake = useCallback(async (url: string, t0: number) => {
    pauseAll()
    const a = take.current
    const v = video.current
    if (!a || !v) return
    takeMode.current = true
    if (!a.src.endsWith(url)) a.src = url
    a.playbackRate = rate // a new src puts the rate back to the default one
    a.currentTime = 0
    seek(t0)
    applyMute()
    a.onended = () => pauseAll()
    a.play().catch(() => {})
    v.play().catch(() => {})
    setPlaying(true)
    cancelAnimationFrame(raf.current)
    raf.current = requestAnimationFrame(tick)
  }, [pauseAll, seek, applyMute, tick, rate])

  const setSource = useCallback((s: Source) => {
    chosen.current = null
    sourceRef.current = s
    setSourceState(s)
    applyMute()
  }, [applyMute])

  const setVolume = useCallback((v: number) => {
    localStorage.setItem("hukikae.volume", String(v))
    setVolumeState(v)
  }, [])

  // The default rate too, which a new src (another picture, a new mix) puts the rate back to.
  const setRate = useCallback((r: number) => {
    setRateState(r)
    for (const m of [video.current, original.current, dub.current, take.current]) {
      if (!m) continue
      m.defaultPlaybackRate = r
      m.playbackRate = r
    }
  }, [])

  useEffect(applyMute, [applyMute, source, hasDub])

  // Keep the audio with the picture when the picture waits for data, and when a new mix is loaded.
  useEffect(() => {
    const v = video.current
    if (!v) return
    const onWaiting = () => { for (const a of audios()) a.pause() }
    const onPlaying = () => {
      if (takeMode.current) return
      for (const a of audios()) {
        a.currentTime = v.currentTime
        a.play().catch(() => {})
      }
    }
    v.addEventListener("waiting", onWaiting)
    v.addEventListener("playing", onPlaying)
    return () => {
      v.removeEventListener("waiting", onWaiting)
      v.removeEventListener("playing", onPlaying)
    }
  })

  useEffect(() => () => cancelAnimationFrame(raf.current), [])

  return {
    refs: { video, original, dub, take },
    clock, time, playing, source, hasDub, volume, rate,
    setHasDub, setSource, setVolume, setRate, play, pause: pauseAll, toggle, seek, playRange, playTake,
  }
}

export type Player = ReturnType<typeof usePlayer>
