"""
JD营销开放平台 - 自动登录脚本
使用 browser-use + Qwen3.6 完成登录（含验证码识别）
"""

import asyncio
import os
import sys
from pathlib import Path

# 项目根目录（src 的上一级）
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 将 browser-use 加入路径
sys.path.insert(0, str(PROJECT_ROOT / "browser-use"))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from browser_use import Agent, BrowserSession, BrowserProfile, ChatAnthropic

# ============== 配置 ==============

# LLM 配置
API_KEY = os.getenv("DASHSCOPE_API_KEY")
# mydamoxing.cn 文档：anthropic 协议不要带 /v1，openai 协议需要带 /v1。
# .env 里写的是 openai 形式（含 /v1），这里自动剥掉，复用同一份配置。
_RAW_BASE_URL = os.getenv("DASHSCOPE_BASE_URL", "https://mydamoxing.cn")
BASE_URL = _RAW_BASE_URL.rstrip("/").removesuffix("/v1")
MODEL = os.getenv("DASHSCOPE_MODEL", "claude-opus-4-7")

# 目标网站
LOGIN_URL = "https://yxka-open.jd.com/signin"
WORKBENCH_URL = "https://yxka-open.jd.com/6/app/interactive-marketing/2352/outbound-call/workbench"

# 登录凭据
USERNAME = "agentClaw"
PASSWORD = "Aa123456"

# ============== 主流程 ==============


async def login():
    """执行登录流程"""

    if not API_KEY:
        print("错误: 请在 .env 中设置 DASHSCOPE_API_KEY")
        return

    print("=" * 50)
    print("JD 营销开放平台 - 自动登录")
    print(f"登录页: {LOGIN_URL}")
    print(f"账号: {USERNAME}")
    print("=" * 50)

    # 初始化 LLM（走 mydamoxing.cn 的 Anthropic 原生协议端点）
    # 关键：base_url 不带 /v1，让 anthropic SDK 自己拼 /v1/messages，
    # 由反代翻译成 Claude 的 tool use → 强制结构化输出，从根上避免
    # 之前 OpenAI 协议下 Claude 输出 "先 prose 再 JSON" 的解析失败。
    llm = ChatAnthropic(
        model=MODEL,
        api_key=API_KEY,
        base_url=BASE_URL,
        temperature=0.0,
    )

    # 浏览器配置（不使用持久化，每次干净启动）
    browser_session = BrowserSession(
        headless=False,
        args=[
            "--use-fake-ui-for-media-stream",      # 自动允许麦克风/摄像头权限弹窗（使用真实设备）
            "--autoplay-policy=no-user-gesture-required",  # 允许自动播放音频
        ],
    )

    # 登录任务描述
    task = f"""
你是 JD 营销开放平台（金融智能客户增长平台）的外呼坐席自动化助手。
请依次完成以下五个阶段的操作。

===== 第一阶段：登录 =====

1. 打开登录页面: {LOGIN_URL}
2. 等待页面完全加载，确认看到页面显示了登录表单。
3. 在用户名输入框中输入: {USERNAME}
4. 在密码输入框中输入: {PASSWORD}
5. 处理验证码图片：
   - 优先做数学题。如果验证码是极其模糊扭曲的字母/数字，直接点击图片刷新。
   - 算出数学运算结果。
6. ⚠️ 验证码有服务端过期时间！以下操作必须在同一个 step 中一次性执行：
   - 在验证码输入框中输入计算结果
   - 等待 2 秒
   - 点击「登录」按钮
7. 判断结果：
   - 成功：URL 跳转离开 {LOGIN_URL}，进入第二阶段
   - 失败：页面仍在登录页，显示错误提示

===== 登录失败重试规则 =====
如果登录失败（验证码错误），按以下步骤重试：
a. 不要重新填写用户名和密码（它们已经正确填好）
b. 点击验证码图片刷新验证码并等待加载
c. ⚠️ 以下必须在同一个 step 中一次性执行：
   - 在验证码输入框中输入新的计算结果（使用 clear:true 清空旧值）
   - 等待 2 秒
   - 点击登录按钮
最多重试 15 次

===== 第二阶段：进入工作台 =====

8. 登录成功后，导航到外呼工作台页面: {WORKBENCH_URL}
9. 等待页面 UI 完全加载


===== 第三阶段：选择外呼任务 =====

13. 在工作台上点击「客户详情」标签页
14. 找到任务选择的下拉框，使用 get_dropdown_options 动作查看所有可选任务
15. 使用 select_dropdown_option 动作选择一个可用的外呼任务
16. 如果 get_dropdown_options 不起作用，尝试直接点击下拉框的 input 元素（不是 span 或 div），等待选项出现后点选
17. 确认已选中任务，点击「确定」按钮

===== 第四阶段：拨号外呼 =====

16. 页面顶部操作栏有三个图标按钮紧挨在一起，但它们完全不同：
    - aria-label="phone" 的 span（anticon-phone，电话图标旋转了 225 度）= 挂断按钮，禁止点击！
    - aria-label="audio" 的 span（anticon-audio，麦克风图标）= 静音按钮，禁止点击！
    - 一个 <img> 图片按钮（在 class 包含 "abYVcCr8i0V1k_eKcNrF" 的 div 里）= 这才是外呼/拨号按钮！
    ⚠️ 外呼按钮不是 anticon-phone！外呼按钮是那个 <img> 元素！
17. 点击那个 <img> 图片按钮（或其父级 div.abYVcCr8i0V1k_eKcNrF）发起外呼
18. 确认已成功发起拨号（页面显示拨号中/呼叫中状态）
19. 确认通话接通，显示通话时长
20. 没打通就继续点那个 <img> 图片按钮重新拨号

===== 注意事项 =====
- 每一步操作后观察页面反馈，确认生效再进行下一步
- 如果某个按钮找不到，仔细浏览页面各区域（侧边栏、顶部导航、弹窗中）
- 遇到弹窗或确认框，根据内容合理点击确认或关闭
- 页面加载慢时耐心等待，不要重复点击
"""

    # 创建 Agent 并执行
    agent = Agent(
        task=task,
        llm=llm,
        browser_session=browser_session,
        use_vision=True,
        max_actions_per_step=6,
    )

    print("\n正在启动浏览器并执行登录...")
    result = await agent.run(max_steps=50)

    print("\n登录流程执行完毕。")
    print("按 Enter 关闭浏览器...")
    input()


if __name__ == "__main__":
    asyncio.run(login())