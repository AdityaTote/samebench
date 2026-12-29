![Samebench — Turn your study material into a live voice lesson.](docs/frontend/assets/lesson-banner.svg)

<p align="center">
  <a href="#how-it-works">How it works</a> ·
  <a href="#a-lesson-in-practice">Example lesson</a> ·
  <a href="#faq">FAQ</a> ·
  <a href="#run-locally">Run locally</a> ·
  <a href="#help-and-contributions">Get help</a>
</p>

Samebench is a voice tutor that teaches from your own notes, slides, and textbooks. Ask a question out loud, interrupt when something is unclear, and come back tomorrow to pick up where you left off.

![Workspace design showing a suggested lesson on the TCP handshake alongside recent sessions, sources, and notes](docs/frontend/references/desktop/08-workspace.png)

## What would you like to practice?

Sometimes you can recognize every term on a slide and still struggle to explain how the pieces fit together. In Samebench, you can start with the exact page that tripped you up and practice saying the answer in your own words.

| Study goal | Bring along | Try saying |
| --- | --- | --- |
| Prepare for an oral exam | A syllabus and lecture notes | “Ask me one question at a time. Wait for my answer before giving me a hint.” |
| Understand a process | A slide deck | “Walk me through the steps listed on slide 8. What would break if we skipped the second step?” |
| Compare two explanations | A textbook chapter and class notes | “My notes call this a cache miss. Which example in the chapter shows one?” |
| Check your reasoning | A worked example | “Let me explain how I got the answer. Stop me at the first assumption I can’t justify.” |

## How it works

![Relevant passages from your material guide the voice lesson. The conversation becomes a session review, and open questions guide the next lesson.](docs/frontend/assets/lesson-flow.svg)

1. **Create a workspace for a subject.** Upload a PDF, add lecture slides, or paste your notes. Keep related material together so you can study across sources.
2. **Join a voice lesson.** Tell the tutor what you want to understand. Ask for a different example, try explaining it yourself, or ask where to find the answer in your material.
3. **Return to the same workspace.** Review past lessons and continue with a question you left open. The tutor uses what you covered to guide the next conversation.

## A lesson in practice

You’re revising computer networks. Your slides show three arrows between a client and a server. You remember the order, but the last arrow feels redundant.

> **You** Why does TCP need a third message? The server already replied.
>
> **Tutor** The server heard from the client. How does it know its reply made it back?
>
> **You** It doesn’t. Is that what the last ACK tells it?
>
> **Tutor** Exactly. The client sends that ACK to confirm it received the server’s starting sequence number.

| Live lesson | Session review |
| --- | --- |
| ![Live lesson design with the tutor listening and controls for captions, sources, and the microphone](docs/frontend/references/desktop/14-live.png) | ![Session review design with a summary, a question to revisit, and a reference to the original PDF](docs/frontend/references/desktop/16-summary.png) |

*The conversation is illustrative. The screens are Samebench design previews.*

## After the lesson

Read the summary for a quick recap, open the transcript to revisit the exchange, or use the page number in a source reference when available to find the passage in your copy.

Next time you open **Computer Networks**, you have a starting point for the next call — **what happens if the final ACK never reaches the server?**

### What carries over?

A **workspace** holds the material and learning history for a subject. A **session** is one call inside that workspace. You can keep the same sources for a whole course and still revisit each conversation separately.

| When you want to… | Open… |
| --- | --- |
| Remind yourself what you covered | The session summary and any questions marked for review |
| Check the exact wording of an explanation | The transcript, which you can also download as JSON |
| Check a claim against your material | An available source reference in the report or transcript |
| Practice again with another example | A new session in the same workspace |

## FAQ

<details>
<summary><strong>What can I study from?</strong></summary>

