from __future__ import annotations

import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Mapping

from src.services.llm_requirement_parser import LlmRequirementParser
from src.services.codex_client import CodexLLMClient




def build_codex_cli_requirement_llm_parser(
    *,
    settings: Any,
    logger: Any | None = None,
) -> LlmRequirementParser | None:
    enabled = bool(getattr(settings, "llm_codex_enabled", False))
    if not enabled:
        return None

    client = CodexLLMClient(
        prompt_script_path=str(getattr(settings, "codex_prompt_script_path", "./codex-docker/codex_prompt.py")),
        model=str(getattr(settings, "codex_model_override", "") or "").strip() or None,
        timeout_seconds=int(getattr(settings, "codex_timeout_seconds", 120) or 120),
        logger=logger,
    )
    return LlmRequirementParser(
        llm_client=client,
        logger=logger,
        max_existing_blocks_per_call=max(
            1,
            int(getattr(settings, "codex_max_existing_blocks_per_call", 6) or 6),
        ),
        max_failed_existing_block_chunks=getattr(
            settings,
            "codex_max_failed_existing_block_chunks",
            1,
        ),
    )
