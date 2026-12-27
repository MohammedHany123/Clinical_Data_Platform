"""Recompute the research answer from the raw CSVs, sharing no code with the pipeline.

Usage: python crosscheck.py data
"""
import csv, sys
from datetime import date


def rows(name):
    with open(f"{sys.argv[1]}/{name}.csv", newline="", encoding="utf-8") as f:
        yield from csv.DictReader(f)


def day(text):
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None  # malformed or impossible date


born = {r["Id"]: day(r["BIRTHDATE"]) for r in rows("patients")}
diabetic = {r["PATIENT"] for r in rows("conditions") if r["CODE"] == "44054006"}

first = {}
for r in rows("medications"):
    if "metformin" in r["DESCRIPTION"].lower():
        d = day(r["START"])
        if d:
            first[r["PATIENT"]] = min(d, first.get(r["PATIENT"], d))

eligible = set()
for p, d in first.items():
    if born.get(p) and p in diabetic:
        b = born[p]
        age = d.year - b.year - ((d.month, d.day) < (b.month, b.day))
        if age >= 18:
            eligible.add(p)

matched = {r["PATIENT"] for r in rows("observations")
           if r["CODE"] == "4548-4" and r["PATIENT"] in eligible
           and r["VALUE"] and float(r["VALUE"]) > 5.7
           and (day(r["DATE"]) or date.min) > first[r["PATIENT"]]}

print("Cross-check answer:", len(matched) if len(matched) >= 10 else "suppressed")