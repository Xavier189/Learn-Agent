# Browser-Use 启用 SOM 截图 & 高 DPI 下标记错位修复

> 日期：2026-05-08
> 前置文档：`2026-05-07_browseruse截图决策机制-LLM不接收SOM标记.md`
> 修改文件：`browser_use/agent/service.py`、`browser_use/browser/python_highlights.py`

## 1. 背景

上一篇文档确认了 browser-use **不会**把 SOM（Set-of-Marks）标记截图发给 LLM——LLM 只看到干净截图 + 文本形式的 DOM 元素列表。本次目标：

1. **启用 SOM 截图**：让 LLM 收到带 bounding box 标注的截图
2. **截获 LLM 消息落盘**：把每步发给 LLM 的截图和文本消息保存到本地，便于调试
3. **修复高 DPI 下 SOM 标记错位**：Windows 150% 缩放导致标记框位置全部偏移

## 2. 启用 SOM 截图（5 行改动）

### 改动位置

`browser_use/agent/service.py` → `_prepare_context()` 方法，在第 1087 行获取到 `browser_state_summary` 之后插入：

```python
# === SOM截图：将干净截图替换为带标记的SOM截图 ===
if browser_state_summary.screenshot and browser_state_summary.dom_state.selector_map:
    from browser_use.browser.python_highlights import create_highlighted_screenshot_async
    browser_state_summary.screenshot = await create_highlighted_screenshot_async(
        screenshot_b64=browser_state_summary.screenshot,
        selector_map=browser_state_summary.dom_state.selector_map,
        cdp_session=await self.browser_session.get_or_create_cdp_session(),
    )
# === END SOM截图 ===
```

### 原理

- `browser_state_summary.screenshot` 是普通 dataclass 字段，直接赋值即可
- `create_highlighted_screenshot_async` 是现成函数（原本仅用于调试截图保存）
- 下游 `message_manager`、`prompts` 全部读 `browser_state_summary.screenshot`，自动适配
- 性能开销：每步约 50-200ms（PIL 在 Python 侧画框），通常可接受

## 3. 截获 LLM 消息落盘

### 改动位置

`browser_use/agent/service.py`：

1. 在 `get_model_output()` 前新增 `_dump_llm_messages()` 方法
2. 在 `get_model_output()` 内部、URL 替换之后、LLM 调用之前调用

### 落盘内容

每步保存到 `research/send_message/step_XXX/`：

| 文件 | 内容 |
|------|------|
| `messages.txt` | 所有消息的文本部分（含 system prompt、DOM 元素列表、历史对话） |
| `screenshot_00.png` | 发给 LLM 的截图（启用 SOM 后即为带标记版本） |

### 代码

```python
async def _dump_llm_messages(self, input_messages: list[BaseMessage]) -> None:
    import base64
    dump_dir = Path(r'D:\...\research\send_message')
    step_dir = dump_dir / f'step_{self.state.n_steps:03d}'
    step_dir.mkdir(parents=True, exist_ok=True)

    img_idx = 0
    text_parts: list[str] = []
    for msg_i, msg in enumerate(input_messages):
        content = msg.content
        if isinstance(content, str):
            text_parts.append(f'--- message[{msg_i}] type={type(msg).__name__} ---\n{content}\n')
        elif isinstance(content, list):
            for part in content:
                if hasattr(part, 'text'):
                    text_parts.append(f'--- message[{msg_i}] text ---\n{part.text}\n')
                elif hasattr(part, 'image_url'):
                    url = part.image_url.url
                    if url.startswith('data:'):
                        b64_data = url.split(',', 1)[1] if ',' in url else ''
                        img_bytes = base64.b64decode(b64_data)
                        img_path = step_dir / f'screenshot_{img_idx:02d}.png'
                        img_path.write_bytes(img_bytes)
                        text_parts.append(f'--- message[{msg_i}] image -> {img_path.name} ---\n')
                        img_idx += 1

    text_path = step_dir / 'messages.txt'
    text_path.write_text('\n'.join(text_parts), encoding='utf-8')
```

