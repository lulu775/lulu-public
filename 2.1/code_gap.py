# -*- coding: utf-8 -*-
"""DEPRECATED — use selfaudit.py (whole picture) / lexcheck.py (code).

Why retired: this script judged "known" by jieba tokens and "has content" by a
token index, and jieba shreds identifiers like usage_count / add_edge, so her
knowledge was misjudged as missing (see doc section 34.4). Her own learned
lexicon (self_lexicon.json: whole words + pieces + Chinese words) is the
correct ruler now.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
print("DEPRECATED")
print("  code comprehension -> python lexcheck.py")
print("  overall self-check  -> python selfaudit.py")
print("  science coverage    -> python science_gap.py")
