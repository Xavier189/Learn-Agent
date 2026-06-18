"""
独立测试脚本：验证码 VLM 识别功能
用法：python test_captcha_vlm.py [图片路径] [测试次数]
"""
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

_project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_project_root / "src"))
load_dotenv(_project_root / ".env")

from designAgent.tools.captcha import solve_captcha


def main():
    img = sys.argv[1] if len(sys.argv) > 1 else "captcha.png"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 5

    img_path = Path(img)
    if not img_path.exists():
        print(f"图片不存在: {img_path}")
        return

    print(f"模型: {__import__('os').getenv('CAPTCHA_VLM_MODEL') or __import__('os').getenv('DASHSCOPE_MODEL')}")
    print(f"图片: {img_path} ({img_path.stat().st_size}B)")
    print(f"测试 {n} 次...\n")

    results = []
    for i in range(n):
        start = time.time()
        try:
            r = solve_captcha(img_path)
            elapsed = time.time() - start
            ok = r != "6666" and len(r) > 0
            results.append((ok, r, elapsed))
            print(f"[{i+1:2d}] {elapsed:.1f}s  {'ok' if ok else 'FAIL':4s}  {r}")
        except Exception as e:
            elapsed = time.time() - start
            results.append((False, str(e), elapsed))
            print(f"[{i+1:2d}] {elapsed:.1f}s  FAIL  {e}")

    ok_count = sum(1 for s, _, _ in results if s)
    avg_time = sum(t for _, _, t in results) / len(results)
    print(f"\n成功率: {ok_count}/{n} ({ok_count/n*100:.0f}%)")
    print(f"平均耗时: {avg_time:.1f}s")


if __name__ == "__main__":
    main()
