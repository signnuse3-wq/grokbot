# Graph Report - grokbot  (2026-12-06)

## Corpus Check
- 71 files · ~40,834 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 4 file(s) not represented in the graph (top: (none) 3, .example 1)

## Summary
- 915 nodes · 2678 edges · 54 communities (35 shown, 19 thin omitted)
- Extraction: 83% EXTRACTED · 17% INFERRED · 0% AMBIGUOUS · INFERRED: 464 edges (avg confidence: 0.76)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `46d08648`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- compute_state
- config.py
- create_app
- Config
- test_parser.py
- Candle
- PaperBroker
- target_url
- TradeStore
- Config
- eToro API Conventions
- Review Focus
- trend.py
- services
- external_context.py
- server.py
- CoinbaseAdvancedBroker
- steps
- eToro Account Snapshot
- .close
- Building an eToro API Client
- eToro ID Resolution
- crokbot-trading
- fear_greed.py
- OrderBook
- create_app
- macro_calendar.py
- crokbot_live_run.py
- orchestrator.py
- broker.py
- indicators.py
- run_backtest
- EToroBroker
- compute_state
- client.py
- cli.py
- 8. 44-Hour Telemetry Audit Improvements: Live Fill Sync, Persistence, Security & Trailing Stops (2026-12-01)
- test_desk_wiring_and_dashboard.py

## God Nodes (most connected - your core abstractions)
1. `Config` - 122 edges
2. `Order` - 88 edges
3. `PaperBroker` - 80 edges
4. `Desk` - 61 edges
5. `RiskEngine` - 58 edges
6. `create_app()` - 45 edges
7. `ComputedState` - 44 edges
8. `TradeStore` - 41 edges
9. `OrderBook` - 38 edges
10. `compute_state()` - 33 edges

## Surprising Connections (you probably didn't know these)
- `Completed (End-to-End Core)` --references--> `PaperBroker`  [INFERRED]
  PROGRESS.md → crokbot/execution/paper.py
- `7. Automatic Multi-Source Breaking-News Ingestion (2026-11-29)` --references--> `parse_rss_feed()`  [INFERRED]
  PROGRESS.md → crokbot/market/external_context.py
- `Task 2: Desk Instrumentation & Live Event Streaming` --references--> `Desk`  [INFERRED]
  docs/superpowers/plans/2026-10-28-trading-dashboard.md → crokbot/desk/orchestrator.py
- `9. Repository & Runtime API-Key Security Hardening (2026-12-06)` --references--> `Config`  [INFERRED]
  PROGRESS.md → crokbot/config.py
- `9. Repository & Runtime API-Key Security Hardening (2026-12-06)` --references--> `_require_auth()`  [INFERRED]
  PROGRESS.md → crokbot/dashboard/server.py

## Import Cycles
- None detected.

## Communities (54 total, 19 thin omitted)

### Community 0 - "compute_state"
Cohesion: 0.14
Nodes (11): compute_state(), mid_price(), order_imbalance(), price_change_bps(), spread(), spread_bps(), test_parse_coinbase_l2_book(), test_mid_price() (+3 more)

### Community 2 - "create_app"
Cohesion: 0.11
Nodes (12): on_trade_recorded, as_dict(), create_app(), _calc_equity(), emergency_kill(), get_summary(), inject_world_news(), on_trade_recorded() (+4 more)

### Community 4 - "Config"
Cohesion: 0.07
Nodes (40): gate_and_place, Broker, Order, gate_and_place(), RiskDecision, RiskEngine, _to_utc_dt(), BracketPosition (+32 more)

### Community 5 - "test_parser.py"
Cohesion: 0.11
Nodes (30): _flatten, answers_to_dict, as_bool, as_float, as_int, extract_line, extract_lines, parse_answers (+22 more)

### Community 6 - "Candle"
Cohesion: 0.21
Nodes (12): Candle, parse_candles(), atr(), compute_trend_features(), ema(), pair_signal_from_candles(), session_vwap(), true_ranges() (+4 more)

### Community 8 - "PaperBroker"
Cohesion: 0.11
Nodes (20): cmd_demo, _bg_loop, _new_id, cmd_demo(), _d(), PaperBroker, main, handle_signal (+12 more)

### Community 9 - "target_url"
Cohesion: 0.07
Nodes (29): concurrency, cancel-in-progress, group, DEFAULT_URL, INPUT_URL, SECRET_URL, SINGLE_PING, single_ping (+21 more)

### Community 10 - "TradeStore"
Cohesion: 0.16
Nodes (7): _create_cloud_app, _lifespan, PerformanceMetrics, TradeRecord, TradeStore, main(), Task 1: Trade Data Model, PnL Engine & Event Store

### Community 11 - "Config"
Cohesion: 0.06
Nodes (68): build_desk, place_manual_order, step, step, step, step, _render_state, directional_prompt (+60 more)

