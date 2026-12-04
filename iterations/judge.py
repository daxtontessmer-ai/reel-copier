#!/usr/bin/env python3
"""Store the Judge score (Claude's own opinion from the frames, not a measurement) in iterations/NNN/scores.json.
  python3 iterations/judge.py NNN SCORE "reason"
"""
import json, os, sys
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), sys.argv[1], "scores.json")
s = json.load(open(p))
s["iteration"] = sys.argv[1]
s["judge"] = {"score": float(sys.argv[2]), "label": "AI opinion, not a measurement", "reason": sys.argv[3]}
json.dump(s, open(p, "w"), indent=1)
