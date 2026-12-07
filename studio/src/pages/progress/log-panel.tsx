import { ArrowDown, ScrollText } from "lucide-react"
import { memo, useLayoutEffect, useRef, useState } from "react"
import { Panel, Section } from "@/components/app/page"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { useT } from "@/lib/i18n"
import { cn } from "@/lib/utils"

const STAMP = /^(\d{2}:\d{2}:\d{2}) (.*)$/
const CHAPTER = /^\[(c\d+)\] /

function tone(body: string) {
  if (/^error:|Traceback|\b\w*Error\b|\bFAILED\b/.test(body)) return "text-destructive"
  if (/^warning:|\b[1-9]\d* (\w+ )?failed\b/i.test(body)) return "text-warn-ink"
  if (/^all done\b/.test(body)) return "text-good-ink font-bold"
  return ""
}

/** One line of the log: its time, the chapter it is about, and the message. */
const LogLine = memo(function LogLine({ text }: { text: string }) {
  const stamp = STAMP.exec(text)
  let body = stamp ? stamp[2] : text
  const chapter = CHAPTER.exec(body)
  if (chapter) body = body.slice(chapter[0].length)
  return (
    <div className="flex gap-3 rounded px-2 hover:bg-muted/60">
      <span className="w-[4.25rem] shrink-0 text-muted-foreground/70 select-none">{stamp?.[1] ?? ""}</span>
      <span className={cn("min-w-0 flex-1 break-words whitespace-pre-wrap", tone(body))}>
        {chapter && (
          <span className="mr-1.5 inline-block rounded bg-muted px-1 text-[10.5px] leading-4 font-bold text-muted-foreground">
            {chapter[1]}
          </span>
        )}
        {body}
      </span>
    </div>
  )
})

/** The pipeline's log, following the newest line unless the reader has scrolled up to read. */
export function LogPanel({ lines, loaded, live }: { lines: string[]; loaded: boolean; live: boolean }) {
  const t = useT()
  const box = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const [away, setAway] = useState(false)

  useLayoutEffect(() => {
    const el = box.current
    if (el && follow.current) el.scrollTop = el.scrollHeight
  }, [lines])

  const onScroll = () => {
    const el = box.current
    if (!el) return
    const atEnd = el.scrollHeight - el.scrollTop - el.clientHeight < 24
    follow.current = atEnd
    setAway(!atEnd)
  }
  const toEnd = () => {
    const el = box.current
    if (!el) return
    follow.current = true
    setAway(false)
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" })
  }

  return (
    <Section className="mb-0" title={t("overview.log")}
      actions={live && (
        <span className="inline-flex items-center gap-1.5 text-xs font-medium text-brand">
          <span className="relative flex size-2">
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-brand opacity-60" />
            <span className="relative inline-flex size-2 rounded-full bg-brand" />
          </span>
          {t("overview.logLive")}
        </span>
      )}>
      <Panel className="relative overflow-hidden">
        {!loaded ? (
          <div className="space-y-2 p-4">
            <Skeleton className="h-3 w-2/3" />
            <Skeleton className="h-3 w-1/2" />
            <Skeleton className="h-3 w-3/5" />
          </div>
        ) : lines.length === 0 ? (
          <div className="flex h-28 flex-col items-center justify-center gap-2 text-[13px] text-muted-foreground">
            <ScrollText className="size-5 opacity-60" aria-hidden />
            {t("overview.logEmpty")}
          </div>
        ) : (
          <div ref={box} onScroll={onScroll} role="log" aria-label={t("overview.log")} aria-live="off" tabIndex={0}
            className="scrollbar-thin max-h-[26rem] min-h-40 overflow-y-auto bg-sunken/50 px-2 py-2.5 font-mono text-[11.5px] leading-[19px] focus-visible:outline-none">
            {lines.map((line, i) => <LogLine key={i} text={line} />)}
          </div>
        )}
        {away && (
          <Button size="xs" variant="outline" onClick={toEnd}
            className="absolute right-3 bottom-3 rounded-full bg-panel shadow-md">
            <ArrowDown />
            {t("overview.logFollow")}
          </Button>
        )}
      </Panel>
    </Section>
  )
}
