from __future__ import annotations

import os
from typing import Any
from google import genai
from google.genai import types

from blastradius.analyzer.cache import DiskCache, compute_cache_key
from blastradius.schemas import ContractHypothesis, Language, SlicePair

DEFAULT_MODEL = "gemini-3.8-flash"


class MissingApiKeyError(RuntimeError):
    """Raised when Gemini inference is required but GEMINI_API_KEY is missing."""


def build_contract_prompt(pair: SlicePair) -> str:
    """Build a minimal isolated prompt for a single (CalleeDiff, CallerContext) SlicePair."""
    framework = "pytest" if pair.caller.language == Language.PYTHON else "vitest"
    return (
        "Analyze whether the callee change introduces a silent behavioral contract drift "
        "for the upstream caller (e.g., return shape, nullability, exception type, state mutation, "
        "or boundary condition).\n\n"
        f"Callee ID: {pair.callee.symbol_id}\n"
        f"Caller ID: {pair.caller.symbol_id} (file: {pair.caller.file_path}, "
        f"call line: {pair.edge.call_site_line}, hop distance: {pair.edge.hop_distance})\n"
        f"Target test framework: {framework}\n\n"
        "--- CALLEE BEFORE ---\n"
        f"{pair.callee_before_code}\n\n"
        "--- CALLEE AFTER ---\n"
        f"{pair.callee_after_code}\n\n"
        "--- CALLEE UNIFIED DIFF ---\n"
        f"{pair.unified_diff}\n\n"
        "--- UPSTREAM CALLER SOURCE ---\n"
        f"{pair.caller.source_code}\n\n"
        f"If drift exists, provide a minimal self-contained {framework} test that imports the "
        "caller from the repository, passes on the BEFORE behavior, and fails on the AFTER behavior."
    )


def analyze_slice_pair(
    pair: SlicePair,
    client: Any | None = None,
    cache: DiskCache | None = None,
    model: str = DEFAULT_MODEL,
) -> ContractHypothesis:
    """Query Gemini (or disk cache) for a structured ContractHypothesis on one SlicePair."""
    cache_key = compute_cache_key(pair)
    if cache is not None:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

    if client is None:
        if not os.environ.get("GEMINI_API_KEY"):
            raise MissingApiKeyError(
                "GEMINI_API_KEY is not set. Export your Google AI Studio key "
                "(e.g. `$env:GEMINI_API_KEY='...'` or `export GEMINI_API_KEY=...`) "
                "or run `blastradius demo` for offline mode."
            )
        genai_client = genai.Client()
    else:
        genai_client = client

    prompt = build_contract_prompt(pair)
    config = types.GenerateContentConfig(
        thinking_config=types.ThinkingConfig(thinking_level="low"),
        response_mime_type="application/json",
        response_schema=ContractHypothesis,
    )
    response = genai_client.models.generate_content(
        model=model,
        contents=prompt,
        config=config,
    )

    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, ContractHypothesis):
        hypothesis = parsed
    else:
        hypothesis = ContractHypothesis.model_validate_json(response.text)

    if cache is not None:
        cache.set(cache_key, hypothesis)
    return hypothesis
