#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
python3 -B - <<'PY'
import ast
from collections import Counter
from pathlib import Path
import re


expected = {f"REQ-D{number:02}" for number in range(1, 9)}
goals = Path("docs/specs/GOALS.md").read_text()
features = Path("docs/specs/FEATURES.md").read_text()
index = Path("docs/INDEX.md").read_text()
errors = []


def check_coverage(label, ids):
    missing = expected - set(ids)
    extra = set(ids) - expected
    if missing or extra:
        errors.append(f"{label}: missing {sorted(missing)}, unexpected {sorted(extra)}")


goal_ids = re.findall(r"^\|\s*(REQ-D\d+)\s*\|", goals, re.M)
check_coverage("Goals", goal_ids)
sections = re.split(r"^## (REQ-D\d+)\b", features, flags=re.M)
feature_ids = sections[1::2]
check_coverage("Features", feature_ids)
for req_id, body in zip(feature_ids, sections[2::2], strict=True):
    scenarios = re.findall(r"^ *Scenario(?: Outline)?: [^\n]+\n(.*?)(?=^ *Scenario|^```|\Z)", body, re.M | re.S)
    if "```gherkin" not in body or not scenarios:
        errors.append(f"{req_id} needs a Gherkin scenario")
    for scenario in scenarios:
        for step in ("Given", "When", "Then"):
            if not re.search(rf"^ +{step}\s+\S", scenario, re.M):
                errors.append(f"{req_id} has a scenario missing {step}")

for label, ids in (("Goals", goal_ids), ("Features", feature_ids)):
    for req_id, count in Counter(ids).items():
        if count != 1:
            errors.append(f"{label} defines {req_id} {count} times")

test_ids = []
for path in sorted(Path("tests_blackbox").glob("test_*.py")):
    tree = ast.parse(path.read_text(), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
            continue
        tags = [
            decorator for decorator in node.decorator_list
            if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Name)
            and decorator.func.id == "req"
        ]
        if (len(tags) != 1 or len(tags[0].args) != 1 or tags[0].keywords
                or not isinstance(tags[0].args[0], ast.Constant)
                or not isinstance(tags[0].args[0].value, str)):
            errors.append(f"{path}:{node.lineno}: {node.name} requires one @req tag")
            continue
        test_ids.append(tags[0].args[0].value)
check_coverage("Black-box tests", test_ids)

for target in ("specs/GOALS.md", "specs/FEATURES.md"):
    if f"]({target})" not in index:
        errors.append(f"docs/INDEX.md must link to {target}")

if errors:
    raise SystemExit("\n".join(errors))
print(f"Verified {len(expected)} requirements (REQ-D01–REQ-D08) across goals, Gherkin, and {len(test_ids)} black-box tests.")
PY
