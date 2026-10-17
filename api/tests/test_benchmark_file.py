import json
from pathlib import Path

from api.rag.manifest import load_manifest

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = ROOT / "eval" / "benchmark" / "phase1_questions.jsonl"
CATEGORIES = {"guidance", "live_status", "location", "out_of_scope"}


def load() -> list[dict]:
    return [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines()]


def test_questions_are_well_formed() -> None:
    questions = load()
    known_docs = {d.id for d in load_manifest(ROOT / "data" / "manifest.toml")}
    assert len({q["id"] for q in questions}) == len(questions)
    assert len(questions) >= 60
    # Half the set is Malayalam (plan, week 2).
    assert sum(q["lang"] == "ml" for q in questions) * 2 == len(questions)
    for q in questions:
        assert q["lang"] in {"en", "ml"}
        assert q["category"] in CATEGORIES
        assert q["answerable"] == (q["category"] != "out_of_scope")
        assert set(q["expected_doc_ids"]) <= known_docs, q["id"]
        if q["category"] == "guidance":
            assert q["expected_doc_ids"], q["id"]
