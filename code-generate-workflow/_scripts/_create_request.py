import json, pathlib
p = pathlib.Path(r'D:\Workspace\Projects\Test\joycode_test\artifacts\20260515_140849_jd_login_yxka\aiide_request.json')
data = {
    "flow_id": "20260515_140849_jd_login_yxka",
    "subtask_id": "T01",
    "iteration": 1,
    "evidence_path": "artifacts/20260515_140849_jd_login_yxka/subtasks/T01/evidence.json",
    "rules_path": "src/designAgent/codegen/prompts/synth_system.md",
    "explore_docs_dir": "docs/探索经验",
    "start_url": "https://yxka-open.jd.com/signin",
    "env": {"username": "PLACEHOLDER_USER", "password": "PLACEHOLDER_PASS"},
    "storage_state_in": None,
    "last_failure": None
}
p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
print('aiide_request.json written')