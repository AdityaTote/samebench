![Samebench — Turn your study material into a live voice lesson.](docs/frontend/assets/lesson-banner.svg)

<p align="center">
  <a href="#how-it-works">How it works</a> ·
  <a href="#a-lesson-in-practice">Example lesson</a> ·
  <a href="#for-developers">Developer guides</a>
</p>

Samebench is a voice tutor that teaches from your own notes, slides, and textbooks. Ask a question out loud, interrupt when something is unclear, and come back tomorrow to pick up where you left off.

![Workspace design showing a suggested lesson on the TCP handshake alongside recent sessions, sources, and notes](docs/frontend/references/desktop/08-workspace.png)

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

Read the summary for a quick recap, open the transcript to revisit the exchange, or follow a source reference back to the page you studied.

Next time you open **Computer Networks**, you have a starting point for the next call — **what happens if the final ACK never reaches the server?**

## For developers

- [Run the web client](web/README.md) · [Set up the backend with Docker Compose](docs/backend-compose.md)
- [Explore the architecture](docs/architecture.md) · [Trace a lesson from PDF to the next call](docs/lesson.md)
- [Browse the engineering guide](docs/README.md) · [Check implementation and verification status](docs/frontend/PROGRESS.md)
