import json
from pathlib import Path

artifacts = Path("src/designAgent/artifacts")
dirs = sorted(d for d in artifacts.iterdir() if d.is_dir() and d.name.startswith("2026"))

for d in dirs:
    sf = d / "state.json"
    if not sf.exists():
        continue
    s = json.loads(sf.read_text(encoding="utf-8"))
    tasks = " | ".join(f"{t['id']}:{t['status']}:cg={t.get('codegen_passed','?')}" for t in s["subtasks"])
    # check if any step file exists in flows/steps
    steps_dir = d / "flows" / "steps"
    step_files = list(steps_dir.glob("*.py")) if steps_dir.exists() else []
    print(f"{d.name}  [{tasks}]  steps={len(step_files)}")