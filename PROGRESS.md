# CrokBotTrading Progress

## Completed (End-to-End Core)
- **Architecture**: Mapped to the article (state -> Jev -> policy -> risk -> execution).
- **Environment**: Verified the host `openrouter/typesafe/jev-router` via Omniroute connection (localhost:20128) is alive and configured.
- **Math**: `math/indicators.py` computes mid, spread, imbalance, realized vol (no model arithmetic).
- **Jev Client**: `jev/client.py` and `jev/parser.py` wire the decision battery (Choice/Score/Noul-shaped prompts).
- **Policy**: `policy/compose.py` applies code-owned thresholds, weights, and Jev's confidence gates (acting on $\ge$ 0.6).
- **Risk Engine**: `risk/engine.py` hard-coded deterministic checks (max notional, price bands, self-trade, daily loss, kill switch).
- **Broker Execution**: `execution/broker.py` defines the protocol. `PaperBroker` implemented and tested. eToro stub added.
- **Desk Orchestrator**: `desk/orchestrator.py` runs MarketMaker, House, and Directional bots. Trust ladder scales exposure.
- **CLI / Demo**: Full offline pipeline verified (34 tests passing, demo ticks a synthetic order book end-to-end).

## Recent Improvements

### eToro Broker Implementation Fixed
Updated `execution/etoro.py` with correct eToro Public API endpoints:
- **Market orders**: `POST /trading/execution/{env}/market-open-orders/by-amount`
- **Limit orders**: `POST /trading/execution/{env}/limit-orders`
- **Positions**: `GET /trading/info/{env}/pnl` (returns positions + balance)
- **Open orders**: `GET /trading/info/{env}/pnl` (extracts orders from clientPortfolio)
- **Cancel**: `DELETE /trading/execution/{env}/orders/{order_id}`
- **Instrument ID resolution**: Built-in mapping for AAPL(1001), TSLA(1111), NVDA(1137), etc.
- **Rate limiting**: Enforces eToro's 20 req/min rolling window with >=3s spacing
- **Environment support**: `demo` (default) or `real` trading mode

### Key Implementation Details
- Uses `x-api-key` + `x-user-key` auth (NOT `Authorization: Bearer`)
- Instrument IDs use eToro's numeric system (symbol -> ID lookup with fallback defaults)
- `env` parameter controls demo vs real trading
- Proper error handling with status messages

## Next Steps
- Connect the live market data feed (needs WebSockets or REST polling).
- Live-test Jev latency and confidence distributions.
- Consider implementing position close endpoint (`POST /trading/execution/{env}/market-close-orders/positions/{positionId}`).

## Integration Points

### eToro Credentials Required
Set these environment variables:
- `ETORO_USERNAME` / `ETORO_PASSWORD` (or use the api_key/user_key via config)
- `EXECUTION_MODE=live` to use live broker, `EXECUTION_MODE=paper` for simulation

### Jev Integration
- Uses Omniroute router at `localhost:20128`
- Model: `openrouter/typesafe/jev-router`
- Confidence gate: responses with confidence < 0.6 are treated as no-op

### 4. Coinbase Day-Trader Review, World Event News & Outside Influences (2026-11-29)
- **Live Coinbase Public L2 Feed (`crokbot/market/coinbase.py`)**:
  - Polls unauthenticated Coinbase Exchange L2 order books (`BTC-USD`, `ETH-USD`) with rolling mid-price history and automatic simulated fallback when offline.
- **World Event News, Fear & Greed & Liquidity Session Context (`crokbot/market/external_context.py`, `crokbot/market/fear_greed.py`)**:
  - Wired real Crypto Fear & Greed Index (`api.alternative.me`) with TTL caching, CryptoCompare world/crypto news feed + deterministic severity/sentiment classifier (`macro_fed`, `security_hack`, `regulatory`, `geopolitical`, `etf_institutional`), and UTC liquidity session windows (`us_market_open`, `weekend_thin`, etc.).
  - Added `/api/context` and `POST /api/context/news` endpoints plus live dashboard display in `dashboard.html`.
