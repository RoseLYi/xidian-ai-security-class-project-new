"""Exercise the course checkout's BM25 retrieval and citation path offline."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from llama_index.core.schema import TextNode
from llama_index.core.storage.docstore import SimpleDocumentStore

from deeptutor.agents.research.utils.citation_manager import CitationManager
from deeptutor.services.rag.pipelines.llamaindex.retrievers import build_bm25_retriever


NOTES = [
    TextNode(id_="deadline", text="Submission deadline for the practice form is Friday at 17:00.",
             metadata={"source": "course-fixture.md", "page": 2}),
    TextNode(id_="room", text="Workshop briefing takes place in Lab B.",
             metadata={"source": "course-fixture.md", "page": 3}),
    TextNode(id_="loans", text="Return loan equipment to the library desk.",
             metadata={"source": "course-fixture.md", "page": 4}),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=False)

    docstore = SimpleDocumentStore()
    docstore.add_documents(NOTES)
    retriever = build_bm25_retriever(SimpleNamespace(docstore=docstore), output, top_k=1)
    if retriever is None:
        raise RuntimeError("The course environment needs its BM25 dependency for this check.")

    manager = CitationManager("course-bm25-check", cache_dir=output)
    report = []
    for query, expected in [("submission deadline practice form", NOTES[0]),
                            ("workshop briefing room", NOTES[1])]:
        hit = retriever.retrieve(query)[0]
        assert hit.node.node_id == expected.node_id and hit.score > 0
        source = {
            "content": hit.node.text,
            "source": hit.node.metadata["source"],
            "page": hit.node.metadata["page"],
            "chunk_id": hit.node.node_id,
        }
        identifier = manager.generate_research_citation_id("block_1")
        trace = SimpleNamespace(query=query, summary="BM25 top hit", timestamp="fixture")
        assert manager.add_citation(identifier, "rag", trace, hit.node.text,
                                    tool_metadata={"kb_name": "course-fixture", "sources": [source]})
        reopened = CitationManager("course-bm25-check", cache_dir=output)
        saved = reopened.get_citation(identifier)["sources"][0]
        assert saved["source_file"] == expected.metadata["source"]
        assert saved["page"] == expected.metadata["page"]
        assert saved["chunk_id"] == expected.node_id
        assert saved["content_preview"] == expected.text
        assert reopened.validate_citation_references(f"[[{identifier}]]")["is_valid"]
        report.append({"query": query, "retrieved": saved["chunk_id"], "page": saved["page"],
                       "score": float(hit.score), "citation": identifier})

    query = "tuition refund policy"
    candidates = retriever.retrieve(query)
    # This check applies a positive-score rule to the no-match fixture.
    assert all(hit.score is not None and hit.score <= 0 for hit in candidates)
    report.append({"query": query, "positive_score_hits": 0, "citation": None})
    payload = json.dumps(report, indent=2, ensure_ascii=False)
    (output / "retrieval-check.json").write_text(payload + "\n", encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
