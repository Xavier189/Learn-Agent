#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Captcha OCR CLI — standalone captcha solver.

Usage:
    python captcha_ocr.py <image_path>

Prints the solved captcha text to stdout.
Prints nothing and exits with code 1 if the captcha cannot be solved.
"""

import re
import sys
from pathlib import Path
from typing import Optional

try:
    import ddddocr
except ModuleNotFoundError:
    print("missing-dependency:ddddocr", file=sys.stderr)
    sys.exit(2)


def solve_captcha(image_bytes: bytes) -> Optional[str]:
    ocr = ddddocr.DdddOcr(show_ad=False)
    raw_text = ocr.classification(image_bytes)
    clean_text = (
        raw_text.replace(" ", "")
        .replace("=", "")
        .replace("?", "")
        .replace("？", "")
    )

    math_match = re.match(r"(\d+)([+\-*/xX])(\d+)", clean_text)
    if math_match:
        num1 = int(math_match.group(1))
        op = math_match.group(2).lower()
        num2 = int(math_match.group(3))
        if op == "+":
            return str(num1 + num2)
        if op == "-":
            return str(num1 - num2)
        if op in ["*", "x"]:
            return str(num1 * num2)

    char_match = re.match(r"^[a-zA-Z0-9]{5,6}$", clean_text)
    if char_match:
        return clean_text

    return None


def main():
    if len(sys.argv) < 2:
        print("Usage: captcha_ocr.py <image_path>", file=sys.stderr)
        sys.exit(1)

    image_path = Path(sys.argv[1])
    if not image_path.exists():
        print(f"File not found: {image_path}", file=sys.stderr)
        sys.exit(1)

    image_bytes = image_path.read_bytes()
    result = solve_captcha(image_bytes)

    if result:
        print(result)
        sys.exit(0)
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
