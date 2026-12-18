"""FastAPI backend & WebSocket real-time broadcaster for the trading dashboard."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import secrets
from typing import Dict, List, Optional

from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

from ..execution.broker import Intent
from ..state import ComputedState
from .store import TradeRecord, TradeStore

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_HTML_PATH = BASE_DIR / "dashboard.html"


class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            pass

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        dead_connections = []
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                dead_connections.append(connection)
        for dead in dead_connections:
            self.disconnect(dead)

    def broadcast_sync(self, message: dict):
        """Thread-safe synchronous broadcast call from trading engine thread."""
        if not self.active_connections:
            return
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(message), self._loop)


class ManualOrderRequest(BaseModel):
    symbol: str
    side: str  # buy | sell
    qty: float
    price: float = 0.0  # 0.0 = market
    order_type: str = "market"


class NewsInjectionRequest(BaseModel):
    headline: str


class ModeSwitchRequest(BaseModel):
    mode: str  # "paper" | "demo" | "live"
    broker: Optional[str] = None
    etoro_env: Optional[str] = None


class ClosePositionRequest(BaseModel):
    symbol: Optional[str] = None
    qty: Optional[float] = None
    position_id: Optional[str] = None
    reason: str = "manual_close"


class ResyncRequest(BaseModel):
    purge_paper_trades: bool = True


def create_app(
    desk=None,
    trade_store: Optional[TradeStore] = None,
    html_path: Optional[str] = None,
) -> FastAPI:
    app = FastAPI(title="GrokBot Day-Trader Terminal", version="1.0.0")

    raw_origins = (desk.cfg.dashboard_cors_origins if desk and hasattr(desk, "cfg") else os.environ.get("DASHBOARD_CORS_ORIGINS", "")).strip()
    allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()] if raw_origins else [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Authorization", "X-API-Token"],
    )

    loopback_hosts = {"127.0.0.1", "::1", "localhost", "testclient"}

    def _require_auth(request: Request) -> Optional[JSONResponse]:
        expected = (desk.cfg.dashboard_api_token if (desk and hasattr(desk, "cfg")) else "").strip()
        if not expected:
            client_host = (request.client.host if request.client else "").strip().lower()
            if client_host not in loopback_hosts:
                return JSONResponse(
                    status_code=403,
                    content={
                        "status": "forbidden",
                        "reason": "Public mutating actions require DASHBOARD_API_TOKEN to be configured on the server",
                    },
                )
            return None
        auth_hdr = request.headers.get("Authorization", "").strip()
        bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
        x_tok = request.headers.get("X-API-Token", "").strip()
        supplied = bearer or x_tok
        if not supplied or not secrets.compare_digest(supplied, expected):
            return JSONResponse(
                status_code=401,
                content={"status": "unauthorized", "reason": "Valid DASHBOARD_API_TOKEN required"},
            )
        return None

    store = trade_store or TradeStore()
    manager = ConnectionManager()
    markets_by_symbol: Dict[str, Dict[str, object]] = {}
    pair_filter: Dict[str, object] = {
        "eth_btc_ratio": 0.05,
        "eth_btc_change_bps": 0.0,
        "eth_btc_regime": "neutral",
    }
    latest_market_state: Dict[str, object] = {
        "symbol": "BTCUSDT",
        "mid_price": 65000.0,
        "spread_bps": 2.0,
        "order_imbalance": 0.0,
        "realized_vol": 0.015,
        "bid_price": 64999.0,
        "ask_price": 65001.0,
        "markets": markets_by_symbol,
        "pair_filter": pair_filter,
    }

    # Wire store listener to broadcast new trades in real-time
    def on_trade_recorded(trade: TradeRecord):
        manager.broadcast_sync({
            "type": "trade_executed",
            "trade": trade.to_dict(),
        })

    store.add_listener(on_trade_recorded)

    # Wire desk event callback if available
    if desk:
        orig_callback = desk.event_callback

        def on_desk_event(ev: dict):
            if orig_callback:
                orig_callback(ev)
            if ev.get("type") == "tick":
                sym = str(ev.get("symbol", "BTCUSDT"))
                markets_by_symbol[sym] = {k: v for k, v in ev.items() if k not in ("markets", "pair_filter")}
                if "eth_btc_ratio" in ev:
                    pair_filter["eth_btc_ratio"] = ev.get("eth_btc_ratio")
                    pair_filter["eth_btc_change_bps"] = ev.get("eth_btc_change_bps", 0.0)
                    pair_filter["eth_btc_regime"] = ev.get("eth_btc_regime", "neutral")
                latest_market_state.update(ev)
                latest_market_state["markets"] = markets_by_symbol
                latest_market_state["pair_filter"] = pair_filter
            manager.broadcast_sync(ev)

        desk.event_callback = on_desk_event
        if getattr(desk, "context_provider", None) is not None:
            orig_ctx_cb = desk.context_provider.on_update

            def on_ctx_update(ctx_obj):
                if orig_ctx_cb:
                    orig_ctx_cb(ctx_obj)
                manager.broadcast_sync({"type": "external_context", **ctx_obj.to_dict()})

            desk.context_provider.on_update = on_ctx_update

    dashboard_file = Path(html_path) if html_path else DEFAULT_HTML_PATH

    @app.get("/", response_class=HTMLResponse)
    async def get_dashboard():
        if dashboard_file.exists():
            return HTMLResponse(content=dashboard_file.read_text(encoding="utf-8"))
        return HTMLResponse(content="<h1>Dashboard file not found.</h1>", status_code=404)

    @app.get("/api/health")
    @app.get("/health")
    async def get_health():
        killed = desk.risk.killed if (desk and hasattr(desk, "risk")) else False
        return {
            "status": "ok",
            "desk_status": "killed" if killed else "running",
            "execution_mode": desk.cfg.execution_mode if desk else "paper",
            "broker": desk.cfg.broker if desk else "paper",
            "etoro_env": getattr(desk.broker, "env", desk.cfg.etoro_env) if desk else "demo",
            "crypto_24_7": desk.cfg.crypto_24_7 if desk else True,
            "market_schedule": "24/7" if (not desk or desk.cfg.crypto_24_7) else "session_gated",
            "markets": list(markets_by_symbol.keys()),
            "pair_filter": pair_filter,
        }

    @app.get("/api/mode")
    async def get_mode():
        if not desk:
            return {
                "execution_mode": "paper",
                "broker": "paper",
                "etoro_env": "demo",
                "trust_stage": "paper",
                "crypto_24_7": True,
                "market_schedule": "24/7",
            }
        return {
            "execution_mode": desk.cfg.execution_mode,
            "broker": desk.cfg.broker,
            "etoro_env": getattr(desk.broker, "env", desk.cfg.etoro_env),
            "trust_stage": desk.cfg.trust_stage,
            "notional_cap": desk.risk.notional_cap,
            "quote_currency": desk.cfg.quote_currency,
            "primary_symbol": desk.cfg.primary_symbol,
            "secondary_symbol": desk.cfg.secondary_symbol,
            "crypto_24_7": desk.cfg.crypto_24_7,
            "market_schedule": "24/7" if desk.cfg.crypto_24_7 else "session_gated",
        }

    @app.post("/api/mode")
    async def set_mode(req: ModeSwitchRequest, request: Request):
        denied = _require_auth(request)
        if denied is not None:
            return denied
        if not desk or not hasattr(desk, "switch_execution_mode"):
            return JSONResponse(
                status_code=400,
                content={"status": "error", "reason": "No active desk attached"},
            )
        try:
            state = desk.switch_execution_mode(
                req.mode,
                broker=req.broker,
                etoro_env=req.etoro_env,
            )
        except ValueError as exc:
            return JSONResponse(
                status_code=400,
                content={
                    "status": "error",
                    "reason": str(exc),
                    "execution_mode": desk.cfg.execution_mode,
                    "broker": desk.cfg.broker,
                    "etoro_env": getattr(desk.broker, "env", desk.cfg.etoro_env),
                },
            )
        await manager.broadcast({"type": "mode_switch", **state})
        return {"status": "ok", **state}

    @app.get("/api/context")
    async def get_external_context():
        if desk and getattr(desk, "context_provider", None):
            return desk.context_provider.get_context().to_dict()
        return {
            "fear_greed_index": latest_market_state.get("fear_greed_index"),
            "fear_greed_label": latest_market_state.get("fear_greed_label", "unknown"),
            "news_sentiment": latest_market_state.get("news_sentiment", "neutral"),
            "news_impact": latest_market_state.get("news_impact", "none"),
            "news_headlines": latest_market_state.get("news_headlines", []),
            "session_window": latest_market_state.get("session_window", "unknown"),
        }

    @app.post("/api/context/news")
    async def inject_world_news(req: NewsInjectionRequest, request: Request):
        denied = _require_auth(request)
        if denied is not None:
            return denied
        if desk and getattr(desk, "context_provider", None):
            if not req.headline.strip():
                desk.context_provider.clear_manual_news()
                status_str = "cleared"
            else:
                desk.context_provider.inject_news(req.headline)
                status_str = "injected"
            ctx = desk.context_provider.get_context().to_dict()
            await manager.broadcast({"type": "external_context", **ctx})
            return {"status": status_str, "context": ctx}
        return {"status": "ignored", "reason": "No context provider attached to desk"}

    @app.get("/api/trades")
    async def list_trades(
        symbol: Optional[str] = None,
        side: Optional[str] = None,
        status: Optional[str] = None,
        bot_name: Optional[str] = None,
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ):
        trades = store.get_trades(
            symbol=symbol,
            side=side,
            status=status,
            bot_name=bot_name,
            limit=limit,
            offset=offset,
        )
        return {
            "trades": [t.to_dict() for t in trades],
            "total": len(store._trades),
            "limit": limit,
            "offset": offset,
        }

    @app.get("/api/trades/export")
    async def export_trades():
        csv_data = store.export_csv()
        return Response(
            content=csv_data,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=grokbot_trades.csv"},
        )

    def _calc_equity() -> float:
        cash = desk.broker.balance() if desk else 100_000.0
        equity = cash
        if desk and hasattr(desk.broker, "positions"):
            pos = desk.broker.positions()
            market_prices = getattr(desk.broker, "market_prices", {}) or {}
            fallback_price = getattr(desk.broker, "current_price", None) or 0.0
            for sym, qty in pos.items():
                px = market_prices.get(sym, fallback_price) or 0.0
                if px > 0:
                    equity += qty * px
        return equity

    @app.get("/api/summary")
    async def get_summary():
        cash = desk.broker.balance() if desk else 100_000.0
        day_start = desk.risk._day_start_balance if (desk and hasattr(desk, "risk")) else cash
        equity = _calc_equity()
        metrics = store.get_metrics(initial_balance=day_start, current_balance=equity)
        killed = desk.risk.killed if (desk and hasattr(desk, "risk")) else False
        fees_paid = float(getattr(desk.broker, "fees_paid", 0.0)) if desk else 0.0
        trades_today = int(getattr(desk.risk, "trades_today", 0)) if (desk and hasattr(desk, "risk")) else 0
        drawdown_pct = round(float(getattr(desk.risk, "drawdown_pct", 0.0)), 3) if (desk and hasattr(desk, "risk")) else 0.0
        in_cooldown = bool(desk.risk.in_cooldown()) if (desk and hasattr(desk, "risk") and hasattr(desk.risk, "in_cooldown")) else False
        active_brackets = {}
        if desk and hasattr(desk, "position_manager"):
            for sym, bp in desk.position_manager._active.items():
                active_brackets[sym] = {
                    "side": bp.side,
                    "qty": bp.qty,
                    "entry_price": bp.entry_price,
                    "stop_price": bp.stop_price,
                    "target_price": bp.target_price,
                    "breakeven_armed": bp.breakeven_armed,
                }
        detailed_positions = (
            desk.broker.list_positions_detailed()
            if (desk and hasattr(desk.broker, "list_positions_detailed"))
            else []
        )
        return {
            "metrics": as_dict(metrics),
            "desk_status": "killed" if killed else "running",
            "execution_mode": desk.cfg.execution_mode if desk else "paper",
            "broker": desk.cfg.broker if desk else "paper",
            "etoro_env": getattr(desk.broker, "env", desk.cfg.etoro_env) if desk else "demo",
            "crypto_24_7": desk.cfg.crypto_24_7 if desk else True,
            "market_schedule": "24/7" if (not desk or desk.cfg.crypto_24_7) else "session_gated",
            "cash_balance": cash,
            "fees_paid": round(fees_paid, 4),
            "trades_today": trades_today,
            "max_trades_per_day": desk.cfg.max_trades_per_day if desk else 4,
            "drawdown_pct": drawdown_pct,
            "in_cooldown": in_cooldown,
            "active_brackets": active_brackets,
            "positions": desk.broker.positions() if desk else {},
            "detailed_positions": detailed_positions,
            "open_orders": len(desk.broker.open_orders()) if desk else 0,
            "trust_stage": desk.cfg.trust_stage if desk else "paper",
            "notional_cap": desk.risk.notional_cap if desk else 25000.0,
            "quote_currency": desk.cfg.quote_currency if desk else "EUR",
            "primary_symbol": desk.cfg.primary_symbol if desk else "BTC-EUR",
            "secondary_symbol": desk.cfg.secondary_symbol if desk else "ETH-EUR",
            "markets": markets_by_symbol,
            "pair_filter": pair_filter,
        }

    @app.get("/api/positions")
    async def get_positions():
        if not desk:
            return {"positions": {}, "detailed_positions": []}
        detailed = (
            desk.broker.list_positions_detailed()
            if hasattr(desk.broker, "list_positions_detailed")
            else []
        )
        return {
            "positions": desk.broker.positions(),
            "detailed_positions": detailed,
            "cash_balance": desk.broker.balance(),
        }

    @app.post("/api/positions/close")
    async def close_single_position(req: ClosePositionRequest, request: Request):
        denied = _require_auth(request)
        if denied is not None:
            return denied
        if not desk or not hasattr(desk, "close_position"):
            return JSONResponse(
                status_code=400,
                content={"status": "error", "reason": "No active desk connected"},
            )
        res = desk.close_position(
            symbol=req.symbol or "",
            qty=req.qty,
            position_id=req.position_id,
            reason=req.reason,
        )
        status_code = 200 if res.get("status") in ("ok", "noop") else 400
        await manager.broadcast({
            "type": "position_closed",
            "positions": desk.broker.positions(),
            "result": res,
        })
        return JSONResponse(status_code=status_code, content=res)

    @app.post("/api/resync")
    async def resync_desk(request: Request, req: Optional[ResyncRequest] = None):
        denied = _require_auth(request)
        if denied is not None:
            return denied
        if not desk or not hasattr(desk, "resync"):
            return JSONResponse(
                status_code=400,
                content={"status": "error", "reason": "No active desk connected"},
            )
        purge = req.purge_paper_trades if req is not None else True
        res = desk.resync(purge_paper_trades=purge)
        await manager.broadcast({
            "type": "desk_resync",
            "positions": res.get("positions", {}),
            "detailed_positions": res.get("detailed_positions", []),
            "paper_trades_removed": res.get("paper_trades_removed", 0),
        })
        return JSONResponse(status_code=200, content=res)

    @app.post("/api/positions/close_all")
    async def close_all_open_positions(request: Request):
        denied = _require_auth(request)
        if denied is not None:
            return denied
        if not desk or not hasattr(desk, "close_all_positions"):
            return JSONResponse(
                status_code=400,
                content={"status": "error", "reason": "No active desk connected"},
            )
        res = desk.close_all_positions(reason="manual_close_all")
        status_code = 200 if res.get("status") == "ok" else 400
        await manager.broadcast({
            "type": "position_closed",
            "positions": desk.broker.positions(),
            "result": res,
        })
        return JSONResponse(status_code=status_code, content=res)

    @app.get("/api/orders")
    async def get_open_orders():
        if not desk:
            return {"open_orders": []}
        return {
            "open_orders": [
                {
                    "order_id": o.order_id,
                    "symbol": o.symbol,
                    "side": o.side,
                    "qty": o.qty,
                    "price": o.price,
                    "notional": o.notional,
                    "order_type": o.order_type,
                    "status": o.status,
                }
                for o in desk.broker.open_orders()
            ]
        }

    @app.get("/api/market")
    async def get_market():
        return latest_market_state

    @app.post("/api/emergency/kill")
    async def emergency_kill(request: Request):
        denied = _require_auth(request)
        if denied is not None:
            return denied
        if desk:
            desk.kill()
        await manager.broadcast({
            "type": "kill_switch",
            "status": "killed",
            "message": "Emergency kill switch engaged by operator.",
        })
        return {"status": "killed", "message": "Emergency kill switch activated."}

    @app.post("/api/orders/manual")
    async def place_manual_order(req: ManualOrderRequest, request: Request):
        denied = _require_auth(request)
        if denied is not None:
            return denied
        if not desk:
            return {"status": "rejected", "reason": "No active desk connected"}
        
        intent = Intent(
            symbol=req.symbol,
            action=req.side.lower(),
            side=req.side.lower(),
            qty=req.qty,
            price=req.price if req.price > 0 else None,
            reason="manual trader intervention",
        )
        
        sym_state = markets_by_symbol.get(req.symbol, latest_market_state)
        default_mid = 3250.0 if req.symbol.upper().startswith("ETH") else 65000.0
        mid_px = float(sym_state.get("mid_price", default_mid))
        dummy_state = ComputedState(
            symbol=req.symbol,
            mid_price=mid_px,
            spread=float(sym_state.get("spread_bps", 2.0)),
            spread_bps=float(sym_state.get("spread_bps", 2.0)),
            order_imbalance=float(sym_state.get("order_imbalance", 0.0)),
            near_imbalance=0.0,
            realized_vol=float(sym_state.get("realized_vol", 0.015)),
            price_change_bps=0.0,
            reference_price=mid_px,
            bid_depth=10.0,
            ask_depth=10.0,
            bid_price=float(sym_state.get("bid_price", mid_px - 0.5)),
            ask_price=float(sym_state.get("ask_price", mid_px + 0.5)),
            extra=dict(pair_filter),
        )
        
        orders = desk.apply(intent, dummy_state, bot_name="manual")
        return {"placed": len(orders), "orders": [o.order_id for o in orders]}

    @app.websocket("/ws/stream")
    async def websocket_stream(websocket: WebSocket):
        await manager.connect(websocket)
        try:
            # Send initial snapshot
            cash = desk.broker.balance() if desk else 100_000.0
            day_start = desk.risk._day_start_balance if (desk and hasattr(desk, "risk")) else cash
            equity = _calc_equity()
            await websocket.send_json({
                "type": "snapshot",
                "metrics": as_dict(store.get_metrics(initial_balance=day_start, current_balance=equity)),
                "market": latest_market_state,
                "trades": [t.to_dict() for t in store.get_trades(limit=50)],
                "positions": desk.broker.positions() if desk else {},
                "detailed_positions": (
                    desk.broker.list_positions_detailed()
                    if (desk and hasattr(desk.broker, "list_positions_detailed"))
                    else []
                ),
                "open_orders": len(desk.broker.open_orders()) if desk else 0,
                "desk_status": "killed" if (desk and desk.risk.killed) else "running",
                "execution_mode": desk.cfg.execution_mode if desk else "paper",
                "broker": desk.cfg.broker if desk else "paper",
                "etoro_env": getattr(desk.broker, "env", desk.cfg.etoro_env) if desk else "demo",
                "crypto_24_7": desk.cfg.crypto_24_7 if desk else True,
                "market_schedule": "24/7" if (not desk or desk.cfg.crypto_24_7) else "session_gated",
                "trust_stage": desk.cfg.trust_stage if desk else "paper",
                "notional_cap": desk.risk.notional_cap if desk else 25000.0,
                "quote_currency": desk.cfg.quote_currency if desk else "EUR",
                "primary_symbol": desk.cfg.primary_symbol if desk else "BTC-EUR",
                "secondary_symbol": desk.cfg.secondary_symbol if desk else "ETH-EUR",
                "external_context": desk.context_provider.get_context().to_dict()
                if (desk and getattr(desk, "context_provider", None))
                else {},
            })
            while True:
                # Keep alive and receive any client messages (heartbeats or ping)
                data = await websocket.receive_text()
                if data == "ping":
                    await websocket.send_text("pong")
        except WebSocketDisconnect:
            manager.disconnect(websocket)
        except Exception:
            manager.disconnect(websocket)

    return app


def as_dict(dataclass_obj) -> dict:
    from dataclasses import asdict
    return asdict(dataclass_obj)


def _create_cloud_app() -> FastAPI:
    """Module-level ASGI app for Render / Docker (`uvicorn crokbot.dashboard.server:app`)."""
    import math
    import threading
    import time
    from collections import deque
    from contextlib import asynccontextmanager

    from ..config import Config
    from ..desk.orchestrator import Desk
    from ..execution.factory import build_broker
    from ..market.candles import CoinbaseCandleFeed
    from ..market.coinbase import CoinbaseFeed
    from ..market.external_context import ExternalContextProvider
    from ..math.indicators import compute_state
    from ..state import BookLevel, OrderBook

    cfg = Config()
    store = TradeStore()
    store.load_from_jsonl(cfg.events_path)
    broker, broker_name = build_broker(cfg)
    cfg.broker = broker_name
    ctx_provider = ExternalContextProvider(
        enable_network=cfg.enable_external_context,
        macro_before_min=cfg.macro_blackout_before_min,
        macro_after_min=cfg.macro_blackout_after_min,
        macro_events=cfg.macro_events,
        crypto_24_7=cfg.crypto_24_7,
    )
    cb_feed = CoinbaseFeed(quote=cfg.quote_currency) if cfg.market_data_source == "coinbase" else None
    candle_feed = CoinbaseCandleFeed(quote=cfg.quote_currency) if cfg.market_data_source == "coinbase" else None
    cloud_desk = Desk(
        cfg=cfg,
        broker=broker,
        trade_store=store,
        context_provider=ctx_provider,
        candle_feed=candle_feed,
        restore_state=True,
    )
    stop_event = threading.Event()

    def _bg_loop():
        tick_count = 0
        btc_hist = deque([65000.0], maxlen=20)
        eth_hist = deque([3250.0], maxlen=20)
        btc_ref, eth_ref = 65000.0, 3250.0
        while not stop_event.is_set() and not cloud_desk.risk.killed:
            tick_count += 1
            if cb_feed:
                books = cb_feed.fetch_books([cfg.primary_symbol, cfg.secondary_symbol])
                btc_book = books.get(cfg.primary_symbol)
                eth_book = books.get(cfg.secondary_symbol)
                if not (btc_book and eth_book and btc_book.best_bid and btc_book.best_ask and eth_book.best_bid and eth_book.best_ask):
                    stop_event.wait(3.0)
                    continue
                btc_mid = (btc_book.best_bid + btc_book.best_ask) / 2.0
                eth_mid = (eth_book.best_bid + eth_book.best_ask) / 2.0
                btc_hist.append(btc_mid)
                eth_hist.append(eth_mid)
            else:
                wave = math.sin(tick_count * 0.45)
                btc_mid = round(65000.0 + wave * 95.0, 2)
                eth_mid = round(3250.0 + wave * 3.0 - 11.0, 2) if (tick_count % 6 in (4, 5)) else round(3250.0 + wave * 5.2, 2)
                btc_hist.append(btc_mid)
                eth_hist.append(eth_mid)
                btc_imb = 1.35 if btc_mid >= btc_ref else 0.70
                eth_imb = 1.30 if eth_mid >= eth_ref else 0.70
                btc_book = OrderBook(
                    symbol=cfg.primary_symbol,
                    bids=[BookLevel(round(btc_mid - 15.0, 2), round(0.05 * btc_imb, 4)), BookLevel(round(btc_mid - 20.0, 2), 0.10)],
                    asks=[BookLevel(round(btc_mid + 15.0, 2), round(0.05 / btc_imb, 4)), BookLevel(round(btc_mid + 20.0, 2), 0.10)],
                )
                eth_book = OrderBook(
                    symbol=cfg.secondary_symbol,
                    bids=[BookLevel(round(eth_mid - 0.8, 2), round(1.0 * eth_imb, 4)), BookLevel(round(eth_mid - 1.3, 2), 2.0)],
                    asks=[BookLevel(round(eth_mid + 0.8, 2), round(1.0 / eth_imb, 4)), BookLevel(round(eth_mid + 1.3, 2), 2.0)],
                )

            # Realistic book update when in Paper mode; Live brokers execute directly against the venue
            if hasattr(cloud_desk.broker, "set_book"):
                cloud_desk.broker.set_book(cfg.primary_symbol, btc_book.best_bid, btc_book.best_ask)  # type: ignore[arg-type]
                cloud_desk.broker.set_book(cfg.secondary_symbol, eth_book.best_bid, eth_book.best_ask)  # type: ignore[arg-type]
            btc_st = compute_state(btc_book, list(btc_hist), reference_price=btc_ref)
            eth_st = compute_state(eth_book, list(eth_hist), reference_price=eth_ref)
            cloud_desk.tick_pair(btc_st, eth_st)

            btc_ref, eth_ref = btc_mid, eth_mid
            stop_event.wait(3.0)

    cloud_app = create_app(desk=cloud_desk, trade_store=store)

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        worker = None
        if os.environ.get("AUTO_START_DESK", "false").strip().lower() in ("1", "true", "yes", "on"):
            stop_event.clear()
            worker = threading.Thread(target=_bg_loop, daemon=True)
            worker.start()
        try:
            yield
        finally:
            stop_event.set()
            cloud_desk.close()

    cloud_app.router.lifespan_context = _lifespan
    return cloud_app


app = _create_cloud_app()