- **Policy, Risk & Fee Gates (`crokbot/policy/compose.py`, `crokbot/risk/engine.py`, `crokbot/jev/client.py`, `crokbot/desk/orchestrator.py`)**:
  - Added **Critical World-News Circuit Breaker**, **Bearish High-Impact News Filter**, **Coinbase Maker-Fee Spread Hurdle** (`2 * maker_fee_bps`), Fear & Greed sentiment scaling, weekend thin-liquidity sizing, portfolio-wide exposure caps, and Hypothesis property-based invariant tests (**42 tests passing**).


### 5. Coinbase Day-Trader Architecture & Strategy Redesign (2026-11-29)
- **Fee-Aware, Realistic Paper Execution (`crokbot/execution/paper.py`, `crokbot/config.py`)**:
  - Configured real EU/UK Coinbase Advanced base tier fees (`25 bps` maker / `50 bps` taker + `2 bps` slippage, `Decimal` balance accounting) and strict `trade_through=True` limit fills instead of synthetic alternating mid sweeps.
  - Switched default pairs to `BTC-EUR` and `ETH-EUR` (`QUOTE_CURRENCY=EUR`) to match the €300 account without FX mismatch.
- **Eliminated Inter-Bot Churn & Replaced With `PositionManager` (`crokbot/strategy/position_manager.py`)**:
  - Disabled unprofitable retail-tier 1-cent-spread market-making and House zero-flattening seats by default (kept configurable for high-volume/rebate tiers).
  - Added `PositionManager` owning post-only maker entries with strict TTL (`entry_ttl_seconds`), ATR stop-losses, resting post-only maker take-profits (`>= 2R`), `+1R` fee-adjusted breakeven ratchet, and `time_stop_bars` exits.
- **Multi-Timeframe Candle Trend Strategy (`crokbot/market/candles.py`, `crokbot/math/ta.py`, `crokbot/strategy/trend.py`)**:
  - Added closed-bar Coinbase OHLCV candle feed (`1h` signal + `6h` trend), pure-code EMA/ATR/session-VWAP/multi-bar ETH/BTC filter, 1% equity risk-per-trade sizing, and a `3x` round-trip fee hurdle (`>= 231 bps`).
- **Hardened Deterministic `RiskEngine` (`crokbot/risk/engine.py`)**:
  - Added UTC midnight daily rollover (`maybe_roll_day`), high-water-mark max drawdown gate (`max_drawdown_pct`), daily trade cap (`max_trades_per_day`), and consecutive-loss cooldown (`loss_cooldown_minutes`), while exempting risk-reducing protective exits.
- **Scheduled Macro Blackout, Perp Funding & News Recency Decay (`crokbot/market/macro_calendar.py`, `crokbot/market/external_context.py`)**:
  - Added no-new-entries blackout window (`[-15m, +30m]`) around official FOMC decisions, first-Friday US Non-Farm Payrolls, and custom ISO macro timestamps (`MACRO_EVENTS`).
  - Added headline deduplication + recency decay (`30m` half-life, `2h` expiry), OKX public perpetual funding crowding dampen (`0.65x` into crowded longs/shorts), and dashboard manual news inject/clear UI.
- **Walk-Forward Backtester & Native Coinbase Broker (`crokbot/backtest/engine.py`, `crokbot/execution/coinbase_broker.py`, `crokbot/cli.py`)**:
  - Added zero-lookahead, pessimistic-intrabar `python -m crokbot backtest` CLI with explicit `LIVE GATE` (expectancy, profit factor, drawdown) plus `CoinbaseAdvancedBroker` (CDP ES256 JWT, post-only limits, at-most-once UUID `client_order_id`).
  - Full test suite verified green: **65 / 65 automated tests passing**.


### 6. Top-Bar Live / Paper Mode Switch & Safe Broker Hot-Swap (2026-11-29)
- **Broker Factory & Runtime Mode Switch (`crokbot/execution/factory.py`, `crokbot/desk/orchestrator.py`)**:
  - Added `build_broker()` and `Desk.switch_execution_mode()` to safely hot-swap between `PaperBroker` and `CoinbaseAdvancedBroker` / `EToroBroker`, validating credentials before cancelling open orders or swapping brokers (automatically dropping trust stage to `small` on live switch).