### Community 12 - "eToro API Conventions"
Cohesion: 0.11
Nodes (18): Authentication: Bearer OR API key, never both, Closing positions, Comma-separated list query params must use a literal `,`, Demo vs. real environments, Determining a user-key's environment (probing), eToro API Conventions, Field-name casing varies by endpoint, Leverage (+10 more)

### Community 13 - "Review Focus"
Cohesion: 0.22
Nodes (7): Global Constraints, Pro Day-Trader Full Trading Dashboard Implementation Plan, Review Focus, Task 2: Desk Instrumentation & Live Event Streaming, Task 3: FastAPI Backend Server & WebSocket Broadcaster, Task 4: Professional Day-Trader Frontend Terminal, Task 5: End-to-End CLI Integration & Live Runner Verification

### Community 14 - "trend.py"
Cohesion: 0.14
Nodes (11): sentiment_adjusted_policy(), TrendFeatures, _context_blocks(), Decision, evaluate(), position_size(), size_multiplier(), test_position_size_caps_loss_at_one_percent_of_equity() (+3 more)

### Community 15 - "services"
Cohesion: 0.11
Nodes (16): Architecture (5 Strictly Separated Layers), Cloud Deployment (Render), GrokBot Trading Desk (`crokbot`), Quick Start, key, sync, value, services (+8 more)

### Community 16 - "external_context.py"
Cohesion: 0.09
Nodes (14): classify_dated_news(), classify_perp_funding(), _compile_word_regex(), current_session_window(), _decay_impact(), ExternalContext, ExternalContextProvider, NewsItem (+6 more)

### Community 17 - "server.py"
Cohesion: 0.15
Nodes (7): _create_cloud_app(), _bg_loop(), _lifespan(), ManualOrderRequest, ModeSwitchRequest, NewsInjectionRequest, CoinbaseCandleFeed

### Community 18 - "CoinbaseAdvancedBroker"
Cohesion: 0.17
Nodes (5): CoinbaseAdvancedBroker, to_coinbase_product(), test_coinbase_broker_never_retries_post_on_timeout_at_most_once(), test_coinbase_broker_places_post_only_limit_and_idempotent_client_order_id(), test_broker_errors_redact_api_keys_and_bearer_tokens_from_order_reason()

### Community 19 - "steps"
Cohesion: 0.13
Nodes (14): jobs, test, name, on, pull_request, push, branches, name (+6 more)

### Community 20 - "eToro Account Snapshot"
Cohesion: 0.17
Nodes (11): 1. Account-level aggregation formulas, 2. `position.openRate` is in the instrument's NATIVE currency, 3. For LEVERAGED positions, `amount / units` is margin-per-unit, NOT market price, 4. The "fees" figure blends actual fees with dividends — and they are NOT separable, 5. Copy (mirror) positions appear in TWO arrays — pick ONE, Available Cash, Equity, eToro Account Snapshot (+3 more)

### Community 21 - ".close"
Cohesion: 0.33
Nodes (11): Desk, test_dashboard_renders_auto_breaking_news_list_without_manual_input_box(), test_dashboard_context_and_news_injection_endpoint(), test_dashboard_clear_news_and_summary_risk_fields(), test_dashboard_html_renders_top_bar_paper_and_live_buttons_with_red_active_highlight(), test_mode_switch_rejects_live_when_credentials_missing_and_stays_in_paper(), test_mode_switch_toggles_between_paper_and_live_when_credentials_present(), test_public_non_loopback_mutations_rejected_when_dashboard_api_token_unset() (+3 more)

### Community 22 - "Building an eToro API Client"
Cohesion: 0.22
Nodes (8): Building an eToro API Client, Sanity checks before merging, Step 1 — Two distinct clients (Public API + SSO/STS), Step 2 — Discriminated-union credentials, Step 3 — Retry strategy by HTTP error class, Step 4 — Typed error class hierarchy, Step 5 — 401-then-refresh-once, When to use

### Community 23 - "eToro ID Resolution"
Cohesion: 0.22
Nodes (8): 1. IDs are stable — persist a mapping for known assets/users, 2. Live-resolve only for unknowns, 3. The signed-in user is special, 4. Enrich instruments with metadata after ID resolution, 5. Never guess an ID, eToro ID Resolution, Instruments (symbol → instrumentID), Users (CID ↔ username, for mirror-display)

### Community 35 - "fear_greed.py"
Cohesion: 0.13
Nodes (5): classify_sentiment(), FearGreedState, generate_sentiment_alert(), get_fear_greed_index(), mock_fear_greed_source()

### Community 36 - "OrderBook"
Cohesion: 0.14
Nodes (13): _demo_book, _demo_book(), CoinbaseFeed, parse_coinbase_book(), BookLevel, OrderBook, book, test_compute_state (+5 more)

### Community 37 - "create_app"
Cohesion: 0.13
Nodes (15): as_dict, create_app, _calc_equity, emergency_kill, export_trades, get_dashboard, get_health, get_market (+7 more)

