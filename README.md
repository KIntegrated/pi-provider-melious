# pi-provider-melious

A [pi](https://github.com/earendil-works/pi) extension that registers
[Melious](https://melious.ai/) as an OpenAI-compatible LLM provider.

**Fork:** <https://github.com/KIntegrated/pi-provider-melious>
**Upstream:** <https://github.com/chartinger/pi-provider-melious>

## What it does

- Registers the `melious` provider via the recommended `createProvider()` form.
- Uses pi's built-in `openai-completions` streaming implementation.
- Auth is handled by pi: a stored `melious` credential in `auth.json`, the
  `MELIOUS_API_KEY` environment variable, or `/login melious`.
- Fetches the live Melious chat model catalog (`/models?include_meta=true`):
  - seeded eagerly at startup when a key is present, so models appear
    immediately (no "no models available" warning);
  - refreshed dynamically via `fetchModels` after `/login`.

## Install

Install this fork (it carries the live-catalog fixes that upstream 0.2.0
lacks — see [What this fork adds](#what-this-fork-adds)):

```bash
pi install git:github.com/KIntegrated/pi-provider-melious
```

`pi update --extensions` moves a branch install to the fork's latest commit.
For a reproducible install, pin the commit instead:

```bash
pi install git:github.com/KIntegrated/pi-provider-melious@<commit>
```

The upstream npm package is still available, but it reports every model as
non-reasoning and text-only:

```bash
pi install npm:pi-provider-melious
```

To try the fork without installing:

```bash
pi -e git:github.com/KIntegrated/pi-provider-melious
```

Then, once per machine:

```bash
pi /login melious         # stores the key in ~/.pi/agent/auth.json
# or
export MELIOUS_API_KEY=...
```

## Usage

```bash
pi --list-models
pi --provider melious --model <id> "hello"
```

In interactive mode use `/model` to pick a Melious model.

## What this fork adds

On top of upstream `0.2.0`:

- Reads the current catalog schema: `_meta.reasoning_type`
  (`reasoning` / `hybrid` / `non_reasoning`) and `_meta.input_modalities`,
  with the old `_meta.capabilities.*` fields kept as a fallback. Without this
  every model was declared non-reasoning and text-only, so `/thinking` only
  offered `off` and images were rejected.
- Maps pi thinking levels to Melious: `reasoning` models are always-on (no
  `off`), `hybrid` models map `off` to `reasoning_effort: "none"`, and
  `xhigh` / `max` are exposed (Melious accepts both; pi hides them unless
  `thinkingLevelMap` names them).
- Keeps the `system` role (`compat.supportsDeveloperRole: false`). This is
  defensive: pi only sends the OpenAI `developer` role for providers detected
  as OpenAI, and the current Melious API accepts it anyway.

## Orchestrators that do not load pi extensions

Archon (and any `pi -ne` invocation) does not load extensions, so it reads the
static `melious` provider in `~/.pi/agent/models.json` instead of this
extension. Those entries must carry the same fields the extension derives
(`reasoning`, `input`, `thinkingLevelMap`, `compat`); a stale entry silently
keeps a model marked non-reasoning and text-only, and hides `xhigh`/`max`.

The fork ships a sync tool:

```bash
python3 scripts/sync-models-json.py                 # update the ids already listed
python3 scripts/sync-models-json.py --all           # add every catalog chat model
python3 scripts/sync-models-json.py --model glm-5.3-flash
python3 scripts/sync-models-json.py --dry-run       # print, write nothing
```

It reads the key from `MELIOUS_API_KEY` or `~/.pi/agent/auth.json`, backs up
`models.json`, and writes the derived `reasoning`, `input`,
`thinkingLevelMap` and `compat` fields. Re-run it after upgrading the
extension or when a model's capabilities change.

## Notes / gotchas

- **Stale local config silently wins.** A hand-written `melious` provider in
  `~/.pi/agent/models.json` (its `models` / `modelOverrides` replace catalog
  entries) or a cached catalog in `~/.pi/agent/models-store.json` is restored
  before the live fetch and can keep models marked non-reasoning/text-only.
  For `models-store.json`, delete the `melious` entry after changing the
  extension (it is only a cache). The `models.json` entry is **required** for
  orchestrators — re-sync it with `scripts/sync-models-json.py` instead of
  deleting it.
- Melious rejects `reasoning_effort: "none"` on some always-on models
  (e.g. `qwen3.8-max`), which is why `off` is only mapped for hybrids.
- Turning thinking off is best-effort on hybrids: some backends still emit a
  few reasoning tokens.
- Melious prices are in EUR; pi treats catalog costs as USD.
- The catalog sends `max_output_tokens: null`, so most models fall back to
  8192 (DeepSeek V4 to 393216).

- `createProvider` does **not** stamp `provider`, `baseUrl`, or `api` onto
  models. Each catalog entry must carry them itself. Omitting `provider`
  crashes the `/model` selector sort; omitting `baseUrl` crashes streaming
  with `Cannot read properties of undefined (reading 'includes')`.
- Only one extension may register the `melious` provider id. Do not ship the
  old `melious.ts` alongside this one.
- Credentials live per-machine in `~/.pi/agent/auth.json` / env vars; they are
  never part of the package.

## Development

```bash
npm install
npm run typecheck
```

## Layout

```
extensions/melious-provider.ts   # the extension entry point
package.json                     # pi package manifest + metadata
```

## License

MIT — see [LICENSE](LICENSE).