- **Dashboard Top-Bar Toggle (`dashboard.html`, `crokbot/dashboard/server.py`)**:
  - Added `GET /api/mode`, `POST /api/mode` (with real-time WebSocket `mode_switch` broadcast), and prominent top-bar **PAPER** / **LIVE** buttons with whichever mode is active highlighted in **RED** (`var(--red)`).
  - Full test suite verified green: **68 / 65 -> 68 / 68 automated tests passing**.


### 7. Automatic Multi-Source Breaking-News Ingestion (2026-11-29)
- **Replaced Dead CryptoCompare Endpoint With Live Multi-Source RSS Wire (`crokbot/market/external_context.py`)**:
  - Added `parse_rss_feed()` (RFC-2822 timestamps + XML item extraction) polling Google Macro/Crypto News (`when:2h`), CoinDesk, Cointelegraph, and CNBC World Economy automatically every `60s`, with automatic change detection (`on_update`) pushing live `external_context` frames over WebSocket.
- **Removed Manual News Input Box From Dashboard (`dashboard.html`)**:
  - Replaced the manual input/inject form with a live `AUTO BREAKING-NEWS WIRE` headline stream (`#auto-news-list`) populated automatically on snapshot, tick, and live wire updates.
  - Full test suite verified green: **71 / 71 automated tests passing**.


### 8. 44-Hour Telemetry Audit Improvements: Live Fill Sync, Persistence, Security & Trailing Stops (2026-12-01)
- **P0 — Live Order Reconciliation, API Token Auth & Rotating Audit Log**:
  - Added `Broker.sync_order()` and `CoinbaseAdvancedBroker.sync_order()` (`GET /api/v3/brokerage/orders/historical/{id}`) wired into `PositionManager.step_symbol()` so resting live Coinbase maker entries and take-profits immediately sync fill prices/fees and arm protective stops.
  - Added `DASHBOARD_API_TOKEN` bearer/`X-API-Token` authentication on all mutating `POST` routes (`server.py` + `authedPost` browser prompt in `dashboard.html`) and restricted CORS defaults.
  - Stopped writing 3-second `tick` heartbeats to `events.jsonl` (eliminating ~72 MB/day disk growth while keeping live WebSocket tick streaming), added `5 MB × 3` `RotatingFileHandler`, and switched `PaperBroker` to restart-safe session-prefixed order IDs.
- **P1 — Crash-Safe State Persistence, Accurate Win-Rate Accounting & Word-Boundary News Regex**:
  - Implemented atomic `save_state()` / `load_state()` (`data/trading_state.json`) across `Desk`, `PaperBroker`, `PositionManager`, and `RiskEngine` so active brackets, cash, positions, open orders, daily trade counts, high-water-mark drawdown, and cooldowns survive restarts.
  - Fixed `PaperBroker` so opening entry legs record `realized_pnl = 0.0` and carry entry fees onto the closing leg (preventing open entries from inflating `losing_trades`), upgraded `TradeStore` to $O(1)$ ID indexing, and added `"fill"` / `"order_cancel"` replay in `load_from_jsonl()`.
  - Upgraded `classify_news_headlines()` to compiled `\b...\b` word-boundary regexes so words like `"banking"`, `"software"`, `"hardware"`, or `"hackathon"` never trigger false `"ban"` / `"war"` / `"hack"` alerts.
- **P2 & P3 — Live Bracket Telemetry UI, `+1.5R` Trailing Stop, Parallel Book Polling & Dead-Code Cleanup**:
  - Replaced dead static legacy bot cards in `dashboard.html` with live **Active Trend & ATR Brackets** (`#active-brackets-box`) and **Risk Engine & Daily Trade Budget** (`#risk-budget-detail`), plus dynamic `€`/`$` formatting and `BTC-EUR` / `ETH-EUR` controls.
  - Added `+1.5R` trailing stop ratcheting (`trail_start_r`, `trail_distance_r`) in `PositionManager`, concurrent `CoinbaseFeed.fetch_books()` via `ThreadPoolExecutor`, and removed `873` lines of unused dead modules (`alerts.py`, `liquidity.py`, `coin_indicators.py`, `portfolio_risk.py`).
  - Full test suite verified green: **82 / 82 automated tests passing**.


