"""Check Markdown import and reopening a persisted BM25 index offline."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
from unittest.mock import AsyncMock, patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    os.environ["DEEPTUTOR_HOME"] = str(output / "runtime")

    from llama_index.core import Settings
    from llama_index.core.embeddings import MockEmbedding

    from deeptutor.services.rag.index_versioning import resolve_storage_dir_for_read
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
        (input_dir / filename).write_text(text, encoding="utf-8")

    Settings.embed_model = MockEmbedding(embed_dim=8)
    Settings.tokenizer = lambda text: re.findall(r"\w+|[^\w\s]", text)
    Settings.chunk_size = 128
    Settings.chunk_overlap = 16
    kb_base = output / "knowledge_bases"
    kb_name = "course-fixture"
    pipeline = LlamaIndexPipeline(kb_base_dir=str(kb_base), signature_provider=lambda: None)
    indexed_paths = []
    print("1/3 Created two text fixtures and an empty file.", flush=True)
    # Exercise real file loading and indexing with a local embedding stand-in.
    with patch.object(pipeline, "_configure_settings"), patch.object(
        pipeline, "_verify_embedding_connectivity", new_callable=AsyncMock
    ):
        initialized = asyncio.run(pipeline.initialize(
            kb_name,
            [str(input_dir / filename) for filename in fixtures],
            indexed_file_callback=indexed_paths.extend,
        ))
    assert initialized
    indexed = sorted(Path(path).name for path in indexed_paths)
    assert indexed == ["deadline.md", "workshop.md"]

    storage_dir = resolve_storage_dir_for_read(kb_base / kb_name, None)
    assert storage_dir is not None and (storage_dir / "docstore.json").is_file()
    assert (storage_dir / BM25_PERSIST_DIRNAME).is_dir()
    print("2/3 Persisted the index for both non-empty files.", flush=True)
    retriever = build_bm25_retriever(None, storage_dir, top_k=1)
    assert retriever is not None

    checks = []
    for query, filename, expected in (
        ("practice form submission", "deadline.md", "Friday at 17:00"),
        ("workshop demo room", "workshop.md", "Lab B"),
    ):
        candidates = retriever.retrieve(query)
        assert len(candidates) == 1 and candidates[0].score > 0
        result = pipeline._nodes_to_result(query, candidates)
        source = result["sources"][0]
        assert Path(source["source"]).resolve() == input_dir / filename
        assert expected in source["content"] and source["content"] in fixtures[filename]
        checks.append({"query": query, "file": filename, "excerpt": source["content"]})

    receipt = {"files_indexed": indexed, "empty_file_skipped": True, "checks": checks}
    payload = json.dumps(receipt, ensure_ascii=False, indent=2)
    (output / "ingestion-check.json").write_text(payload + "\n", encoding="utf-8")
    print("3/3 Reopened the index and checked the two source paths and excerpts.", flush=True)
    print(payload)


if __name__ == "__main__":
    main()
