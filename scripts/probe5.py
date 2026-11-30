"""Runda 5: hotărâri de Guvern cu puncte numerotate (pentru „pct. N”).

Rulare (din rădăcina proiectului):  uv run python scripts/probe5.py
Rezultate: tests/fixtures/probe5_report.txt + showdetails_hg_<doc_id>.html. ~1 cerere/secundă.
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from legis_md_mcp.parsers import parse_act  # noqa: E402

BASE = "https://www.legis.md"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8",
}
XHR = {"X-Requested-With": "XMLHttpRequest", "Referer": f"{BASE}/cautare/getResults"}
FIX = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
CANDIDATES = {
    "152473": "HG697/2014 Regulament reținerea impozitului",
    "109151": "HG970/2018 modificarea Regulamentului",
    "101770": "HG441/2018 inițierea negocierilor",
    "102178": "HG221/2018 modificarea și completarea Regulamentului",
    "154927": "HG693/2018 obligații fiscale",
}
report: list[str] = []


def log(msg: str = "") -> None:
    print(msg)
    report.append(msg)


async def main() -> int:
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as c:
        for doc_id, label in CANDIDATES.items():
            r = await c.get(f"{BASE}/cautare/showdetails/{doc_id}", headers=XHR)
            await asyncio.sleep(1.1)
            log(f"--- {doc_id} {label}: {r.status_code}, {len(r.content)} B")
            if r.status_code != 200 or 'id="contentdoc"' not in r.text:
                log("  fără conținut")
                continue
            (FIX / f"showdetails_hg_{doc_id}.html").write_bytes(r.content)
            act = parse_act(r.text, int(doc_id))
            lines = act.text.split("\n")
            pts = [ln for ln in lines if re.match(r"^\d+(?:\^\d+)?[.)]\s", ln)]
            lits = [ln for ln in lines if re.match(r"^[a-z]\)\s", ln)]
            annex = [ln for ln in lines if re.match(r"^(?:Anexa|ANEXA)\b", ln)]
            log(f"  tip {act.type}, articole {len(act.articles)}, linii-punct {len(pts)}, "
                f"linii-literă {len(lits)}, linii „Anexa” {len(annex)}")
            log(f"  primele puncte: {[p[:70] for p in pts[:6]]}")
            log(f"  anexe: {[a[:60] for a in annex[:4]]}")
            # puncte duplicate (de ex. 1. în hotărâre și 1. în regulamentul anexat)
            nums = [re.match(r"^(\d+)", p).group(1) for p in pts]
            dups = sorted({n for n in nums if nums.count(n) > 1}, key=int)[:10]
            log(f"  numere de punct repetate: {dups}")

    (FIX / "probe5_report.txt").write_text("\n".join(report), encoding="utf-8")
    print(f"\nRaport salvat în {FIX / 'probe5_report.txt'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
