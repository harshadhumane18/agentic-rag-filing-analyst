"""Evaluation CLI.

generate-templates    write unanswerable + team-note golden questions
"""

import argparse
import sys
from pathlib import Path

from filing_analyst.corpus.manifest import load_corpus
from filing_analyst.evals.gen_templates import generate_team_note_questions, generate_unanswerable
from filing_analyst.evals.golden import GOLDEN_ROOT, write_jsonl

CONFIG = Path("config")
VERSION = "v1"


def generate_templates() -> int:
    corpus = load_corpus(CONFIG / "corpus.yaml")
    out = GOLDEN_ROOT / VERSION
    unanswerable, notes = generate_unanswerable(corpus), generate_team_note_questions()
    write_jsonl(out / "unanswerable.jsonl", unanswerable)
    write_jsonl(out / "team_note.jsonl", notes)
    print(f"wrote {len(unanswerable)} unanswerable and {len(notes)} team-note questions to {out}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="filing_analyst.scripts.evals")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate-templates")
    args = parser.parse_args()
    if args.cmd == "generate-templates":
        sys.exit(generate_templates())


if __name__ == "__main__":
    main()
