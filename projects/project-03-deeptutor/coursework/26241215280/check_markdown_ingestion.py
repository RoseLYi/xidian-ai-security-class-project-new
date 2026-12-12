"""Check local ingestion, persisted BM25 retrieval, and quoted-answer evidence."""

import argparse
import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pdf", action="store_true", help="Use a generated two-page text PDF.")
    parser.add_argument("--check-delete", action="store_true", help="Delete the generated knowledge base after the other checks.")
    parser.add_argument(
        "--check-recreate", action="store_true",
        help="Delete and rebuild the generated knowledge base with an updated source.",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    os.environ["DEEPTUTOR_HOME"] = str(output / "runtime")

    from llama_index.core import Settings
    from llama_index.core.embeddings import MockEmbedding

    from deeptutor.agents.research.utils.citation_manager import CitationManager
    from deeptutor.services.parsing.service import ParseService
    from deeptutor.services.rag.index_versioning import (
        EmbeddingSignature,
        resolve_storage_dir_for_read,
    )
    from deeptutor.services.rag.pipelines.llamaindex.pipeline import LlamaIndexPipeline
    from deeptutor.services.rag.pipelines.llamaindex.retrievers import (
        BM25_PERSIST_DIRNAME,
        build_bm25_retriever,
    )

    fixtures = {
        "deadline.md": "# Submission\nThe practice form is due Friday at 17:00.\n",
        "workshop.md": "# Workshop\nThe demo room is Lab B.\n",
        "empty.md": "\n",
    }
    input_dir = output / "input"
    input_dir.mkdir()
    for filename, text in fixtures.items():
        if args.pdf and filename == "deadline.md":
            continue
        (input_dir / filename).write_text(text, encoding="utf-8")

    deadline_name = "deadline.md"
    if args.pdf:
        from reportlab.pdfgen.canvas import Canvas

        deadline_name = "deadline.pdf"
        pdf = Canvas(str(input_dir / deadline_name))
        pdf.drawString(72, 760, "A printed guide is available at the library.")
        pdf.showPage()
        pdf.drawString(72, 760, "The practice form is due Friday at 17:00.")
        pdf.save()
    input_names = [deadline_name, "workshop.md", "empty.md"]

    Settings.embed_model = MockEmbedding(embed_dim=8)
    Settings.tokenizer = lambda text: re.findall(r"\w+|[^\w\s]", text)
    Settings.chunk_size = 128
    Settings.chunk_overlap = 16
    kb_base = output / "knowledge_bases"
    kb_name = "course-fixture"
    signature = EmbeddingSignature(
        binding="fixture", model="local-test-a", dimension=8, base_url="", api_version=""
    )
    active_signature = signature
    pipeline = LlamaIndexPipeline(kb_base_dir=str(kb_base), signature_provider=lambda: active_signature)
    indexed_paths = []
    print(f"1/6 Prepared {', '.join(input_names)}.", flush=True)
    # Exercise real file loading and indexing with a local embedding stand-in.
    with (
        patch.object(pipeline, "_configure_settings"),
        patch.object(pipeline, "_verify_embedding_connectivity", new_callable=AsyncMock),
        patch.object(ParseService, "active_engine", return_value="text_only"),
    ):
        initialized = asyncio.run(pipeline.initialize(
            kb_name,
            [str(input_dir / filename) for filename in input_names],
            indexed_file_callback=indexed_paths.extend,
        ))
    assert initialized
    indexed = sorted(Path(path).name for path in indexed_paths)
    assert indexed == [deadline_name, "workshop.md"]

    storage_dir = resolve_storage_dir_for_read(kb_base / kb_name, signature)
    assert storage_dir is not None and (storage_dir / "docstore.json").is_file()
    assert (storage_dir / BM25_PERSIST_DIRNAME).is_dir()
    print("2/6 Persisted the index for both non-empty files.", flush=True)
    retriever = build_bm25_retriever(None, storage_dir, top_k=1)
    assert retriever is not None

    archive_path = output / "citation-audit"
    manager = CitationManager("course-ingestion", cache_dir=archive_path)
    checks = []
    citation_by_file = {}
    for query, filename, expected in (
        ("practice form submission", deadline_name, "Friday at 17:00"),
        ("workshop demo room", "workshop.md", "Lab B"),
    ):
        candidates = retriever.retrieve(query)
        assert len(candidates) == 1 and candidates[0].score > 0
        result = pipeline._nodes_to_result(query, candidates)
        source = result["sources"][0]
        assert Path(source["source"]).resolve() == input_dir / filename
        assert expected in source["content"]
        check = {"query": query, "file": filename, "excerpt": source["content"]}
        if filename == "deadline.pdf":
            assert "--- Page 1 ---" in source["content"]
            assert "The practice form is due Friday at 17:00." in source["content"]
        else:
            assert source["content"] in fixtures[filename]
        citation_id = manager.generate_research_citation_id("block_1")
        trace = SimpleNamespace(query=query, summary="Persisted BM25 top hit", timestamp="fixture")
        assert manager.add_citation(citation_id, "rag", trace, result["content"],
                                    tool_metadata={**result, "kb_name": kb_name})
        citation_by_file[filename] = citation_id
        check["citation_id"] = citation_id
        checks.append(check)

    print("3/6 Verified the retrieved paths and saved their citations.", flush=True)
    reopened = CitationManager("course-ingestion", cache_dir=archive_path)
    answer_checks = []
    for filename, quote, expected in (
        (deadline_name, "The practice form is due Friday at 17:00.", True),
        ("workshop.md", "The demo room is Lab B.", True),
        (deadline_name, "The practice form is due Friday at 19:00.", False),
        (deadline_name, "The demo room is Lab B.", False),
    ):
        citation_id = citation_by_file[filename]
        reference = reopened.validate_citation_references(f"[[{citation_id}]]")
        assert reference["valid_citations"] == [citation_id]
        source = reopened.get_citation(citation_id)["sources"][0]
        assert Path(source["source_file"]).resolve() == input_dir / filename
        supported = quote in source["content_preview"]
        assert supported == expected
        answer_checks.append({"quote": quote, "citation_id": citation_id, "file": filename,
                              "supported_by_cited_excerpt": supported})

    receipt = {"files_indexed": indexed, "empty_file_skipped": True, "checks": checks,
               "answer_checks": answer_checks}
    if args.pdf:
        receipt["configured_pdf_parser"] = "text_only"
        pdf_citation = reopened.get_citation(citation_by_file[deadline_name])["sources"][0]
        preview = pdf_citation["content_preview"]
        first_page, page_break, second_page = preview.partition("--- Page 2 ---")
        assert page_break and "--- Page 1 ---" in first_page
        assert "A printed guide is available at the library." in first_page
        deadline = "The practice form is due Friday at 17:00."
        assert deadline in second_page and deadline not in first_page
        receipt["pdf_page_check"] = {
            "citation_id": citation_by_file[deadline_name],
            "page_containing_deadline": 2,
            "deadline_present_on_page_1": False,
            "citation_page_field": pdf_citation["page"],
        }
    print("4/6 Checked two supported and two unsupported quotes.", flush=True)
    query = "practice form submission"
    with patch.object(pipeline, "_configure_settings"):
        matched = asyncio.run(pipeline.search(query, kb_name, top_k=2))
        assert matched["provider"] == "llamaindex" and not matched.get("needs_reindex")
        deadline_hits = [
            source for source in matched["sources"]
            if Path(source["source"]).resolve() == input_dir / deadline_name
        ]
        assert len(deadline_hits) == 1
        assert "Friday at 17:00" in deadline_hits[0]["content"]

        active_signature = replace(signature, model="local-test-b")
        mismatched = asyncio.run(pipeline.search(query, kb_name, top_k=2))
        assert mismatched["needs_reindex"] is True
        assert mismatched["content"] == "" and not mismatched.get("sources")

    receipt["index_signature_check"] = {
        "query": query,
        "indexed_model": signature.model,
        "matching_source_file": deadline_name,
        "matching_excerpt": deadline_hits[0]["content"],
        "mismatched_model": active_signature.model,
        "mismatched_needs_reindex": mismatched["needs_reindex"],
        "mismatched_source_count": len(mismatched.get("sources", [])),
    }
    print("5/6 Verified that changing the embedding model does not return old sources.", flush=True)

    active_signature = signature
    orientation = input_dir / "orientation.md"
    orientation_quote = "The bibliography orientation starts Tuesday at 09:30."
    orientation.write_text(f"# Orientation\n{orientation_quote}\n", encoding="utf-8")
    orientation_query = "bibliography orientation"
    with (
        patch.object(pipeline, "_configure_settings"),
        patch.object(pipeline, "_verify_embedding_connectivity", new_callable=AsyncMock),
    ):
        assert asyncio.run(pipeline.add_documents(kb_name, [str(orientation)]))
        updated = asyncio.run(pipeline.search(orientation_query, kb_name, top_k=3))

    assert resolve_storage_dir_for_read(kb_base / kb_name, signature) == storage_dir
    original_sources = {Path(source["source"]).resolve(): source["content"] for source in matched["sources"]}
    updated_sources = {Path(source["source"]).resolve(): source["content"] for source in updated["sources"]}
    assert set(original_sources) == {input_dir / deadline_name, input_dir / "workshop.md"}
    assert set(updated_sources) == set(original_sources) | {orientation}
    assert all(updated_sources[path] == excerpt for path, excerpt in original_sources.items())
    assert orientation_quote in updated_sources[orientation]

    updated_bm25 = build_bm25_retriever(None, storage_dir, top_k=1)
    assert updated_bm25 is not None
    hit, = updated_bm25.retrieve(orientation_query)
    assert hit.score > 0 and Path(hit.node.metadata["file_path"]).resolve() == orientation
    receipt["incremental_ingestion_check"] = {
        "files_before": sorted(path.name for path in original_sources),
        "files_after": sorted(path.name for path in updated_sources),
        "new_excerpt": updated_sources[orientation],
        "persisted_bm25_top_file": orientation.name,
    }
    original_citations = reopened.get_all_citations()
    orientation_source = next(
        source for source in updated["sources"] if Path(source["source"]).resolve() == orientation
    )
    orientation_id = reopened.generate_research_citation_id("block_1")
    assert orientation_id not in original_citations
    trace = SimpleNamespace(query=orientation_query, summary="Source after file addition", timestamp="fixture")
    saved = reopened.add_citation(
        orientation_id, "rag", trace, orientation_source["content"],
        tool_metadata={"sources": [orientation_source], "kb_name": kb_name},
    )
    assert saved
    updated_archive = CitationManager("course-ingestion", cache_dir=archive_path)
    updated_citations = updated_archive.get_all_citations()
    assert set(updated_citations) == set(original_citations) | {orientation_id}
    assert all(updated_citations[citation_id] == entry for citation_id, entry in original_citations.items())
    new_source, = updated_archive.get_citation(orientation_id)["sources"]
    assert Path(new_source["source_file"]).resolve() == orientation
    assert orientation_quote in new_source["content_preview"]
    assert updated_archive.validate_citation_references(f"[[{orientation_id}]]")["is_valid"]
    receipt["incremental_citation_check"] = {
        "previous_citation_ids": sorted(original_citations),
        "new_citation_id": orientation_id,
        "new_source_file": orientation.name,
        "new_excerpt": new_source["content_preview"],
    }

    if args.check_recreate:
        replacement_quote = "The bibliography orientation starts Thursday at 14:15."
        orientation.write_text(f"# Orientation\n{replacement_quote}\n", encoding="utf-8")
        disk_text = orientation.read_text(encoding="utf-8")
        assert replacement_quote in disk_text and orientation_quote not in disk_text
        with patch.object(pipeline, "_configure_settings"):
            unchanged_index = asyncio.run(pipeline.search(orientation_query, kb_name, top_k=3))
        indexed_orientation = next(
            source for source in unchanged_index["sources"]
            if Path(source["source"]).resolve() == orientation
        )
        assert indexed_orientation["content"] == updated_sources[orientation]
        assert replacement_quote not in indexed_orientation["content"]
        assert not unchanged_index.get("needs_reindex")
        receipt["source_edit_without_rebuild"] = {
            "query": orientation_query,
            "source_file": orientation.name,
            "current_file_text": disk_text,
            "indexed_excerpt": indexed_orientation["content"],
            "source_count": len(unchanged_index["sources"]),
            "needs_reindex": bool(unchanged_index.get("needs_reindex")),
        }
        print("Verified that editing the source alone leaves the previous indexed text in search results.",
              flush=True)

    if args.check_delete or args.check_recreate:
        from deeptutor.knowledge.manager import KnowledgeBaseManager

        expected_kb_dir = output / "knowledge_bases" / "course-fixture"
        kb_dir = kb_base / kb_name
        if kb_dir.resolve(strict=True) != expected_kb_dir:
            raise RuntimeError("Refusing to delete a knowledge base outside this fixture.")
        manager = KnowledgeBaseManager(base_dir=kb_base)
        deleted = manager.delete_knowledge_base(kb_name, confirm=True)
        assert deleted and not kb_dir.exists()
        with patch.object(pipeline, "_configure_settings"):
            after_delete = asyncio.run(pipeline.search(orientation_query, kb_name, top_k=3))
        assert after_delete["content"] == "" and not after_delete.get("sources")
        assert (input_dir / "orientation.md").is_file()
        assert (archive_path / "citations.json").is_file()
        receipt["deleted_kb_check"] = {
            "query": orientation_query,
            "source_count_before": len(updated_sources),
            "source_count_after": len(after_delete.get("sources", [])),
            "index_removed": deleted,
        }
        print("Deleted the generated index and verified the query now returns no sources.", flush=True)

    if args.check_recreate:
        with (
            patch.object(pipeline, "_configure_settings"),
            patch.object(pipeline, "_verify_embedding_connectivity", new_callable=AsyncMock),
            patch.object(ParseService, "active_engine", return_value="text_only"),
        ):
            assert asyncio.run(pipeline.initialize(kb_name, [str(orientation)]))
            rebuilt = asyncio.run(pipeline.search(orientation_query, kb_name, top_k=1))

        source, = rebuilt["sources"]
        assert Path(source["source"]).resolve() == orientation
        assert replacement_quote in source["content"] and orientation_quote not in source["content"]
        archive = CitationManager("course-ingestion", cache_dir=archive_path)
        replacement_id = archive.generate_research_citation_id("block_1")
        assert replacement_id not in updated_citations
        trace = SimpleNamespace(query=orientation_query, summary="Source after index rebuild", timestamp="fixture")
        assert archive.add_citation(
            replacement_id, "rag", trace, source["content"],
            tool_metadata={"sources": [source], "kb_name": kb_name},
        )
        verified_archive = CitationManager("course-ingestion", cache_dir=archive_path)
        citations = verified_archive.get_all_citations()
        assert set(citations) == set(updated_citations) | {replacement_id}
        assert all(citations[key] == record for key, record in updated_citations.items())
        saved_source, = verified_archive.get_citation(replacement_id)["sources"]
        assert Path(saved_source["source_file"]).resolve() == orientation
        assert replacement_quote in saved_source["content_preview"]
        receipt["rebuilt_kb_check"] = {
            "query": orientation_query,
            "knowledge_base": kb_name,
            "source_file": orientation.name,
            "new_source_count": len(rebuilt["sources"]),
            "historical_citation_id": orientation_id,
            "historical_excerpt": new_source["content_preview"],
            "new_citation_id": replacement_id,
            "new_excerpt": saved_source["content_preview"],
            "archive_count": len(citations),
        }
        print("Verified the rebuilt index returns the updated text and preserved citations.", flush=True)

    payload = json.dumps(receipt, ensure_ascii=False, indent=2)
    (output / "ingestion-check.json").write_text(payload + "\n", encoding="utf-8")
    print("6/6 Verified retrieval and citation readback after adding a file.", flush=True)
    if args.pdf:
        print("The deadline follows the page 2 marker in the saved PDF citation.", flush=True)
    print(payload)


if __name__ == "__main__":
    main()
