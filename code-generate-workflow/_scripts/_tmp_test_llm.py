"""Test planner with actual system prompt."""
import asyncio
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent / "browser-use"))

from dotenv import load_dotenv
load_dotenv()

from src.designAgent.llm_factory import get_chat_model
from browser_use.llm import SystemMessage, UserMessage

async def main():
    llm = get_chat_model(temperature=0.0)
    print(f"model={llm.model}, base_url={llm.base_url}")
    
    system_path = Path("src/designAgent/planner/prompts/planner_system.md")
    system_text = system_path.read_text(encoding="utf-8")
    
    user_text = (
        "flow_id   : jd_login_yxka\n"
        "start_url : https://yxka-open.jd.com/signin\n"
        "user_prompt: 完成京东言犀外呼操作：登录并进入工作台外呼客户"
    )
    
    print(f"system prompt length: {len(system_text)}")
    print(f"user prompt length: {len(user_text)}")
    print("Calling LLM...")
    
    resp = await llm.ainvoke([
        SystemMessage(content=system_text),
        UserMessage(content=user_text),
    ])
    print(f"completion type: {type(resp.completion)}")
    raw = (resp.completion or "").strip()
    if not raw:
        print("EMPTY RESPONSE!")
        print(f"stop_reason: {resp.stop_reason}")
        print(f"usage: {resp.usage}")
    else:
        print(f"completion (first 500 chars): {raw[:500]}")

if __name__ == "__main__":
    asyncio.run(main())