import { Check, Copy } from "lucide-react"
import { useEffect, useState } from "react"
import { Button } from "@/components/ui/button"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useT } from "@/lib/i18n"
import { cn } from "@/lib/utils"

export function useCopy() {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const id = setTimeout(() => setCopied(false), 1500)
    return () => clearTimeout(id)
  }, [copied])
  const copy = (text: string) => navigator.clipboard.writeText(text).then(() => setCopied(true), () => {})
  return { copied, copy }
}

export function CopyButton({ text, className }: { text: string; className?: string }) {
  const t = useT()
  const { copied, copy } = useCopy()
  const label = copied ? t("common.copied") : t("common.copy")
  return (
    <Tooltip open={copied ? true : undefined}>
      <TooltipTrigger asChild>
        <Button type="button" variant="ghost" size="icon-xs" aria-label={label} onClick={() => copy(text)}
          className={cn("text-muted-foreground hover:text-foreground", className)}>
          {copied ? <Check className="text-good-ink" /> : <Copy />}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}

/** A shell command to copy and run. */
export function CommandLine({ command, className }: { command: string; className?: string }) {
  return (
    <div className={cn("flex items-center gap-2 rounded-lg border bg-panel py-1 pr-1 pl-3 font-mono text-xs", className)}>
      <span aria-hidden className="text-muted-foreground/60 select-none">$</span>
      <code className="min-w-0 flex-1 truncate">{command}</code>
      <CopyButton text={command} />
    </div>
  )
}
