"""Fill {{layer.metric}} placeholders in *.template.md files from outputs/metrics.json,
so every number in the README and career drafts matches the latest run."""
import json
import re
from pathlib import Path

m = json.loads(Path("outputs/metrics.json").read_text())
ai = Path("outputs/ai_review_metrics.json")
n_auto = round(m["ml"]["auto_match_rate"] * m["ml"]["payments"])
m["ml"]["auto_count"] = n_auto
m["ml"]["precision_lower_95"] = 1 - 3 / n_auto   # rule of three: 0 errors in n -> 95% upper bound 3/n
if ai.exists():
    m["ai"] = json.loads(ai.read_text())


def fmt(key: str, v):
    if v is None:
        return "n/a"
    if "precision" in key:
        return f"{v:.2%}"
    if any(k in key for k in ("rate", "recall", "top1", "top3", "correct", "accuracy")):
        return f"{v:.1%}"
    return str(v)


def value(path: str):
    cur = m
    for p in path.split("."):
        cur = cur[p]
    return fmt(path, cur)


for t in Path(".").rglob("*.template.md"):
    text = re.sub(r"\{\{([\w.]+)\}\}", lambda x: value(x.group(1)), t.read_text(encoding="utf-8"))
    out = t.with_name(t.name.replace(".template", ""))
    out.write_text(text, encoding="utf-8")
    print("wrote", out)
