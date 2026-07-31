"""P0/手动发现脚本: 打印三家「共同上市」的代币化股票永续标的,
并生成可回填 config.yaml 的 symbols 建议块。

  python scripts/discover.py

发现逻辑与线上每日同步共用 dsm.discovery, 这里只做展示。需外网访问。
"""
from __future__ import annotations

import asyncio
import sys

from dsm.discovery import (BINANCE_EXINFO, HL_INFO, SODEX_SYMBOLS,  # noqa: F401
                           _fetch_binance, _fetch_hyperliquid, _fetch_sodex,
                           build_symbols)
import aiohttp


def _suggest(symbols) -> str:
    lines = ["symbols:"]
    for s in symbols:
        vs = s.venue_symbols
        lines.append(
            f'  - {{canonical: {s.canonical}, market: {s.market}, '
            f'binance: {vs.get("binance", "")}, '
            f'hyperliquid: "{vs.get("hyperliquid", "")}", '
            f'sodex: "{vs.get("sodex", "")}", multiplier: 1}}')
    return "\n".join(lines)


async def main() -> None:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
        results = await asyncio.gather(
            _fetch_binance(s), _fetch_hyperliquid(s), _fetch_sodex(s),
            return_exceptions=True)

    catalogs, markets = {}, {}
    (bx, hl, sx) = results
    if isinstance(bx, Exception):
        print(f"[binance] 失败: {bx!r}")
    else:
        catalogs["binance"], markets = bx[0], bx[1]
    if isinstance(hl, Exception):
        print(f"[hyperliquid] 失败: {hl!r}")
    else:
        catalogs["hyperliquid"] = hl
    if isinstance(sx, Exception):
        print(f"[sodex] 失败 (可能区域限制): {sx!r}")
    else:
        catalogs["sodex"] = sx

    for v, c in catalogs.items():
        print(f"{v:12}: {len(c)} 个")

    common = build_symbols(catalogs, markets)
    print(f"\n共同上市交集 ({'/'.join(catalogs)}): {len(common)} 个")
    print("  " + (", ".join(s.canonical for s in common) if common else "(空)"))

    if common:
        print("\n----- 可回填 config.yaml -----")
        print(_suggest(common))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(130)