## 4. SOM 标记错位问题：根因分析与修复

### 4.1 现象

启用 SOM 后，标记框（bounding box + index 数字）与页面元素的实际位置严重不一致——标记统一向右下方偏移约 1.89 倍。

### 4.2 诊断方法

在 `_prepare_context()` 中插入诊断 dump，输出到 `diag_step_XXX.json`：

```json
{
  "screenshot_size": [1280, 800],
  "cdp_device_pixel_ratio": 1.89,
  "device_scale_factor": 1.0,
  "no_viewport": false,
  "viewport": "width=1280 height=800",
  "window_size": "width=1366 height=900",
  "elements_sample": [
    {"id": 22, "tag": "div", "pos": {"x": 0.0, "y": 0.0, "w": 1280.42, "h": 800.0}}
  ]
}
```

### 4.3 根因：系统 DPR ≠ 截图 DPR

**坐标转换链路**（原有逻辑）：

```
CDP captureSnapshot → bounds（设备像素）
    ÷ system_DPR(1.89)
    → absolute_position（CSS 像素，约 1280×800 空间）

process_element_highlight:
    CSS坐标 × system_DPR(1.89)
    → 设备像素坐标（约 2419×1512 空间）  ← 用来在截图上画框
```

**截图实际分辨率**：

```
CDP captureScreenshot 在 Emulation.setDeviceMetricsOverride(deviceScaleFactor=1.0) 下
→ 截图 = 1280×800 像素（CSS 1:1，不是设备像素）
```

**错位原因**：

- `enhanced_snapshot.py` 用 system DPR(1.89) 除以 CDP bounds → 得到正确的 CSS 坐标
- `process_element_highlight` 再乘以 system DPR(1.89) → 期望还原为设备像素
- 但截图只有 1280×800（CSS 像素 × deviceScaleFactor=1.0），**不是** 2419×1512（CSS × system_DPR）
- 标记坐标 (x×1.89, y×1.89) 远超截图尺寸 → 全部错位

**核心矛盾**：`get_viewport_info_from_cdp()` 通过 `visualViewport.clientWidth / cssVisualViewport.clientWidth` 算出的是**系统级 DPR**（含 Windows DPI 缩放），但 `Emulation.setDeviceMetricsOverride` 让截图按 `deviceScaleFactor`（通常是 1.0）渲染，两者不等。

### 4.4 环境信息

| 参数 | 值 |
|------|---|
| Windows DPI | 150%（DPI=144） |
| 显示器分辨率 | 2240×1400 |
| Chrome window_size | 1366×900 |
| BrowserProfile viewport | 1280×800 |
| BrowserProfile device_scale_factor | 1.0 |
| CDP system DPR（visualViewport/cssVisualViewport） | 1.89 |
| 截图实际尺寸 | 1280×800 |
| 元素坐标空间（absolute_position） | ≈1280×800（CSS 像素） |

### 4.5 普适修复方案

**思路**：不信任 CDP 报告的 system DPR，改为从截图自身反推 effective DPR。

```
effective_DPR = 截图像素宽度 / CSS视口宽度
```

这个公式在任何场景下都正确：

| 场景 | 截图宽度 | CSS宽度 | effective_DPR | 正确？ |
|------|---------|---------|---------------|--------|
| DPI 100%, dsf=1.0 | 1280 | 1280 | 1.0 | ✅ |
| DPI 150%, dsf=1.0 | 1280 | 1280 | 1.0 | ✅ |
| DPI 100%, dsf=2.0 | 2560 | 1280 | 2.0 | ✅ |
| DPI 150%, dsf=2.0 | 2560 | 1280 | 2.0 | ✅ |
| no_viewport, DPI 150% | ~2049 | ~1366 | ~1.5 | ✅ |

