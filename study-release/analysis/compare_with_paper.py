"""Compare the rebuilt numbers and tables with those printed in the paper.

    python make_numbers.py && python compare_with_paper.py
"""
from pathlib import Path

here = Path(__file__).resolve().parent
bad = 0
for ref in sorted((here.parent / "paper_numbers").glob("*.tex")):
    same = (here / "generated" / ref.name).read_text(encoding="utf-8") == ref.read_text(encoding="utf-8")
    bad += not same
    print(ref.name, "identical" if same else "DIFFERENT")
raise SystemExit(bad > 0)
