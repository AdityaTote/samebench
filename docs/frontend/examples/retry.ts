// Only attach to replay-safe reads. The HTTP adapter normalizes errors.
export class ReadFailure extends Error {
  constructor(
    readonly kind: "network" | "timeout" | "http" | "aborted" | "invalid",
    readonly status?: number,
    readonly retryAfterMs?: number,
  ) { super(kind) }
}
export function retryAfter(value: string | null, now = Date.now()): number | undefined {
  if (!value?.trim()) return undefined
  const text = value.trim()
  if (/^\d+$/.test(text)) return Number(text) * 1000
  const date = Date.parse(text)
  return Number.isFinite(date) ? Math.max(0, date - now) : undefined
}
export function retryRead(failures: number, err: unknown): boolean {
  if (!(err instanceof ReadFailure) || failures >= 2) return false
  if ((err.retryAfterMs ?? 0) > 30000) return false // show manual recovery time
  if (err.kind === "network" || err.kind === "timeout") return true
  return err.kind === "http" && [408,429,500,502,503,504].includes(err.status ?? 0)
}
export function delayRead(index: number, err: unknown): number {
  const wait = err instanceof ReadFailure ? err.retryAfterMs ?? 0 : 0
  return Math.max(wait, Math.min(8000, 500 * 2 ** index) + Math.random() * 250)
}
export function singleFlight<T>(run: () => Promise<T>) {
  let current: Promise<T> | undefined
  return () => {
    if (!current) {
      current = Promise.resolve().then(run).finally(() => { current = undefined })
    }
    return current
  }
}
