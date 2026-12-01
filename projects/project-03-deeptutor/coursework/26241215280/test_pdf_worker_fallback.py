"""Reproduce a parser worker crash without depending on a native crash."""

from pathlib import Path
from unittest.mock import patch

import pytest

from deeptutor.runtime.isolated_worker import IsolatedWorkerCrashed, IsolatedWorkerError
from deeptutor.services.parsing.engines.text_only.engine import TextOnlyParser
from deeptutor.services.parsing.types import ParserError


def test_pdf_crash_retries_with_pypdf(tmp_path):
    def parse_worker(task, source, output, *, kwargs):
        if kwargs.get("prefer_pymupdf", True):
            raise IsolatedWorkerCrashed("worker exited")
        Path(output).write_text("Page text", encoding="utf-8")

    with patch("deeptutor.services.parsing.engines.text_only.engine.run_in_isolated_process_sync",
               side_effect=parse_worker) as worker:
        TextOnlyParser().parse(tmp_path / "sample.pdf", tmp_path, config={})
    assert worker.call_count == 2
    first, retry = worker.call_args_list
    assert first.args == retry.args
    assert retry.kwargs["kwargs"] == {**first.kwargs["kwargs"], "prefer_pymupdf": False}
    assert (tmp_path / "sample.md").read_text(encoding="utf-8") == "Page text"


@pytest.mark.parametrize(("filename", "failure"), [
    ("sample.pdf", IsolatedWorkerError("parser error")),
    ("sample.docx", IsolatedWorkerCrashed("worker exited")),
])
def test_other_extraction_errors_are_not_retried(tmp_path, filename, failure):
    with patch("deeptutor.services.parsing.engines.text_only.engine.run_in_isolated_process_sync",
               side_effect=failure) as worker:
        with pytest.raises(ParserError, match=str(failure)):
            TextOnlyParser().parse(tmp_path / filename, tmp_path, config={})
    assert worker.call_count == 1
