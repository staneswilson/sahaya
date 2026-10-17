"""Compare the two ways of answering in Malayalam on the same questions.

Usage: python -m eval.compare_ml_strategies [--limit 20] [--out eval/results/ml_strategies.csv]

For each Malayalam guidance question, answers with ANSWER_STRATEGY=direct
(LLM writes Malayalam) and =translate (LLM writes English, IndicTrans2
translates), and writes both side by side to a CSV with empty columns for
a Malayalam-speaking reviewer to score fluency, faithfulness and citation
placement (1-5). Keep whichever strategy scores better; record the result
in the README.
"""

import argparse
import asyncio
import csv
import json
import sys
from pathlib import Path

from psycopg_pool import AsyncConnectionPool

from api.agents.answer import AnswerService
from api.config import get_settings
from api.db import configure_async
from api.llm import get_llm
from api.rag.embeddings import get_embedder
from api.rag.search import PgHybridRetriever
from api.translate import get_translator


async def run(questions_path: Path, limit: int, out: Path) -> None:
    settings = get_settings()
    questions = [
        q
        for q in map(json.loads, questions_path.read_text(encoding="utf-8").splitlines())
        if q["lang"] == "ml" and q["category"] == "guidance"
    ][:limit]

    async with AsyncConnectionPool(
        settings.database_url, configure=configure_async, open=False
    ) as pool:
        retriever = PgHybridRetriever(pool, get_embedder(settings))
        llm = get_llm(settings)
        direct = AnswerService(retriever, llm, strategy="direct")
        translate = AnswerService(retriever, llm, strategy="translate", translator=get_translator())

        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "id",
                    "question",
                    "direct_answer",
                    "direct_ms",
                    "translate_answer",
                    "translate_ms",
                    "direct_fluency",
                    "direct_faithful",
                    "translate_fluency",
                    "translate_faithful",
                    "reviewer_notes",
                ]
            )
            for q in questions:
                a = await direct.answer(q["question"], "ml")
                b = await translate.answer(q["question"], "ml")
                writer.writerow(
                    [
                        q["id"],
                        q["question"],
                        a.answer,
                        sum(a.timings_ms.values()),
                        b.answer,
                        sum(b.timings_ms.values()),
                        "",
                        "",
                        "",
                        "",
                        "",
                    ]
                )
                print(f"done {q['id']}")
    print(f"wrote {out}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--questions", type=Path, default=Path("eval/benchmark/phase1_questions.jsonl")
    )
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--out", type=Path, default=Path("eval/results/ml_strategies.csv"))
    args = parser.parse_args()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run(args.questions, args.limit, args.out))


if __name__ == "__main__":
    main()