### Community 38 - "macro_calendar.py"
Cohesion: 0.25
Nodes (6): _et_to_utc(), in_macro_blackout(), _is_us_dst(), _nth_weekday_of_month(), scheduled_events_near(), _to_utc()

### Community 39 - "crokbot_live_run.py"
Cohesion: 0.13
Nodes (3): closed_only(), Inventory, Position

### Community 40 - "orchestrator.py"
Cohesion: 0.11
Nodes (6): classify_news_headlines(), test_classify_news_headlines_detects_critical_world_and_macro_events(), test_config_repr_and_str_never_expose_api_keys_or_secrets(), test_env_example_and_render_yaml_have_no_populated_secret_values(), test_no_api_keys_or_secret_files_tracked_in_git(), test_news_classifier_uses_word_boundaries_avoiding_false_positives()

### Community 41 - "broker.py"
Cohesion: 0.14
Nodes (6): _resolve_instrument_id, Fill, redact_secrets(), Side, build_cdp_jwt(), _resolve_instrument_id()

### Community 44 - "indicators.py"
Cohesion: 0.15
Nodes (9): _returns, realized_vol, compute_pair_ratio(), compute_pair_signal(), realized_vol(), realized_vol_from_log(), _returns(), test_realized_vol (+1 more)

### Community 45 - "run_backtest"
Cohesion: 0.23
Nodes (8): aggregate_trend_candles(), BacktestReport, run_backtest(), _choppy_flat_candles(), test_backtest_profitable_uptrend_accounts_for_fees_and_evaluates_live_gate(), test_backtest_refuses_to_churn_in_tight_chop_below_fee_hurdle(), test_cli_backtest_offline_synthetic_smoke(), _trending_rally_candles()

### Community 46 - "EToroBroker"
Cohesion: 0.08
Nodes (21): cmd_etoro_ping, next_cap, stage_multiplier, cmd_etoro_ping(), next_cap(), stage_multiplier(), EToroBroker, build_broker() (+13 more)

### Community 47 - "compute_state"
Cohesion: 0.18
Nodes (11): compute_state, mid_price, order_imbalance, price_change_bps, realized_vol_from_log, spread, spread_bps, test_mid_price (+3 more)

### Community 48 - "client.py"
Cohesion: 0.25
Nodes (5): cmd_jev_ping, get_client, _heuristic_answer(), JevClient, _parse_prompt_state()

### Community 49 - "cli.py"
Cohesion: 0.33
Nodes (6): main, cmd_backtest(), cmd_jev_ping(), main(), _synthetic_walk_candles(), get_client()

### Community 52 - "test_desk_wiring_and_dashboard.py"
Cohesion: 0.83
Nodes (3): _book(), _breakout_candles(), test_default_desk_disables_legacy_mm_and_house_churn_and_runs_trend_brackets()

## Knowledge Gaps
- **13 isolated node(s):** `crokbot-trading`, `get_dashboard`, `export_trades`, `get_market`, `step` (+8 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 324 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **19 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Config` connect `Config` to `config.py`, `Config`, `OrderBook`, `Candle`, `crokbot_live_run.py`, `orchestrator.py`, `broker.py`, `TradeStore`, `run_backtest`, `trend.py`, `EToroBroker`, `cli.py`, `server.py`, `8. 44-Hour Telemetry Audit Improvements: Live Fill Sync, Persistence, Security & Trailing Stops (2026-12-01)`, `test_desk_wiring_and_dashboard.py`, `.close`?**
  _High betweenness centrality (0.121) - this node is a cross-community bridge._
- **Are the 34 inferred relationships involving `Config` (e.g. with `_create_cloud_app` and `Bot`) actually correct?**
  _`Config` has 34 INFERRED edges - model-reasoned connections that need verification._
- **What connects `crokbot-trading`, `get_dashboard`, `export_trades` to the rest of the system?**
  _13 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `compute_state` be split into smaller, more focused modules?**
  _Cohesion score 0.14285714285714285 - nodes in this community are weakly interconnected._
- **Why does `PaperBroker` connect `PaperBroker` to `Config`, `OrderBook`, `Candle`, `orchestrator.py`, `broker.py`, `TradeStore`, `Config`, `run_backtest`, `Review Focus`, `EToroBroker`, `services`, `cli.py`, `8. 44-Hour Telemetry Audit Improvements: Live Fill Sync, Persistence, Security & Trailing Stops (2026-12-01)`, `test_desk_wiring_and_dashboard.py`, `.close`?**
  _High betweenness centrality (0.088) - this node is a cross-community bridge._
- **Are the 21 inferred relationships involving `Order` (e.g. with `Desk` and `CoinbaseAdvancedBroker`) actually correct?**
  _`Order` has 21 INFERRED edges - model-reasoned connections that need verification._
- **Should `create_app` be split into smaller, more focused modules?**
  _Cohesion score 0.10869565217391304 - nodes in this community are weakly interconnected._