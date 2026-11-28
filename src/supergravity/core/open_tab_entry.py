"""Minimal CLI entry point used by colab-mcp's webbrowser.open CDP interceptor."""
from __future__ import annotations

import argparse
import json
import sys

from supergravity.config import load_config
from supergravity.core.browser_session import open_tab


def main() -> int:
    parser = argparse.ArgumentParser(description="Open a URL inside Supergravity's isolated Chrome CDP session.")
    parser.add_argument("--url", required=True)
    parser.add_argument("--no-start", action="store_true")
    args = parser.parse_args()
    cfg = load_config()
    out = open_tab(args.url, config=cfg, auto_start=not args.no_start)
    print(json.dumps(out, ensure_ascii=False))
    return 0 if "error" not in out else 1


if __name__ == "__main__":
    sys.exit(main())
