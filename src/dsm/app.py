"""组装并启动监控: 连接器 → Quote 队列 → 引擎 → (存储 / 仪表盘 / 告警)。

标的集合来源:
  - discovery.enabled=true (默认): 启动时 + 每 refresh_hours 拉一次三家永续清单,
    求「共同上市」交集作为监控标的; 集合变化时自动重启连接器重新订阅。
    发现失败/不足 min_venues 时回退到 config.yaml 的 symbols。
  - discovery.enabled=false: 直接用 config.yaml 的 symbols。

用法: python -m dsm.app [config.yaml]
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .alerts import Alerter
from .config import Config, load_config
from .connectors import (BinanceConnector, Connector, HyperliquidConnector,
                         SoDEXConnector)
from .discovery import discover_symbols
from .engine import Engine
from .indices import IndicesStreamer
from .models import Quote
from .registry import Registry
from .server import MonitorServer
from .store import Store

log = logging.getLogger("dsm")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_CONNECTOR_CLASSES = {
    "binance": BinanceConnector,
    "hyperliquid": HyperliquidConnector,
    "sodex": SoDEXConnector,
}


def _config_path() -> Path:
    if len(sys.argv) > 1:
        return Path(sys.argv[1])
    if os.environ.get("DSM_CONFIG"):
        return Path(os.environ["DSM_CONFIG"])
    return _PROJECT_ROOT / "config.yaml"


def _venues_to_start(cfg: Config, registry: Registry) -> list[str]:
    out = []
    for venue in cfg.enabled_venues():
        if venue not in _CONNECTOR_CLASSES:
            log.warning("未知 venue '%s', 跳过", venue)
            continue
        if not registry.symbols_for(venue):
            log.info("%s 当前无监控符号, 暂不启动", venue)
            continue
        out.append(venue)
    return out


def _start_connectors(cfg: Config, registry: Registry,
                      queue: "asyncio.Queue[Quote]") -> dict[str, asyncio.Task]:
    tasks: dict[str, asyncio.Task] = {}
    for venue in _venues_to_start(cfg, registry):
        conn = _CONNECTOR_CLASSES[venue](registry, queue, cfg.venues.get(venue, {}))
        tasks[venue] = asyncio.create_task(conn.run(), name=f"conn-{venue}")
    log.info("连接器运行中: %s", ", ".join(tasks) or "(无)")
    return tasks


def _symbol_keys(registry: Registry) -> set[tuple[str, str, str]]:
    """当前监控集合的指纹 (canonical, venue, venue_symbol), 用于判断是否变化。"""
    keys = set()
    for canon in registry.canonicals:
        for venue in _CONNECTOR_CLASSES:
            sym = registry.venue_symbol(venue, canon)
            if sym:
                keys.add((canon, venue, sym))
    return keys


def _make_status(cfg: Config, registry: Registry, meta: dict) -> dict:
    return {
        "last_sync": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(registry.canonicals),
        "venues": meta.get("venues", cfg.enabled_venues()),
        "source": meta.get("source", "config"),
        "symbols": sorted(registry.canonicals),
        "markets": registry.markets(),
    }


async def _sync_once(cfg: Config, registry: Registry) -> dict:
    """拉取并更新 registry (若发现足够)。返回 meta。失败则保留现有集合。"""
    hl_dex = str(cfg.venues.get("hyperliquid", {}).get("dex", "xyz"))
    symbols, meta = await discover_symbols(
        cfg.enabled_venues(), min_venues=cfg.discovery.min_venues, hl_dex=hl_dex)
    if symbols:
        registry.replace(symbols)
        log.info("同步完成: %d 个共同标的 (来源 %s)", len(symbols), "/".join(meta["venues"]))
    else:
        log.warning("同步未得到足够标的, 沿用现有 %d 个", len(registry.canonicals))
        meta.setdefault("venues", cfg.enabled_venues())
        meta["source"] = "config-fallback"
    return meta


async def _prune_loop(store: Store, interval: float = 3600.0) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await store.prune()
        except Exception:  # noqa: BLE001
            log.exception("prune failed")


async def _sync_loop(cfg: Config, registry: Registry, queue: "asyncio.Queue[Quote]",
                     conn_tasks: dict[str, asyncio.Task], server: MonitorServer) -> None:
    """每日重新发现; 集合变化时重启连接器并广播新状态。"""
    interval = max(cfg.discovery.refresh_hours, 0.1) * 3600
    while True:
        await asyncio.sleep(interval)
        prev = _symbol_keys(registry)
        try:
            meta = await _sync_once(cfg, registry)
        except Exception:  # noqa: BLE001
            log.exception("每日同步失败, 下次再试")
            continue
        if _symbol_keys(registry) != prev:
            log.info("标的集合有变化, 重启连接器重新订阅")
            for t in conn_tasks.values():
                t.cancel()
            conn_tasks.clear()
            conn_tasks.update(_start_connectors(cfg, registry, queue))
        await server.set_sync_status(_make_status(cfg, registry, meta))


async def run(cfg: Config) -> None:
    registry = Registry(cfg.symbols)   # 先用 config 里的 symbols 兜底
    queue: "asyncio.Queue[Quote]" = asyncio.Queue(maxsize=10000)

    store = Store(cfg.storage.sqlite_path, cfg.storage.retention_days)
    await store.open()

    server = MonitorServer(cfg.server, store, registry)
    alerter = Alerter(cfg.alerts, cfg.spread)

    engine = Engine(registry, cfg.spread)
    engine.on_quote(server.on_quote)
    if cfg.storage.persist_quotes:
        engine.on_quote(store.write_quote)
    engine.on_spread(store.write_spread)
    engine.on_spread(server.on_spread)
    engine.on_spread(alerter.on_spread)

    # 启动时先发现一次 (可用则覆盖 config 的 symbols)
    meta = {"venues": cfg.enabled_venues(), "source": "config"}
    if cfg.discovery.enabled:
        log.info("启动发现: 拉取三家共同上市标的…")
        try:
            meta = await _sync_once(cfg, registry)
        except Exception:  # noqa: BLE001
            log.exception("启动发现失败, 沿用 config.yaml symbols")
    await server.set_sync_status(_make_status(cfg, registry, meta))

    if not registry.canonicals:
        raise SystemExit("没有可监控的标的, 请检查网络或 config.yaml symbols")

    conn_tasks = _start_connectors(cfg, registry, queue)
    if not conn_tasks:
        raise SystemExit("没有可用的连接器, 请检查 config.yaml 的 venues 与 symbols")

    bg = [
        asyncio.create_task(engine.run(queue), name="engine"),
        asyncio.create_task(server.serve(), name="server"),
        asyncio.create_task(_prune_loop(store), name="prune"),
    ]
    if cfg.discovery.enabled:
        bg.append(asyncio.create_task(
            _sync_loop(cfg, registry, queue, conn_tasks, server), name="sync"))
    if cfg.indices:
        indices = IndicesStreamer(cfg.indices)
        indices.on_index(server.on_index)
        bg.append(asyncio.create_task(indices.run(), name="indices"))
        log.info("指数区域: %s", ", ".join(it.label for it in cfg.indices))

    try:
        await asyncio.gather(*bg, *conn_tasks.values())
    finally:
        for t in [*bg, *conn_tasks.values()]:
            t.cancel()
        await alerter.close()
        await store.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    cfg = load_config(_config_path())
    try:
        asyncio.run(run(cfg))
    except KeyboardInterrupt:
        log.info("shutting down")


if __name__ == "__main__":
    main()
