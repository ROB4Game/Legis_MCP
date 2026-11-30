"""manifest.json (pachetul .mcpb) trebuie să rămână sincron cu serverul."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from legis_md_mcp.client import LegisClient
from legis_md_mcp.server import build_server
from legis_md_mcp.service import LegisService

ROOT = Path(__file__).resolve().parent.parent


async def test_manifest_tools_match_server():
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    tools = await build_server(LegisService(LegisClient())).list_tools()
    assert [t["name"] for t in manifest["tools"]] == [t.name for t in tools]


def test_manifest_version_matches_pyproject():
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert manifest["version"] == pyproject["project"]["version"]
    assert manifest["server"]["mcp_config"]["args"][-1] in pyproject["project"]["scripts"]
