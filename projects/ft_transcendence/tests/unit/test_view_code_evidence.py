from uuid import uuid4

from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import views


def test_extracts_real_definitions_and_links_only_current_grounded_findings():
    snapshot = s.CodeSnapshotPayload(
        repository_id="repo",
        base_commit_sha="1" * 40,
        head_commit_sha="2" * 40,
        context_pack_id=uuid4(),
        coverage="FULL_SNAPSHOT",
        modified_files=[
            {
                "file_path": "src/tool.py",
                "change_type": "MODIFIED",
                "content_at_commit": "def export():\n    return 1\n",
            }
        ],
        extracted_ast_edges=[
            {
                "source_symbol": "ghost",
                "target_symbol": "unverified",
                "relation_type": "CALLS_AST",
                "file_path": "src/tool.py",
                "line_start": 1,
                "line_end": 2,
            }
        ],
    )
    graph = views.Graph(
        {
            "T": s.GraphNodeView(node_id="T", node_type="TASK", revision=1, title="T"),
            "C": s.GraphNodeView(node_id="C", node_type="CONTRACT", revision=3, title="C"),
        },
        {},
        [],
    )
    finding = s.DriftFinding(
        node_id="C",
        revision=3,
        category="MATCH",
        explanation="Export exists",
        evidence_locations=["src/tool.py:1"],
        confidence=0.73,
    )
    views._attach_snapshot(
        graph,
        "T",
        snapshot,
        [
            finding,
            finding.model_copy(update={"revision": 2, "confidence": 0.99}),
            finding.model_copy(update={"node_id": "hidden"}),
            finding.model_copy(update={"evidence_locations": ["src/tool.py:33"]}),
        ],
    )
    titles = {i.title for i in graph.nodes.values()}
    assert "ghost" not in titles and "unverified" not in titles
    assert any("export" in t for t in titles)
    assert (graph.coverage, graph.commit) == ("CHANGED_FILES", "2" * 40)
    assert graph.extractor and "src/tool.py:1" in graph.locations.values()
    inferred = [e for e in graph.edges if e.provenance == "INFERRED"]
    assert [(e.target_node_id, e.confidence) for e in inferred] == [("C", 0.73)]
    assert any(e.provenance == "EXTRACTED" and e.relation_type == "DEFINES_STRUCT" for e in graph.edges)
