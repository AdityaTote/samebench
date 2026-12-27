import { retryRead, delayRead, retryAfter, ReadFailure, singleFlight } from "./retry"
function check(ok: boolean) { if (!ok) throw new Error("Policy assertion failed") }
async function run() {
  check(retryAfter("3") === 3000)
  check(retryAfter("Thu, 01 Jan 1970 00:00:05 GMT", 1000) === 4000)
  check(retryAfter(null) === undefined)
  check(!retryRead(0, new ReadFailure("http", 401)))
  check(!retryRead(0, new ReadFailure("aborted")))
  check(!retryRead(2, new ReadFailure("timeout")))
  check(!retryRead(0, new ReadFailure("http", 429, 32000)))
  check(retryRead(1, new ReadFailure("http", 503)))
  check(delayRead(0, new ReadFailure("http", 429, 3000)) >= 3000)
  let calls = 0
  const renew = singleFlight(async () => ++calls)
  const results = await Promise.all(Array.from({length: 10}, () => renew()))
  check(results.every(n => n === 1))
  check((await renew()) === 2)
  console.log("11 checks passed")
}
void run()
