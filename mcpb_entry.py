"""Punct de intrare pentru pachetul .mcpb (rulează serverul fără instalarea pachetului)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from legis_md_mcp.server import main  # noqa: E402

if __name__ == "__main__":
    main()