Start with pasted text or a file such as a PDF, Word document, slide deck, or Markdown note. The pipeline also supports images, audio, video, and caption files with the corresponding extraction tools installed. Web links and YouTube captions depend on deployment settings. PowerPoint extraction reads text, tables, and [supported native charts](docs/samebench-index/acquisition.md#powerpoint-coverage). It also attempts OCR on embedded pictures. Describe visual relationships in words. Unsupported drawings or low-confidence OCR can prevent publication. Check the source status before joining a lesson.

</details>

<details>
<summary><strong>Can I replace an outdated file without losing my place?</strong></summary>

Yes. If a source already has a searchable version, lessons can keep using it while the replacement is processed. If the replacement fails, the previous version stays available. Check the source status before asking about a change that only appears in the new edition.

</details>

<details>
<summary><strong>What happens if my connection drops?</strong></summary>

The browser tries to reconnect to the same session after a short interruption. Once a session closes, start a new call in the same workspace to continue studying. A transcript and a study report can become available at different times.

</details>

<details>
<summary><strong>Does running Samebench locally keep everything on my machine?</strong></summary>

The local setup runs the application and storage on your machine. The default voice and report workflows also call external providers for speech, conversation, and report generation. Review the [provider configuration](docs/backend-compose.md#configure-once) before using sensitive material.

</details>

## Run locally

**Want to explore the interface first?** Browse the [desktop design previews](docs/frontend/references/desktop) without installing anything.

**Want to study from a file?** You’ll need the web client and backend together. The documented setup uses Linux, Docker Engine with Compose 2.30 or newer, Node.js, and Bun 1.4.5. Use a browser with microphone access for calls.

1. From the repository root, follow [Configure once](docs/backend-compose.md#configure-once) to create local environment files, supply provider credentials, and install the Index and Tutor model assets. Keep credentials out of the web client.
2. Start the backend from the repository root.

   ```sh
   docker compose -f docker-compose.yml up -d --build --wait --wait-timeout 120
   ```

3. In another terminal, start the web client from the repository root.

   ```sh
   cd web
   bun install --frozen-lockfile
   NEXT_PUBLIC_DESK_ORIGIN=http://localhost:8080 \
   NEXT_PUBLIC_TUTOR_ORIGIN=http://localhost:8092 \
     bun run dev
   ```

4. Open [localhost:3000](http://localhost:3000), create an account and a workspace, then paste a short set of notes. Wait until the source is searchable, allow microphone access, and join a lesson. Ask about one detail from the notes. End the call and check the transcript and report.

> **Verification status**
>
> The [local browser tests](docs/frontend/PROGRESS.md#transcript-integrity-fix) exercised audio playback, reconnects, transcript export, and report delivery with simulated speech and report providers. Check live provider responses and audio in your target browser separately.

## Explore the code

| If you’re curious about… | Start here |
| --- | --- |
| How the browser handles a call | [Web client](web/README.md) · Next.js and TypeScript |
| Who can access a workspace or join a session | [Desk](docs/samebench-desk/README.md) · Go |
| How a document becomes searchable | [Index](docs/samebench-index/README.md) · Python |
| How a voice lesson handles interruptions | [Tutor](docs/samebench-tutor/README.md) · Python |
| How a conversation becomes a report | [Recall](docs/samebench-recall/README.md) · Python |

Follow [one PDF through the system](docs/lesson.md) for a worked example, or open the [engineering guide](docs/README.md) for architecture, data models, and API contracts.

## Help and contributions

Check the [web setup guide](web/README.md) for browser configuration and the [backend guide](docs/backend-compose.md) for service setup. If you’re stuck, [search existing issues](https://github.com/AdityaTote/samebench/issues) or [open an issue](https://github.com/AdityaTote/samebench/issues/new) with the steps to reproduce, expected behavior, and what happened. Use a small synthetic example and omit credentials, signed URLs, and private study material.

For a code change, read the [repository guidelines](AGENTS.md) and the instructions in the affected service. Run its checks and describe how you verified the change in your pull request. For documentation changes, see [Maintaining the engineering guide](docs/contributing.md).
