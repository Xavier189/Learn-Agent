# Skills

This directory holds **Skill packages** consumed by the Page Agent extension. Each subdirectory is one skill; ship a skill to the extension by zipping the folder and uploading the ZIP from the side panel.

## Layout

```
skills/
├── README.md                       this file
└── example-crm-outbound-call/
    ├── SKILL.md                    YAML frontmatter + Markdown body
    └── atoms.json                  atoms / macros / states (same shape as a ToolSetManifest's executable subset)
```

## Building a ZIP

From this directory:

```bash
cd skills
zip -r /tmp/example-crm-outbound-call.zip example-crm-outbound-call
```

A wrapping top-level folder is fine — the parser tolerates either layout.

## Loading

1. Open the extension side panel.
2. Click the **Skills** button in the header.
3. Drop the ZIP, or click the upload area to pick it from disk.

The parser validates SKILL.md frontmatter and atoms.json against a Zod schema and refuses incomplete bundles. Errors are surfaced inline — `field` tells you which file to fix (`frontmatter`, `body`, `atoms`, or `zip` for structural problems).

## Frontmatter cheat sheet

| Field | Required | Notes |
| --- | :-: | --- |
| `name` | yes | lowercase kebab-case, ≤ 64 chars |
| `description` | yes | third-person summary, ≤ 1024 chars |
| `version` | yes | semver-shaped (`1.2.3`) |
| `sites[]` | yes | each entry needs at least one of `host`, `hostPattern` (`*.foo.com`), `urlContains` |
| `businessDomain` | no | rough category, e.g. `customer-service` |
| `preconditions[]` | no | declared states required before the skill runs |
| `expects[]` | no | states the skill is expected to reach |
| `parameters` | no | keyed by parameter name, each with `type` + `required` |
| `provenance.source` | yes | `agent-explored` \| `human-uploaded` \| `imported` |
| `provenance.recordedAt` | yes | ISO-8601 timestamp |

## atoms.json cheat sheet

Same fields as the executable subset of a `ToolSetManifest`:

- `atoms[]` — primitive DOM operations with stable locators
- `macros[]` — multi-step flows referring to atoms (or other macros) by name
- `states[]` — declared state enum used by `preconditions` / `expectedEffect`

See `packages/toolset/src/manifest.ts` for the full schema. The recorder in `packages/explorer` already produces compatible JSON.

## Phase 1 limits

- Only `SKILL.md` and `atoms.json` are read. `code/`, `rules/`, `examples/` directories are ignored.
- Loaded skills are kept in `chrome.storage.local`; they survive reloads but are scoped to the current browser profile.
- All loaded skills are injected at once. The Phase 2 router will narrow this to top-K matches by site + task description.
