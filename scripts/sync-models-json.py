#!/usr/bin/env python3
"""Sync the `melious` provider entries in models.json with the live catalog.

pi extensions are not loaded by orchestrators such as Archon, which read
`~/.pi/agent/models.json` instead. The melious provider therefore needs static
model entries there, and they have to carry the same fields the extension
derives from `_meta` (reasoning, input modalities, thinking levels, compat).

The catalog's capability schema changes over time (it moved from
`capabilities.reasoning` / `capabilities.vision` to `reasoning_type` /
`input_modalities`), so re-run this after upgrading the extension or when a
model starts behaving differently.

Usage:
    sync-models-json.py                 # update the ids already listed in models.json
    sync-models-json.py --all           # add every catalog chat model
    sync-models-json.py --model ID ...  # update/add just these ids
    sync-models-json.py --dry-run       # print the result, write nothing
    sync-models-json.py --file PATH     # use another models.json

The API key comes from MELIOUS_API_KEY or the `melious` credential in
~/.pi/agent/auth.json. The existing models.json is backed up before writing.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import urllib.error
import urllib.request

BASE_URL = "https://api.melious.ai/v1"
DEFAULT_MODELS_JSON = os.path.expanduser("~/.pi/agent/models.json")
DEFAULT_AUTH_JSON = os.path.expanduser("~/.pi/agent/auth.json")
DEFAULT_MAX_TOKENS = 8192
# DeepSeek V4 advertises a 384K (393,216) output limit, which Melious accepts.
DEEPSEEK_V4_MAX_TOKENS = 393216


def read_api_key() -> str:
    key = os.environ.get("MELIOUS_API_KEY")
    if key:
        return key
    try:
        with open(DEFAULT_AUTH_JSON, encoding="utf-8") as fh:
            credential = json.load(fh).get("melious") or {}
    except (OSError, ValueError) as exc:
        raise SystemExit(f"cannot read {DEFAULT_AUTH_JSON}: {exc}")
    if credential.get("type") == "api_key" and credential.get("key"):
        return credential["key"]
    raise SystemExit(
        "no Melious API key: set MELIOUS_API_KEY or run `/login melious`"
    )


def fetch_catalog(api_key: str) -> list[dict]:
    request = urllib.request.Request(
        f"{BASE_URL}/models?include_meta=true",
        headers={"Authorization": f"Bearer {api_key}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"catalog request failed: {exc.code} {exc.read()[:200]!r}")
    except (urllib.error.URLError, ValueError) as exc:
        raise SystemExit(f"catalog request failed: {exc}")
    return [item for item in payload.get("data", []) if (item.get("_meta") or {}).get("type") == "chat"]


def default_max_tokens(model_id: str) -> int:
    return (
        DEEPSEEK_V4_MAX_TOKENS
        if model_id.lower().startswith("deepseek-v4")
        else DEFAULT_MAX_TOKENS
    )


def thinking_level_map(meta: dict) -> dict | None:
    """Mirror thinkingLevelMapFor() in the extension."""
    reasoning_type = meta.get("reasoning_type")
    if reasoning_type == "hybrid":
        return {"off": "none", "xhigh": "xhigh", "max": "max"}
    if reasoning_type == "reasoning":
        return {"off": None, "xhigh": "xhigh", "max": "max"}
    return None


def supports_reasoning(meta: dict) -> bool:
    legacy = (meta.get("capabilities") or {}).get("reasoning")
    if isinstance(legacy, bool):
        return legacy
    return meta.get("reasoning_type") in ("reasoning", "hybrid")


def supports_vision(meta: dict) -> bool:
    legacy = (meta.get("capabilities") or {}).get("vision")
    if isinstance(legacy, bool):
        return legacy
    return "image" in (meta.get("input_modalities") or [])


def model_entry(catalog_model: dict) -> dict:
    meta = catalog_model.get("_meta") or {}
    pricing = meta.get("pricing") or {}
    entry = {
        "id": catalog_model["id"],
        "name": meta.get("display_name") or catalog_model["id"],
        "reasoning": supports_reasoning(meta),
        "input": ["text", "image"] if supports_vision(meta) else ["text"],
        "contextWindow": meta.get("context_length") or 128000,
        "maxTokens": meta.get("max_output_tokens") or default_max_tokens(catalog_model["id"]),
        "cost": {
            "input": pricing.get("input_cost_per_million_eur") or 0,
            "output": pricing.get("output_cost_per_million_eur") or 0,
            "cacheRead": pricing.get("cache_read_cost_per_million_eur") or 0,
            "cacheWrite": 0,
        },
    }
    levels = thinking_level_map(meta)
    if levels:
        entry["thinkingLevelMap"] = levels
    # pi already defaults to system for non-OpenAI base URLs; explicit keeps
    # models.json and extension-derived models identical.
    entry["compat"] = {"supportsDeveloperRole": False}
    return entry


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", default=DEFAULT_MODELS_JSON, help="models.json path")
    parser.add_argument("--model", action="append", default=[], metavar="ID", help="model id to sync (repeatable)")
    parser.add_argument("--all", action="store_true", help="add every catalog chat model")
    parser.add_argument("--dry-run", action="store_true", help="print the result without writing")
    args = parser.parse_args()

    with open(args.file, encoding="utf-8") as fh:
        document = json.load(fh)
    providers = document.setdefault("providers", {})
    provider = providers.setdefault(
        "melious",
        {"name": "melious", "api": "openai-completions", "baseUrl": BASE_URL},
    )
    provider.setdefault("name", "melious")
    provider.setdefault("api", "openai-completions")
    provider.setdefault("baseUrl", BASE_URL)

    existing = provider.get("models") or []
    existing_by_id = {model["id"]: model for model in existing}
    catalog = {item["id"]: item for item in fetch_catalog(read_api_key())}

    if args.all:
        wanted = sorted(catalog)
    elif args.model:
        wanted = list(dict.fromkeys(args.model))
    else:
        wanted = [model["id"] for model in existing]

    missing = [model_id for model_id in wanted if model_id not in catalog]
    if missing:
        raise SystemExit(f"not in the catalog: {', '.join(missing)}")

    updated: list[dict] = []
    for model_id in wanted:
        entry = model_entry(catalog[model_id])
        # Preserve keys a human added that this tool does not manage.
        for key, value in existing_by_id.get(model_id, {}).items():
            if key not in entry and key != "modelOverrides":
                entry[key] = value
        updated.append(entry)
    provider["models"] = updated

    text = json.dumps(document, indent=2) + "\n"
    if args.dry_run:
        sys.stdout.write(text)
        return 0

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = f"{args.file}.bak-{stamp}"
    shutil.copy2(args.file, backup)
    with open(args.file, "w", encoding="utf-8") as fh:
        fh.write(text)
    ids = ", ".join(model["id"] for model in updated)
    print(f"updated melious models in {args.file}: {ids}")
    print(f"backup: {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
