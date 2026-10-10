"""Does retrieval put an expected source in the top k?

Usage: python -m eval.retrieval_check [--questions eval/benchmark/phase1_questions.jsonl]

Only questions with expected_doc_ids are scored (guidance questions; live
status and location questions are answered by tools, out-of-scope ones
should retrieve nothing useful). Prints hit@k overall and per language,
and lists every miss so you can see whether the fix is more documents,
better chunking or a better query.
"""

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from pathlib import Path

from psycopg_pool import AsyncConnectionPool

from api.config import get_settings
from api.db import configure_async
from api.rag.embeddings import get_embedder
from api.rag.search import PgHybridRetriever


def load_questions(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


async def run(path: Path, top_k: int) -> int:
    settings = get_settings()
    questions = [q for q in load_questions(path) if q.get("expected_doc_ids")]
    hits: dict[str, list[bool]] = defaultdict(list)
    misses: list[tuple[dict, list[str]]] = []

    async with AsyncConnectionPool(
        settings.database_url, configure=configure_async, open=False
    ) as pool:
        retriever = PgHybridRetriever(pool, get_embedder(settings), top_k=top_k)
        for q in questions:
            results = await retriever.search(q["question"])
            got = [r.doc_id for r in results]
            hit = bool(set(got) & set(q["expected_doc_ids"]))
            hits[q["lang"]].append(hit)
            if not hit:
                misses.append((q, got))

    total = [h for lang_hits in hits.values() for h in lang_hits]
    if not total:
        print("no scorable questions")
        return 1
    print(f"hit@{top_k}: {sum(total)}/{len(total)} = {sum(total) / len(total):.0%}")
    for lang, lang_hits in sorted(hits.items()):
        rate = sum(lang_hits) / len(lang_hits)
        print(f"  {lang}: {sum(lang_hits)}/{len(lang_hits)} = {rate:.0%}")
    for q, got in misses:
        print(f"MISS {q['id']}: {q['question']}\n     expected {q['expected_doc_ids']}, got {got}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--questions", type=Path, default=Path("eval/benchmark/phase1_questions.jsonl")
    )
    parser.add_argument("--top-k", type=int, default=6)
    args = parser.parse_args()
    if sys.platform == "win32":  # psycopg's async driver needs the selector loop
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    sys.exit(asyncio.run(run(args.questions, args.top_k)))


if __name__ == "__main__":
    main()
