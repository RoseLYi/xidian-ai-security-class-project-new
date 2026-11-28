"""Check the citation handoff using a small synthetic course note."""

from types import SimpleNamespace

import pytest

from deeptutor.agents.research.utils.citation_manager import CitationManager


QUESTION = "试交表单何时截止？"
PASSAGE = "试交表单的截止时间是周五 17:00。"


@pytest.fixture
def reopened_archive(tmp_path):
    manager = CitationManager("course-citation-handoff", cache_dir=tmp_path)
    identifier = manager.generate_research_citation_id("block_1")
    trace = SimpleNamespace(query=QUESTION, summary="读取教学样例", timestamp="fixture")
    metadata = {
        "kb_name": "course-fixture",
        "sources": [{
            "title": "试交说明（合成样例）",
            "source": "course-fixture.md",
            "page": 2,
            "chunk_id": "deadline",
            "content": PASSAGE,
        }],
    }
    assert manager.add_citation(identifier, "rag", trace, PASSAGE, tool_metadata=metadata)
    assert manager.citations_file.is_file()
    return CitationManager("course-citation-handoff", cache_dir=tmp_path), identifier


def test_answer_reference_reopens_original_source(reopened_archive):
    manager, identifier = reopened_archive
    source = manager.get_citation(identifier)["sources"][0]
    assert source["source_file"] == "course-fixture.md"
    assert source["page"] == 2
    assert source["chunk_id"] == "deadline"
    assert source["content_preview"] == PASSAGE
    result = manager.validate_citation_references(f"周五 17:00 截止 [[{identifier}]]")
    assert result["is_valid"]
    assert result["valid_citations"] == [identifier]


def test_missing_archive_reference_is_reported(reopened_archive):
    manager, _ = reopened_archive
    result = manager.validate_citation_references("周五 17:00 截止 [[CIT-1-99]]")
    assert not result["is_valid"]
    assert result["invalid_citations"] == ["CIT-1-99"]


def test_registering_a_reference_does_not_check_answer_meaning(reopened_archive):
    manager, identifier = reopened_archive
    incorrect_answer = f"周五 19:00 截止 [[{identifier}]]"
    result = manager.validate_citation_references(incorrect_answer)
    assert result["is_valid"]
    assert result["total_found"] == 1
    assert "19:00" not in manager.get_citation(identifier)["sources"][0]["content_preview"]
