import { useMutation } from "@tanstack/react-query"
import { RefreshCw, Sparkles } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Skeleton } from "@/components/ui/skeleton"
import { api } from "@/lib/api"
import { useT } from "@/lib/i18n"
import { lineLength } from "@/lib/length"
import type { Suggestion } from "@/lib/types"
import { cn } from "@/lib/utils"

/** Asks Gemini for three other wordings of a line, optionally with a hint, and puts the chosen one in the draft. */
export function SuggestButton({ project, lineId, unit, max, disabled, onUse }: {
  project: string
  lineId: string
  unit: "mora" | "syllable" | "char"
  max: number
  disabled?: boolean
  onUse: (s: Suggestion) => void
}) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const [hint, setHint] = useState("")
  const [fit, setFit] = useState(true)
  const run = useMutation({
    mutationFn: () => api.suggest(project, lineId, hint, fit),
    onError: (e) => toast.error(e.message),
  })
  const options = run.data?.options ?? []

  return (
    <Popover open={open} onOpenChange={(o) => {
      setOpen(o)
      if (!o) run.reset()
    }}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="xs" disabled={disabled} className="text-brand hover:text-brand">
          <Sparkles />{t("rev.sug.button")}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" side="left" className="w-[26rem] p-0">
        <div className="border-b p-3.5">
          <p className="text-sm font-bold">{t("rev.sug.title")}</p>
          <form className="mt-3 flex flex-col gap-2.5" onSubmit={(e) => {
            e.preventDefault()
            run.mutate()
          }}>
            <Label htmlFor="sug-hint" className="text-xs text-muted-foreground">{t("rev.sug.hint")}</Label>
            <div className="flex gap-2">
              <Input id="sug-hint" value={hint} onChange={(e) => setHint(e.target.value)} autoFocus
                placeholder={t("rev.sug.hintPlaceholder")} className="h-8 text-[13px]" />
              <Button type="submit" size="sm" className="h-8" disabled={run.isPending}>
                {options.length ? <RefreshCw /> : <Sparkles />}
                {options.length ? t("rev.sug.again") : t("rev.sug.go")}
              </Button>
            </div>
            <label className="flex items-center gap-2 text-xs text-muted-foreground">
              <Checkbox checked={fit} onCheckedChange={(v) => setFit(v === true)} />
              {t("rev.sug.fit")}
            </label>
          </form>
        </div>
        {(run.isPending || options.length > 0) && (
          <div className="flex max-h-[22rem] flex-col gap-1 overflow-y-auto p-2 scrollbar-thin">
            {run.isPending
              ? Array.from({ length: 3 }, (_, i) => (
                <div key={i} className="space-y-2 rounded-lg p-2.5">
                  <Skeleton className="h-4 w-4/5" />
                  <Skeleton className="h-3 w-3/5" />
                </div>
              ))
              : options.map((o, i) => {
                const n = lineLength(o.reading || o.dub, unit)
                return (
                  <button key={i} onClick={() => {
                    onUse(o)
                    setOpen(false)
                  }}
                    className="group flex flex-col gap-1 rounded-lg p-2.5 text-left transition-colors hover:bg-muted">
                    <span className="flex items-start gap-2">
                      <span className="flex-1 text-[14px] leading-snug font-medium">{o.dub}</span>
                      <span className={cn("tabular shrink-0 text-[11px] font-bold",
                        n > max * 1.3 ? "text-bad" : n > max ? "text-warn-ink" : "text-muted-foreground")}>
                        {n}/{max}
                      </span>
                    </span>
                    {o.note && <span className="text-xs text-muted-foreground">{o.note}</span>}
                    <span className="text-[11px] font-bold text-brand opacity-0 transition-opacity group-hover:opacity-100">
                      {t("rev.sug.use")}
                    </span>
                  </button>
                )
              })}
          </div>
        )}
      </PopoverContent>
    </Popover>
  )
}
