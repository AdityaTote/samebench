# Samebench frontend handoff

Extract this directory as `docs/frontend/` in the Samebench repository. Start OpenCode at the repository root and paste the contents of [OPENCODE.md](OPENCODE.md). The existing app lives in `web/`. This directory contains references only. It can be removed without breaking a build once the required assets have been copied into web.

## Start with the workspace

Open [the offline gallery](index.html) locally. Select a screen and switch between desktop and mobile. The [component sheet](references/components.png), [original bench logo](assets/Samebench-Logo.svg) and [Tailwind theme](assets/theme.css) are provided separately. The PNGs are static examples with fictional learning data. The gallery controls only change the reference being viewed.

| Question | Read |
| --- | --- |
| What should this look like? | [Design](DESIGN.md) and the matching PNG pair |
| Which screen handles this action? | [Routes and screen states](SCREENS.md) |
| Which files own it? | [Application architecture](ARCHITECTURE.md) |
| How does it talk to Desk and Tutor? | [Integration](INTEGRATION.md) and [method map](desk-routes.md) |
| How do we know it works? | [Verification checklist](VERIFY.md) |
| What should I paste into the coding agent? | [OpenCode brief](OPENCODE.md) |

## Scope and accuracy

These are reconstructed visual references. The original interactive HTML could not be rendered in this workspace. If available, put the original Samebench-Preview.html beside this README and use it for visual differences. The confirmed direction includes warm paper, chalkboard green, burnt orange, the bench logo, Lora, DM Sans, Caveat, nested workspace navigation, persistent internal shell and two onboarding steps. The layout measurements, supporting colors, icons, copy and proposed URL structure are implementation recommendations. The PNGs use DM Sans with Noto Serif and italic serif stand-ins for Lora and Caveat. The application should load the intended fonts.

The backend mapping comes from the current local Samebench checkout. Check contracts and implementation again at build time. The existing Desk contract specifies memory plus a rotating refresh cookie. This handoff recommends keeping that design over persistent browser token storage. The code fragments are integration examples. They do not constitute a production client or a working voice connection.
