# Microphone to confirmed playback

[Tutor](README.md) / Live voice pipeline

The model may have generated two sentences while the browser has played only part of the first. Tutor uses confirmed playback to decide what belongs in the transcript and the next response.

## One turn

1. **Listen.** Voice activity detection separates speech from silence. Turn detection decides whether a pause ends a thought. Stream audio to STT, use partials for responsiveness and settle the learner’s final text once.
2. **Prepare.** Apply current language, topic, goal and recent context. Check the input budget and send a streaming model request.
3. **Act.** Collect complete tool arguments before executing. Validate scope and match each result to its tool-call ID. Send the result with the next inference. Keep tool arguments out of speech.
4. **Speak.** Collect short pronounceable segments. Associate each with original readable text, evidence and response ID. Stream audio while continuing to listen.
5. **Settle.** Reconcile peer progress with sent segments. Save the ordered learner and agent turns. Advance the checkpoint only through contiguous settled turns.

## Five custom processor responsibilities

These are proposed behaviors. Existing Pipecat hooks can provide them where they already expose enough information.

| Responsibility | Position | Acceptance example |
| --- | --- | --- |
| Language management | After finalized recognition | “TTL” leaves the language unchanged. “Explain in Marathi” changes the next response and voice at a safe boundary |
| Context enrichment | Before the inference request | Attach a brief topic and learner summary. Retrieve new evidence through a scoped tool |
| Citation handling | At retrieval and before synthesis | Retain page 4 on the segment. Suppress markers in speech until a request for the source |
| Speech normalization | Immediately before synthesis | Combine split “TT” and “L” into “T T L” for speech. Keep “TTL” in the transcript |
| Response validation | Before synthesis and if needed before output | Reject late frames for interrupted reply 17 while allowing reply 18 and valid control frames |

Forward unrelated control frames once in their original direction. Flush pending text on normal completion and discard unsent fragments on cancellation. Avoid synchronous database calls on the speech path.

## Interruption example

| Stage | Evidence |
| --- | --- |
| Generated | “TTL means time to live. It determines how long the cached copy can remain.” |
| Browser confirmed | “TTL means time to live.” |
| Learner interrupts | “Wait, which page?” |
| Committed agent turn | “TTL means time to live.” with `interrupted=true` and its verified citation |
| Next response | “Page four of Cache basics.” after rechecking access |

Cancel the old inference and synthesis, clear queued text and audio and ask the client to stop playback. Ignore stale progress for discarded segments. Use a single transcript writer to reconcile turn completion and playback events. If word-level alignment is unavailable, retain only confirmed segments.

Bound the write queue and drain confirmed turns before sealing. Restore `session_memory.state_md` through `through_seq` on recovery and replay only later confirmed turns. Test late audio, lost acknowledgements, interrupted tool calls, acronyms split across frames and the learner speaking before the greeting.
