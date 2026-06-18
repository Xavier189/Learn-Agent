"""
E00 · 每个页面的"关键元素语义清单"
======================================

- semantic_label：人类可读的业务语义（不含任何 selector/XPath）
- match_hints：locator.py 用来反查的候选信号（有序、优先 ax_name > placeholder > aria-label > text）
  每个提示都是 (属性名, 匹配规则)，规则格式：
      {"equals": "xxx"} / {"contains": "xxx"} / {"regex": r"..."}
- must_match_tag：该控件应该落到的 HTML tag（可选，用来过滤噪声）
"""

from __future__ import annotations

from typing import Any

# 页面名 -> 关键元素清单
TARGETS: dict[str, list[dict[str, Any]]] = {
    "login": [
        {
            "semantic_label": "用户名输入框",
            "must_match_tag": "INPUT",
            "match_hints": [
                ("placeholder", {"contains": "用户名"}),
                ("id", {"equals": "username"}),
                ("name", {"equals": "account"}),
            ],
        },
        {
            "semantic_label": "密码输入框",
            "must_match_tag": "INPUT",
            "match_hints": [
                ("placeholder", {"contains": "密码"}),
                ("id", {"equals": "password"}),
                ("type", {"equals": "password"}),
            ],
        },
        {
            "semantic_label": "验证码输入框",
            "must_match_tag": "INPUT",
            "match_hints": [
                ("placeholder", {"contains": "验证码"}),
                ("id", {"equals": "code"}),
                ("name", {"equals": "code"}),
            ],
        },
        {
            "semantic_label": "验证码图片",
            "must_match_tag": "IMG",
            "match_hints": [
                # 简化 DOM 会把 src 丢掉，所以靠 raw_attrs 里的 src 特征
                ("src", {"contains": "verifyCode"}),
            ],
        },
        {
            "semantic_label": "登录按钮",
            "must_match_tag": "BUTTON",
            "match_hints": [
                ("ax_name", {"contains": "登"}),
                ("type", {"equals": "submit"}),
            ],
        },
    ],
    "login_filled": [
        # 继承 login 的全部目标
        # + 1 个只有填表后才会出现的视觉目标
        {
            "semantic_label": "记住密码勾选框",
            "must_match_tag": "LABEL",
            "match_hints": [
                ("text", {"contains": "记住密码"}),
            ],
        },
    ],
    "captcha_refreshed": [
        # 主要用来对比 stable_hash 变化，用同样的 5 个控件
    ],
}


def targets_for(page_name: str) -> list[dict[str, Any]]:
    """拼接继承关系（login_filled / captcha_refreshed 都继承 login）。"""
    base = TARGETS.get("login", [])
    if page_name == "login":
        return base
    extra = TARGETS.get(page_name, [])
    # 用 semantic_label 去重
    seen = {t["semantic_label"] for t in extra}
    merged = list(extra)
    for t in base:
        if t["semantic_label"] not in seen:
            merged.append(t)
    return merged


# 必须命中的"核心 3 件套"（验收标准 A1：3/3 全中）
CORE_THREE: list[str] = ["用户名输入框", "密码输入框", "登录按钮"]