### 4.6 修复代码

`browser_use/browser/python_highlights.py` → `create_highlighted_screenshot_async()`：

```python
# 原来（有 bug）：
device_pixel_ratio = 1.0
if cdp_session:
    device_pixel_ratio, viewport_offset_x, viewport_offset_y = await get_viewport_info_from_cdp(cdp_session)

# 修复后（普适）：
viewport_offset_x = 0
viewport_offset_y = 0
if cdp_session:
    _, viewport_offset_x, viewport_offset_y = await get_viewport_info_from_cdp(cdp_session)

# 从截图反推 effective DPR
effective_dpr = 1.0
try:
    img_bytes = base64.b64decode(screenshot_b64)
    img_tmp = Image.open(io.BytesIO(img_bytes))
    screenshot_width = img_tmp.size[0]
    img_tmp.close()

    if cdp_session:
        metrics = await cdp_session.cdp_client.send.Page.getLayoutMetrics(session_id=cdp_session.session_id)
        css_vp = metrics.get('cssVisualViewport', {})
        css_layout = metrics.get('cssLayoutViewport', {})
        css_width = css_vp.get('clientWidth', css_layout.get('clientWidth', 0))
        if css_width > 0:
            effective_dpr = screenshot_width / css_width
except Exception:
    pass

final_screenshot = await create_highlighted_screenshot(
    screenshot_b64, selector_map, effective_dpr, viewport_offset_x, viewport_offset_y, ...
)
```

### 4.7 为什么不改 `dom/service.py` 中的 DPR 计算？

`dom/service.py` 的 `_get_viewport_ratio()` 用同样的公式算出 system DPR(1.89)，用于：
- `build_snapshot_lookup`：CDP bounds(设备像素) ÷ DPR → CSS 像素

这个除法本身是正确的——CDP `captureSnapshot` 返回的 `layout.bounds` 确实是设备像素坐标。问题仅在画标记时的**乘法**用错了 DPR。

两条链路的 DPR 含义不同：

| 链路 | 需要的 DPR | 含义 |
|------|-----------|------|
| `build_snapshot_lookup` | system DPR | 设备像素 → CSS 像素 |
| `process_element_highlight` | effective DPR | CSS 像素 → 截图像素 |

在 `deviceScaleFactor == system_DPR` 时两者相等（无 bug），不等时就会错位。

## 5. 文件修改汇总

| 文件 | 改动 | 行数 |
|------|------|------|
| `agent/service.py` → `_prepare_context()` | SOM 截图替换 + 诊断 dump | ~40 行 |
| `agent/service.py` → `_dump_llm_messages()` | 新方法：LLM 消息落盘 | ~35 行 |
| `agent/service.py` → `get_model_output()` | 调用 `_dump_llm_messages` | 2 行 |
| `browser/python_highlights.py` → `create_highlighted_screenshot_async()` | DPR 从截图反推（普适修复） | ~25 行 |

## 6. 验证方法

1. 跑 `python -m src.designAgent.run --resume <flow_id>`
2. 查看 `research/send_message/step_XXX/screenshot_00.png`：标记框应精确包围对应元素
3. 查看 `research/send_message/diag_step_XXX.json`：确认 `cdp_device_pixel_ratio` 与 `screenshot_size` 的关系
4. 在不同 DPI 缩放（100%/125%/150%）下验证标记是否对齐

## 7. 遗留事项

- **诊断 dump 未清理**：`service.py` 中的 `diag_step_XXX.json` 输出和 `_dump_llm_messages` 仍然是硬编码路径，生产环境应改为配置化或移除
- **SOM 截图未做成开关**：建议后续加 `Agent` 初始化参数 `use_som_screenshot: bool = False`
- **`get_viewport_info_from_cdp` 返回的 DPR 语义不准确**：函数名和返回值暗示它是通用的 DPR，但实际是 system DPR，不是截图缩放比。如果要彻底修，应重命名或拆分