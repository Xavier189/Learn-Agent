# Instructions for Coding Assistants

## Project Overview

This is an npm-workspaces **monorepo** delivering a Chrome extension that turns
business web apps into agent-friendly toolsets via autonomous learning.

The single deliverable is the extension in `packages/extension/`. All other
packages are internal libraries it depends on.

## Workspace Layout

`workspaces` in root `package.json` is in topological order:

```
packages/
├── llms/              # @page-agent/llms             LLM client + retry/error handling
├── page-controller/   # @page-agent/page-controller  DOM ops + visual mask + locator fallback
├── core/              # @page-agent/core             PageAgentCore (headless agent loop)
├── toolset/           # @page-agent/toolset          ToolSetManifest schema + Executor + compile
├── explorer/          # @page-agent/explorer         Recorder + Explorer learning mode
├── mcp/               # @page-agent/mcp              MCP adapter (experimental)
└── extension/         # @page-agent/ext              Chrome extension (WXT + React 19)
```

## Module Boundaries

- **llms** — OpenAI-compatible client. No knowledge of pages or agents.
- **page-controller** — DOM extraction, click/input/select, optional `SimulatorMask`
  visual feedback, stable locators (xpath/css/anchor). No LLM dependency.
- **core** — `PageAgentCore`: tool registration, system prompt assembly, main loop.
  Imports `@page-agent/llms` + `@page-agent/page-controller`.
- **toolset** — `ToolSetManifest` schema (Zod), `compileManifest` (manifest → tools),
  `buildExecutor` (manifest → `{customTools, systemInstructions}` patch for `PageAgentCore`).
- **explorer** — `Explorer` learning agent + `Recorder`. Wraps `PageAgentCore` with
  meta-tools (`begin_macro`, `end_macro`, `annotate_atom`, `snapshot_state`, `ask_user`)
  that capture stable locators and accumulate them into a `ToolSetManifest`.
- **extension** — Side panel (React 19 + Tailwind 4 + shadcn/ui), background SW,
  content + main-world bridge, multi-tab orchestration.

## Development Commands

```bash
npm install            # link workspaces
npm run dev            # WXT dev (loads .output/chrome-mv3-dev/)
npm run build          # build libs that have a build script + zip extension
npm run typecheck      # tsc --noEmit across all workspaces
npm run lint           # ESLint
npm run ci             # local CI (lint + format check + typecheck + build)
npm run cleanup        # rm dist / .output
```

`scripts/build.js` runs in three stages: cleanup → build internal libs (only those
declaring a `build` script) → `npm run zip` in extension. `scripts/ci.js` adds
lint/format/typecheck before that.

## Architectural Highlights

### Two operating modes (extension)

```
┌──────────────────┐    ┌──────────────────────────┐
│  Agent mode      │    │  Explorer (Learning)     │
├──────────────────┤    ├──────────────────────────┤
│ Free-text task   │    │ Structured form + prompt │
│ MultiPageAgent   │    │ MultiPageExplorer        │
│ + optional       │    │ + meta-tools             │
│   manifest       │    │ → produces manifest JSON │
└──────────────────┘    └──────────────────────────┘
```

The mode toggle and manifest enable/disable are independent UI concepts.

### Manifest as optional tool surface

`buildExecutor(manifest, { strict })` produces a `customTools` patch for
`PageAgentCore`. Default = **assist** mode (raw DOM tools stay visible, prompt
nudges LLM toward macros). `strict: true` = native DOM tools hidden, only macros +
`reveal_atoms` reach the page.

### PageController ↔ PageAgent

Async-only. Core delegates DOM work; controller exposes simplified DOM + indexed
operations. See `packages/page-controller/src/PageController.ts`.

### Cross-world DOM access (extension)

`page-controller-main.ts` is injected via `web_accessible_resources` so the
controller runs in the page's main world (where event handlers are visible),
while `RemotePageController` proxies calls from the side panel via `chrome.tabs`.

## Adding a New Feature

### New tool exposed to the agent

1. Implement in `packages/core/src/tools/` (or as a `customTool` injected by the
   extension if it depends on host APIs like tabs).
2. If the tool needs DOM ops, first add the primitive to `PageController` and
   re-export.

### New macro/atom semantics

Schema lives in `packages/toolset/src/manifest.ts` (Zod). Update the schema +
parser, then update `compile.ts` so the new fields produce real tools.

### New extension UI

`packages/extension/src/components/` — React 19, Tailwind 4, shadcn/ui under
`components/ui/`. Side panel root: `entrypoints/sidepanel/App.tsx`.

## Code Standards

- Explicit typing for exported / public APIs.
- All code and comments in **English**.
- Don't hide errors or risks — surface them so users / developers can react.
- Traceability and predictability matter more than success rate.
- Every change should not just implement the feature but also leave the codebase
  cleaner than it was.

## Documentation

- `docs/explorer-executor-guide.md` — End-to-end recording → execution walkthrough.
- `docs/recording-task-template.md` — Template for the structured learning prompt.
- `docs/recording-task-example-crm.md` — Worked CRM-outbound-call example.
- `docs/toolset-spec.md` — `ToolSetManifest` schema reference.
