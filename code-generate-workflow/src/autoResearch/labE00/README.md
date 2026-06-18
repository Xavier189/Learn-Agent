# E00 · 简化DOM + 截图 双通道可行性验证

> 对应 [`docs/plan-browseruse.md`](../../../docs/plan-browseruse.md) §2，硬门槛实验。

---

## 0. 和 Agent Demo 的关键差异

E00 **不跑** Agent loop，**不调 LLM**。它只做"静态采样 + 静态分析"，回答 4 个科学问题：

| 问题 | 指标 |
|---|---|
| Q1：简化 DOM 覆盖率？ | `selector_map_size / outer_html_interactive_count` |
| Q2：xpath 跨两次抓取稳定吗？ | `same_xpath_ratio` 、`same_stable_hash_ratio` |
| Q3：能靠"语义标签"反查到正确元素吗？ | 3 个关键控件的命中率 |
| Q4：简化过程丢了多少信息？ | `lost_attributes`（class/src/data-*）在两份 DOM 间的差异 |

不跑 Agent 是因为：
1. 工作台反爬问题会污染指标
2. 静态分析可以用 fixtures 反复回归，不用起 30 分钟的完整会话
3. LLM 因素排除后，才能确定"是不是 browser-use 原生能力不够"

---

## 1. 实验对象（3 个页面 × 2 次抓取 = 6 份样本）

| pages | 描述 | 关键元素（手工清单） |
|---|---|---|
| `login` | 登录页空表单 | 用户名框 · 密码框 · 验证码输入框 · 验证码图片 · 登录按钮 |
| `login_filled` | 填账号密码后 | 上面 5 个 + 记住密码 label + 京东账号登录链接 |
| `captcha_refreshed` | 点击验证码图片刷新后 | 同上，用于观察 `stable_hash` 跨点击前后是否变 |

> 工作台页留到反爬解决后再做。E00 可以只靠登录页也能回答全部 4 个问题。

---

## 2. 目录结构

```
labE00/
├── README.md                  ← 本文件
├── run.py                     ← 入口：navigate → 采样2次 → 分析 → 报告
├── capture.py                 ← 采样器：一次调用输出 1 份 Sample
├── locator.py                 ← 语义→DOM 反查器（不用 LLM，纯规则）
├── analyze.py                 ← 覆盖率/稳定性/信息丢失 3 个指标
├── schemas.py                 ← Pydantic 契约（G-B）
├── targets.py                 ← 每个 page 的"关键元素语义清单"
└── runs/<ts>/
    ├── login_run1/
    │   ├── llm_dom.txt              ← browser-use 给 LLM 的简化视图
    │   ├── selector_map.json        ← 每个 [index] 的完整属性
    │   ├── outer_html.html          ← CDP.DOM.getOuterHTML 拿的原始 HTML
    │   ├── ax_tree.json             ← AX 树（CDP.Accessibility.getFullAXTree）
    │   ├── screenshot.png           ← 视觉兜底
    │   └── meta.json                ← url / title / viewport / 抓取时间
    ├── login_run2/                  ← 同一页再抓一次，用于稳定性对比
    ├── login_filled_run1/ ...
    ├── captcha_refreshed_run1/ ...
    └── report.md                    ← 本次 run 的验收报告
```

---

## 3. 验收门槛（来自 plan-browseruse.md §2，量化版）

| # | 指标 | 阈值 | 当前实现 |
|---|---|---|---|
| A1 | 关键控件语义反查命中正确率 | 100% (3/3) | `locator.py` 手工抽查 |
| A2 | 简化 DOM 交互控件覆盖率 | ≥ 90% | `analyze.coverage()` |
| A3 | 两次抓取 xpath 一致率 | ≥ 95% | `analyze.stability_xpath()` |
| A4 | 两次抓取 stable_hash 一致率 | ≥ 95% | `analyze.stability_hash()` |
| A5 | 单次采样端到端耗时 | ≤ 5s | `meta.json.duration_ms` |
| A6 | 验证码 img 的 `src` 可从原始 HTML 读到 | 必须 | `analyze.info_loss()` |

全部达标 → E00 pass → 进 E01 Perceiver。

---

## 4. 运行

```bash
cd src/autoResearch/labE00
python run.py                # 跑登录页全流程
python run.py --only login   # 只跑某一页
```

环境依赖复用项目根 `.env`（不需要 DASHSCOPE，因为 E00 不调 LLM）。

---

## 5. 反爬降级预案

如果即使是登录页 browser-use 也进不去（被 JD 前端识别 webdriver 直接重定向），走两档降级：

- **降级 A**：通过已登录的外部 Chrome 连 CDP
  ```
  chrome.exe --remote-debugging-port=9222 --user-data-dir=./browser_data/user_data
  python run.py --cdp-url http://localhost:9222
  ```
- **降级 B**：手工打开页面，把 HTML 直接存成 fixture，跳过 `navigate_to`，只跑分析部分

---

## 6. 产出交付物

- `runs/<ts>/report.md`：每条指标的数值 + 结论
- `fixtures/e00/`：达标后从 `runs/` 里挑一份最干净的样本晋级为回归 fixture
- `findings/F000-dual-channel-feasibility.md`（项目级，写在 autoResearch 根，不在本目录）：E00 的最终结论、固化决策、下一步

---

## 7. 后续扩展占位

E00 只验证**可行性**，以下问题留给 E01+：

- AX 树到底多有用？E00 落盘但不分析，供 E01 研究
- `outer_html` 和简化 DOM 的 diff 能否自动生成"属性白名单"补丁？ E01 L1 方案
- `stable_hash` 在 DOM 结构变动时（比如异步加载出新元素）会不会漂移？E01 扩展测试