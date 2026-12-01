"""Text-only parser adapter implementing the ``Parser`` protocol."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Optional

from deeptutor.runtime.isolated_worker import (
    IsolatedWorkerCrashed,
    IsolatedWorkerError,
    run_in_isolated_process_sync,
)
from deeptutor.utils.document_extractor import SUPPORTED_DOC_EXTENSIONS
from deeptutor.utils.document_validator import DocumentValidator

from ...base import ReadinessReport
from ...signature import ParserSignature
from ...types import ParserError

logger = logging.getLogger(__name__)


class TextOnlyParser:
    """Built-in PDF/Office/EPUB/text-file extraction with no external engine."""

    name = "text_only"
    needs_local_models = False

    @classmethod
    def is_available(cls) -> bool:
        return True

    def resolve_config(self) -> dict[str, Any]:
        return {}

    def supported_formats(self) -> frozenset[str]:
        return SUPPORTED_DOC_EXTENSIONS

    def signature(self, _config: dict[str, Any]) -> ParserSignature:
        return ParserSignature.build("text_only", "builtin-v1", {})

    def is_ready(self, _config: dict[str, Any]) -> ReadinessReport:
        return ReadinessReport(ready=True)

    def parse(
        self,
        source_path: Path,
        workdir: Path,
        *,
        config: dict[str, Any],
        on_output: Optional[Callable[[str], None]] = None,
    ) -> None:
        del config
        if on_output:
            on_output(f"Extracting plain text from {Path(source_path).name}...")

        stem = Path(source_path).stem
        output_path = workdir / f"{stem}.md"
        extract_task = "deeptutor.runtime.worker_tasks:extract_document_to_markdown"
        worker_args = (str(source_path), str(output_path))
        limits = {"max_bytes": DocumentValidator.MAX_FILE_SIZE, "max_chars": None}
        try:
            try:
                run_in_isolated_process_sync(extract_task, *worker_args, kwargs=limits)
            except IsolatedWorkerCrashed:
                if Path(source_path).suffix.lower() != ".pdf":
                    raise
                logger.warning(
                    "PDF extraction worker exited unexpectedly for %s. Retrying with pypdf.",
                    Path(source_path).name,
                )
                run_in_isolated_process_sync(
                    extract_task, *worker_args, kwargs={**limits, "prefer_pymupdf": False}
                )
        except (IsolatedWorkerError, OSError) as exc:
            raise ParserError(
                f"text-only extraction failed for {Path(source_path).name}: {exc}"
            ) from exc


__all__ = ["TextOnlyParser"]