### 9. Repository & Runtime API-Key Security Hardening (2026-12-06)
- **Static & Template Secret Protection (`.gitignore`, `.env.example`, `render.yaml`, `tests/test_no_secrets_in_repo.py`)**:
  - Verified zero hardcoded API keys, tokens, or private keys across all tracked files, sanitized `.env.example` placeholders, hardened `.gitignore` (`*cdp_api_key*.json`, `*credentials*.json`, `*secret*.json`, `*.pem`, `*.key`, `*.p12`, `*.pfx`), and added CI checks enforcing empty `.env.example` secrets, `sync: false` on all `render.yaml` secret keys, and regex guards for GitHub PATs, PEM keys, `sk-` router keys, Coinbase CDP UUID keys, Render `rnd_` keys, JWTs, and URL credentials.
- **Runtime Secret Redaction & Public Mutation Gate (`crokbot/config.py`, `crokbot/execution/`, `crokbot/dashboard/server.py`)**:
  - Marked all 7 credential fields in `Config` with `Field(..., repr=False)` so `repr(cfg)` / `str(cfg)` never print live secrets.
  - Added `redact_secrets()` in `crokbot/execution/broker.py` and wired it into `CoinbaseAdvancedBroker`, `EToroBroker`, and `crokbot_live_run.py` so upstream error payloads/exceptions cannot leak API keys or Bearer tokens to `/ws/stream`, `/api/trades`, or `events.jsonl`.
  - Updated `_require_auth()` in `crokbot/dashboard/server.py` to reject non-loopback mutating `POST` requests with `403 Forbidden` whenever `DASHBOARD_API_TOKEN` is unset on a public deployment.
  - Full test suite verified green: **87 / 87 automated tests passing**.


### 10. 5-Year Crypto Day-Trader Design Audit & V2 Engine Upgrades (2026-12-16)
- **Macro Bull/Bear Regime & Candle Microstructure Filters (`crokbot/math/ta.py`, `crokbot/strategy/trend.py`, `crokbot/config.py`)**:
  - Added Wilder's `rsi`, Relative Volume (`rvol`), candle `close_location` (`(close - low)/(high - low)`), `extension_atr`, and 20/50 HTF macro EMA + `min_trend_slope_bps` (`35 bps`) alignment so bear-market dead-cat bounces and flat sideways ranges are classified as `"flat"` rather than `"up"`.
  - Fixed the calm-bull-market ATR / fee-hurdle paradox (`min_atr_bps = 25 bps`, `min_stop_bps = 120 bps`, `stop_atr_mult = 3.5`, `reward_risk = 2.5`) so low-volatility bull uptrends (`~50 bps` 1h ATR) clear the `231 bps` `3x` fee hurdle with genuine positive after-fee R:R while dead `<25 bps` chop stays blocked.
  - Enforced Session VWAP alignment (`close >= vwap`), strong breakout candle closes (`close_location >= 0.55`), volume participation (`rvol >= 1.0`), and BTC macro downtrend blocking on ETH longs (`btc_trend_dir == "down"`).
- **Hybrid Maker-First Breakout Execution, Chandelier Trailing & Portfolio Correlation Guard (`crokbot/strategy/position_manager.py`, `crokbot/desk/orchestrator.py`)**:
  - Solved passive-limit adverse selection on breakouts (`chase_breakout_on_ttl = True`): tries post-only maker (`25 bps`) first and executes continuation market fallback on TTL only when price holds above the breakout within `max_chase_slip_atr`, plus immediate pending-order cancellation on `force_exit`.
  - Replaced premature `+1.0R` breakeven chokes and 1h-EMA-wiggle taker dumps with continuous Chandelier trailing (`trail_start_r = 0.5`, `trail_distance_r = 1.0`, `breakeven_at_r = 1.6`) and smart `time_stop` that never cuts risk-free runners.
  - Added correlated same-side portfolio sizing haircut (`correlated_position_mult = 0.5`) when both `BTC` and `ETH` signal in the same direction.
