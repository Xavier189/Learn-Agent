"""
designAgent · config_loader 冲烟（离线）
==========================================

跑法:
    python src\designAgent\tests\test_config_loader.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent  # myAgent/
sys.path.insert(0, str(PROJECT_ROOT / "src"))


def banner(msg):
    print(f"\n{'=' * 4} {msg} {'=' * 4}")


def t1_load_example():
    banner("T1 加载示例 jd_login.yaml（env 未设时应早失败）")
    from designAgent.config_loader import load_config

    # 先清干净可能已存在的 env，避免干扰
    os.environ.pop("JD_YXKA_USERNAME", None)
    os.environ.pop("JD_YXKA_PASSWORD", None)

    try:
        load_config("jd_login")
        print("  ✗ 应当抛错但没抛")
    except RuntimeError as e:
        assert "JD_YXKA_USERNAME" in str(e), f"错误信息不符: {e}"
        print(f"  ✓ 按预期抛错: {e}")


def t2_load_with_env():
    banner("T2 env 齐全时加载成功")
    from designAgent.config_loader import describe_config, load_config, resolve_credentials

    os.environ["JD_YXKA_USERNAME"] = "fake_user"
    os.environ["JD_YXKA_PASSWORD"] = "fake_pass"
    try:
        cfg = load_config("jd_login")
        print("  ✓ 加载成功, flow_id =", cfg.flow_id)
        print("  ✓ tools =", cfg.tools)
        print("  ✓ describe:", describe_config(cfg))

        creds = resolve_credentials(cfg)
        assert creds.get("username") == "fake_user"
        assert creds.get("password") == "fake_pass"
        print(f"  ✓ 凭据取到: {list(creds.keys())}")
    finally:
        os.environ.pop("JD_YXKA_USERNAME", None)
        os.environ.pop("JD_YXKA_PASSWORD", None)


def t3_yaml_errors():
    banner("T3 非法 YAML / 缺字段")
    from designAgent.config_loader import load_config

    # 非法 YAML
    tmp = Path(tempfile.mkdtemp(prefix="da_cfg_"))
    bad = tmp / "bad.yaml"
    bad.write_text("flow_id: x\ngoal: [: :", encoding="utf-8")
    try:
        load_config(bad)
        print("  ✗ 非法 YAML 没抛错")
    except RuntimeError as e:
        print(f"  ✓ 非法 YAML 抛错: {type(e).__name__}")

    # 缺必填字段 goal
    missing = tmp / "missing.yaml"
    missing.write_text("flow_id: x\n", encoding="utf-8")
    try:
        load_config(missing)
        print("  ✗ 缺字段没抛错")
    except RuntimeError as e:
        assert "goal" in str(e), e
        print(f"  ✓ 缺必填字段 goal 抛错")


def t4_captcha_tool_importable():
    banner("T4 captcha_tool 可导入 + is_available 接口")
    from designAgent.tools.captcha_tool import is_available, solve_captcha_bytes  # noqa: F401

    avail = is_available()
    print(f"  ddddocr 可用: {avail}")
    # 不强制要求装 ddddocr；只要 import 不报错就过


def main():
    t1_load_example()
    t2_load_with_env()
    t3_yaml_errors()
    t4_captcha_tool_importable()
    print("\n========== CONFIG LOADER SMOKE PASSED ==========")


if __name__ == "__main__":
    main()