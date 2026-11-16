"""CLI: python -m crypto.annreact prereg|fetch|equiv|confirm|report (from backend/)."""
from __future__ import annotations

import sys

from crypto.annreact import study


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else ""
    if cmd == "prereg":
        return study.cmd_prereg()
    if cmd == "fetch":
        return study.cmd_fetch(argv[1] if len(argv) > 1 else "primary")
    if cmd == "equiv":
        return study.cmd_equiv()
    if cmd == "confirm":
        return study.cmd_confirm()
    if cmd == "report":
        return study.cmd_report()
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
