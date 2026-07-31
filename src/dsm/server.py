"""FastAPI 服务: 静态仪表盘 + 历史查询 REST + 实时价差 WebSocket 广播。

引擎每算出一条 Spread 就调用 `on_spread`, 服务把它更新进快照并推给所有
已连接的 WS 客户端。新客户端连上时先收到全量快照, 之后收增量。
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import ServerCfg
from .models import Quote, Spread
from .registry import Registry
from .store import Store

log = logging.getLogger(__name__)

_WEB_DIR = Path(__file__).resolve().parents[2] / "web"


class MonitorServer:
    def __init__(self, cfg: ServerCfg, store: Store, registry: Registry):
        self.cfg = cfg
        self.store = store
        self.registry = registry
        self.clients: set[WebSocket] = set()
        self.snapshot: dict[str, dict] = {}          # "CANON|va|vb" -> 最新 spread dict
        self.quote_snapshot: dict[tuple[str, str], dict] = {}  # (venue,canonical) -> 最新报价
        self.index_snapshot: dict[str, dict] = {}    # coin -> 最新指数快照
        self.sync_status: dict = {"last_sync": None, "count": 0, "venues": [],
                                  "source": "config", "symbols": []}
        self.app = self._build_app()

    def _build_app(self) -> FastAPI:
        app = FastAPI(title="dex-spread-monitor")

        @app.get("/")
        async def index():
            return FileResponse(_WEB_DIR / "index.html")

        @app.get("/api/symbols")
        async def symbols():
            return {
                "canonicals": self.registry.canonicals,
                "markets": self.registry.markets(),      # canonical -> US/KR/CN/HK
                "pairs": sorted({k for k in self.snapshot}),
                "sync": self.sync_status,
            }

        @app.get("/api/sync")
        async def sync():
            return self.sync_status

        @app.get("/api/history")
        async def history(canonical: str, venue_a: str | None = None,
                          venue_b: str | None = None, since: float | None = None,
                          limit: int = 5000):
            rows = await self.store.history(canonical, venue_a, venue_b, since, limit)
            return {"rows": rows}

        @app.websocket("/ws")
        async def ws_endpoint(ws: WebSocket):
            await ws.accept()
            self.clients.add(ws)
            await ws.send_text(json.dumps({"type": "sync", "data": self.sync_status}))
            await ws.send_text(json.dumps({
                "type": "quoteSnapshot",
                "data": list(self.quote_snapshot.values()),
            }))
            await ws.send_text(json.dumps({
                "type": "indexSnapshot",
                "data": list(self.index_snapshot.values()),
            }))
            await ws.send_text(json.dumps({
                "type": "snapshot",
                "data": list(self.snapshot.values()),
            }))
            try:
                while True:
                    await ws.receive_text()   # 保活; 忽略入站内容
            except WebSocketDisconnect:
                pass
            finally:
                self.clients.discard(ws)

        app.mount("/static", StaticFiles(directory=_WEB_DIR), name="static")
        return app

    async def on_spread(self, s: Spread) -> None:
        key = f"{s.canonical}|{s.venue_a}|{s.venue_b}"
        row = s.to_row()
        self.snapshot[key] = row
        await self._broadcast("spread", row)

    async def on_quote(self, q: "Quote") -> None:
        d = {"venue": q.venue, "canonical": q.canonical,
             "mark_px": q.mark_px, "ts_recv": q.ts_recv,
             "prev_day_px": q.prev_day_px, "funding": q.funding}
        self.quote_snapshot[(q.venue, q.canonical)] = d
        await self._broadcast("quote", d)

    async def on_index(self, payload: dict) -> None:
        self.index_snapshot[payload["coin"]] = payload
        await self._broadcast("index", payload)

    async def set_sync_status(self, status: dict) -> None:
        """每日同步后由 app 调用: 更新并广播当前标的集合与同步元信息。"""
        self.sync_status = status
        # 集合可能收缩, 清掉不再监控的旧报价/价差, 避免看板残留
        keep = set(status.get("symbols", []))
        if keep:
            self.quote_snapshot = {k: v for k, v in self.quote_snapshot.items() if k[1] in keep}
            self.snapshot = {k: v for k, v in self.snapshot.items()
                             if v.get("canonical") in keep}
        await self._broadcast("sync", status)

    async def _broadcast(self, msg_type: str, data: dict) -> None:
        if not self.clients:
            return
        msg = json.dumps({"type": msg_type, "data": data})
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def serve(self) -> None:
        config = uvicorn.Config(self.app, host=self.cfg.host, port=self.cfg.port,
                                log_level="warning")
        server = uvicorn.Server(config)
        log.info("dashboard at http://%s:%d", self.cfg.host, self.cfg.port)
        await server.serve()
