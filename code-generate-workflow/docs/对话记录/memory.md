2026.4.24:

对话总结
一、起点与脉络
起点是在前一阶段 E00 login 页 ✅ PASS（5/5 命中）后，用户主动提出 SoM（Set-of-Mark）思路 ——"获取页面大小+在图中标位置"，让 LLM 按编号选择而非自己找坐标。

整体脉络：

SoM 思路确认（正是微软 Set-of-Mark prompting）
发现 browser-use 内置 
python_highlights.py
 可复用
PoC 速成 → 踩坑 DPR/坐标系 → 标签遮挡 → 集成到主流程
用户反馈"框位置不对" → 启发式 DPR 失效 → CDP 查真实值根治
用户追问"实际运行时能否自动化"
澄清修复方案是应用层自动化（非框架层集成）
用户追问"browser-use 运行时能否用上这个标注图"
跑 explore.py 实测 + 读源码，翻转认知
二、关键技术成果
DPR 自动化修复（已完成）

根因：启发式估算把 JD 登录页误判为 DPR=2.0（实际 1.89），框偏 ~90px
三处联动：
schemas.py
 加 device_pixel_ratio + css_viewport
capture.py
 通过 CDP Runtime.evaluate("window.devicePixelRatio") 查真值
visualize_som.py
 三级 fallback：meta → css/img 反推 → 启发式
验证：DPR=1.89，12/12 元素正确标注，✅ PASS
自动化性质澄清

是应用层方案——没改 browser-use 源码，只通过它提供的 CDP 会话发 JS。好处：升级/换底层库都不冲突。

三、重大认知翻转
跑 explore.py + 读源码 
screenshot_watchdog.py:60
 发现：

browser-use 截图前会调用 remove_highlights()，注释明说"不污染 LLM 视觉输入"。

所以 LLM 实际看到的是纯净截图 + 文本 [index] 伪 HTML，不是 SoM 图。highlight_elements 只给人类 debug 用。

四、产出文件一览
| 文件 | 状态 |
|---|---|
| 
labE00/schemas.py
 | ✅ 加 DPR 字段 |
| 
labE00/capture.py
 | ✅ CDP 查 DPR + SoM 调用 |
| 
labE00/visualize_som.py
 | ✅ 三级 fallback + 外置标签 |
| artifacts/20260424_193814/login/run{1,2}/screenshot_som.png | ✅ DPR=1.89 正确版 |
| artifacts/20260424_200717/screenshots/step_*.png | ✅ explore 纯净截图 |
| findings/F000-visual-dom-feasibility.md | ❌ 待写 |