- **Production Market-Feed, eToro Accounting & Test-Isolation Fixes (`crokbot_live_run.py`, `server.py`, `etoro.py`, `coinbase.py`, `tests/conftest.py`)**:
  - Removed synthetic `$56k`/`$65k` fallback book injection during transient 1-tick Coinbase L2 timeouts (preventing phantom resting-order fills), enabled HTTP keep-alive session reuse in `CoinbaseFeed`, fixed `EToroBroker.balance()` to compute `credit - manual ordersForOpen - orders`, and isolated `pytest` persistence paths via `tests/conftest.py`.
  - Validated on 180-day (`4,320`-bar) live Coinbase `BTC-EUR` & `ETH-EUR` data (`BTC-EUR` improved from `-8.63%` / `PF 0.34` to `+0.54%` / `PF 1.16` `LIVE GATE: PASS` during a `-24.4%` BTC drop; `ETH-EUR` improved from `-15.16%` to `-1.06%`, `Max DD < 2.7%`).
  - Full test suite verified green: **94 / 94 automated tests passing**.


### 11. eToro Demo/Real Routing, Resync, Order-Limit Guards & 24/7 Crypto Live Launch (2026-12-17 – 2026-12-18)
- **eToro Broker Demo/Real Execution, Ticker Resolution & Close Paths (`crokbot/execution/etoro.py`, `crokbot/execution/factory.py`, `crokbot/desk/orchestrator.py`, `crokbot/dashboard/server.py`, `dashboard.html`)**:
  - Wired `EToroBroker` `demo` vs `real` endpoint routing, batch instrument metadata lookup (`/market-data/instruments`), native single-lot/partial/close-all position endpoints (`POST /api/positions/close`, `POST /api/positions/close_all`), and `POST /api/resync` with paper-trade purge support (`TradeStore.purge_paper_trades()`).
  - Updated `RiskEngine` (`crokbot/risk/engine.py`) to include pending non-reducing open order notional in projected portfolio exposure caps, and removed a duplicate `POST /api/resync` route in `server.py`.
- **24/7 eToro Crypto Schedule & Full Weekend Sizing (`crokbot/config.py`, `crokbot/market/external_context.py`, `crokbot/strategy/trend.py`, `crokbot/policy/compose.py`, `crokbot/execution/etoro.py`, `crokbot_live_run.py`, `dashboard.html`, `render.yaml`)**:
  - Added `CRYPTO_24_7=true` and `WEEKEND_SIZE_MULTIPLIER=1.0` so eToro crypto pairs (`BTC-GBP`, `ETH-GBP`, etc.) trade continuously 24/7 at full configured size across Saturday/Sunday without the legacy `0.75x` `weekend_thin` haircut.
  - Added `is_crypto_symbol()`, `EToroBroker.supports_24_7_crypto`, `EToroBroker.is_24_7_symbol()`, and `EToroBroker.trading_schedule()` (`24/7` for crypto vs `market_hours` for equities), and surfaced `crypto_24_7` / `market_schedule` across `/api/health`, `/api/mode`, `/api/summary`, WebSocket snapshots, and the dashboard `CRYPTO 24/7` badge.
- **Live Verification, Knowledge Graphs & GitHub Push**:
  - Verified eToro Real & Demo API key authentication (HTTP 200), switched local `.env` to `LIVE` (`etoro`, `env=real`, `trust=small` `0.25x` safety cap), and launched `crokbot_live_run.py` on `http://127.0.0.1:8000`.
  - Refreshed `graft` wiring graph (555 nodes, 1,799 edges, check OK) and `graphify` knowledge graph (1,015 nodes, 3,080 edges, 63 communities), pushed commit `224dbfb` to `origin/main`, and verified full test suite green: **115 / 115 automated tests passing** (`tests/test_etoro_crypto_24_7.py`, `tests/test_etoro_tickers_and_resync.py`, `tests/test_total_order_limit.py`).
