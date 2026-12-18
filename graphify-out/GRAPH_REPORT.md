# Graph Report - grokbot  (2026-12-18)

## Corpus Check
- 78 files · ~50,436 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 4 file(s) not represented in the graph (top: (none) 3, .example 1)

## Summary
- 1015 nodes · 3080 edges · 63 communities (42 shown, 21 thin omitted)
- Extraction: 84% EXTRACTED · 16% INFERRED · 0% AMBIGUOUS · INFERRED: 491 edges (avg confidence: 0.76)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `4b18b096`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- indicators.py
- PositionManager
- create_app
- orchestrator.py
- Config
- test_parser.py
- test_daytrader_v2_upgrades.py
- compute_state
- target_url
- TradeStore
- Config
- eToro API Conventions
- Review Focus
- pytest
- services
- external_context.py
- broker.py
- CoinbaseAdvancedBroker
- steps
- eToro Account Snapshot
- .close
- Building an eToro API Client
- eToro ID Resolution
- crokbot-trading
- fear_greed.py
- .place
- create_app
- macro_calendar.py
- crokbot_live_run.py
- server.py
- test_etoro_crypto_24_7.py
- Integration Points
- ExternalContextProvider
- EToroBroker
- factory.py
- cli.py
- test_p1_persistence_metrics_news.py
- .__init__
- config.py
- OrderBook
- .save_state
- test_no_secrets_in_repo.py
- build_live_runner_config
- candles.py
- coinbase_broker.py
- state.py
- _create_cloud_app
- main

## God Nodes (most connected - your core abstractions)
1. `Config` - 143 edges
2. `Order` - 94 edges
3. `PaperBroker` - 85 edges
4. `Desk` - 73 edges
5. `create_app()` - 60 edges
6. `RiskEngine` - 60 edges
7. `TradeStore` - 55 edges
8. `EToroBroker` - 51 edges
9. `ComputedState` - 46 edges
10. `OrderBook` - 40 edges

## Surprising Connections (you probably didn't know these)
- `Task 2: Desk Instrumentation & Live Event Streaming` --references--> `Desk`  [INFERRED]
  docs/superpowers/plans/2026-10-28-trading-dashboard.md → crokbot/desk/orchestrator.py
- `Completed (End-to-End Core)` --references--> `PaperBroker`  [INFERRED]
  PROGRESS.md → crokbot/execution/paper.py
- `9. Repository & Runtime API-Key Security Hardening (2026-12-06)` --references--> `Config`  [INFERRED]
  PROGRESS.md → crokbot/config.py
- `9. Repository & Runtime API-Key Security Hardening (2026-12-06)` --references--> `_require_auth()`  [INFERRED]
  PROGRESS.md → crokbot/dashboard/server.py
- `8. 44-Hour Telemetry Audit Improvements: Live Fill Sync, Persistence, Security & Trailing Stops (2026-12-01)` --references--> `TradeStore`  [INFERRED]
  PROGRESS.md → crokbot/dashboard/store.py

## Import Cycles
- None detected.

## Communities (63 total, 21 thin omitted)

### Community 0 - "indicators.py"
Cohesion: 0.10
Nodes (19): _returns, compute_state, mid_price, order_imbalance, price_change_bps, realized_vol, realized_vol_from_log, spread (+11 more)

### Community 1 - "PositionManager"
Cohesion: 0.16
Nodes (12): run_backtest(), BracketPosition, PendingEntry, PositionManager, Signal, test_maker_first_breakout_chases_continuation_on_ttl_and_cancels_pending_on_force_exit(), test_coinbase_broker_sync_order_detects_live_maker_fill_and_arms_stop(), test_position_manager_trailing_stop_locks_in_gains_above_1_5_r() (+4 more)

### Community 2 - "create_app"
Cohesion: 0.12
Nodes (13): as_dict(), create_app(), _calc_equity(), close_all_open_positions(), close_single_position(), emergency_kill(), get_summary(), inject_world_news() (+5 more)

### Community 3 - "orchestrator.py"
Cohesion: 0.15
Nodes (6): TrendFeatures, _context_blocks(), Decision, evaluate(), position_size(), test_position_size_caps_loss_at_one_percent_of_equity()

### Community 4 - "Config"
Cohesion: 0.06
Nodes (49): cmd_demo, _new_id, gate_and_place, cmd_demo(), Order, _d(), PaperBroker, main (+41 more)

### Community 5 - "test_parser.py"
Cohesion: 0.11
Nodes (30): _flatten, answers_to_dict, as_bool, as_float, as_int, extract_line, extract_lines, parse_answers (+22 more)

### Community 6 - "test_daytrader_v2_upgrades.py"
Cohesion: 0.16
Nodes (17): Candle, compute_pair_signal(), atr(), compute_trend_features(), ema(), pair_signal_from_candles(), rsi(), session_vwap() (+9 more)

### Community 8 - "compute_state"
Cohesion: 0.16
Nodes (10): compute_state(), mid_price(), order_imbalance(), price_change_bps(), spread(), spread_bps(), test_mid_price(), test_order_imbalance() (+2 more)

### Community 9 - "target_url"
Cohesion: 0.07
Nodes (29): concurrency, cancel-in-progress, group, DEFAULT_URL, INPUT_URL, SECRET_URL, SINGLE_PING, single_ping (+21 more)

### Community 10 - "TradeStore"
Cohesion: 0.13
Nodes (9): _create_cloud_app, PerformanceMetrics, TradeRecord, TradeStore, Task 1: Trade Data Model, PnL Engine & Event Store, test_api_resync_endpoint_purges_paper_trades_and_returns_live_ticker_positions(), test_dashboard_html_renders_ticker_positions_and_resync_button(), test_trade_store_purge_paper_trades_removes_paper_records_and_rewrites_jsonl() (+1 more)

### Community 11 - "Config"
Cohesion: 0.06
Nodes (68): build_desk, place_manual_order, step, step, step, step, _render_state, directional_prompt (+60 more)

### Community 12 - "eToro API Conventions"
Cohesion: 0.11
Nodes (18): Authentication: Bearer OR API key, never both, Closing positions, Comma-separated list query params must use a literal `,`, Demo vs. real environments, Determining a user-key's environment (probing), eToro API Conventions, Field-name casing varies by endpoint, Leverage (+10 more)

### Community 13 - "Review Focus"
Cohesion: 0.25
Nodes (7): Global Constraints, Pro Day-Trader Full Trading Dashboard Implementation Plan, Review Focus, Task 2: Desk Instrumentation & Live Event Streaming, Task 3: FastAPI Backend Server & WebSocket Broadcaster, Task 4: Professional Day-Trader Frontend Terminal, Task 5: End-to-End CLI Integration & Live Runner Verification

### Community 14 - "pytest"
Cohesion: 0.27
Nodes (6): sentiment_adjusted_policy(), size_multiplier(), test_weekend_session_window_and_sizing_stay_full_size_in_24_7_crypto_mode(), test_macro_calendar_custom_iso_events_and_trend_entry_block(), test_macro_calendar_detects_2026_fomc_and_nfp_blackout_windows(), test_perp_funding_crowding_dampens_position_size()

### Community 15 - "services"
Cohesion: 0.11
Nodes (16): Architecture (5 Strictly Separated Layers), Cloud Deployment (Render), GrokBot Trading Desk (`crokbot`), Quick Start, key, sync, value, services (+8 more)

### Community 16 - "external_context.py"
Cohesion: 0.10
Nodes (11): classify_dated_news(), classify_perp_funding(), current_session_window(), _decay_impact(), ExternalContext, NewsItem, parse_rss_feed(), 7. Automatic Multi-Source Breaking-News Ingestion (2026-11-29) (+3 more)

### Community 17 - "broker.py"
Cohesion: 0.18
Nodes (3): Broker, Fill, Side

### Community 18 - "CoinbaseAdvancedBroker"
Cohesion: 0.21
Nodes (4): CoinbaseAdvancedBroker, test_coinbase_broker_never_retries_post_on_timeout_at_most_once(), test_coinbase_broker_places_post_only_limit_and_idempotent_client_order_id(), test_broker_errors_redact_api_keys_and_bearer_tokens_from_order_reason()

### Community 19 - "steps"
Cohesion: 0.13
Nodes (14): jobs, test, name, on, pull_request, push, branches, name (+6 more)

### Community 20 - "eToro Account Snapshot"
Cohesion: 0.17
Nodes (11): 1. Account-level aggregation formulas, 2. `position.openRate` is in the instrument's NATIVE currency, 3. For LEVERAGED positions, `amount / units` is margin-per-unit, NOT market price, 4. The "fees" figure blends actual fees with dividends — and they are NOT separable, 5. Copy (mirror) positions appear in TWO arrays — pick ONE, Available Cash, Equity, eToro Account Snapshot (+3 more)

### Community 21 - ".close"
Cohesion: 0.27
Nodes (12): _lifespan, Desk, test_api_close_position_and_close_all_endpoints_flatten_open_trades(), test_dashboard_html_has_demo_live_toggle_and_close_trade_controls(), test_mode_switch_toggles_between_paper_etoro_demo_and_etoro_live_real(), test_dashboard_html_renders_top_bar_paper_and_live_buttons_with_red_active_highlight(), test_mode_switch_rejects_live_when_credentials_missing_and_stays_in_paper(), test_mode_switch_toggles_between_paper_and_live_when_credentials_present() (+4 more)

### Community 22 - "Building an eToro API Client"
Cohesion: 0.22
Nodes (8): Building an eToro API Client, Sanity checks before merging, Step 1 — Two distinct clients (Public API + SSO/STS), Step 2 — Discriminated-union credentials, Step 3 — Retry strategy by HTTP error class, Step 4 — Typed error class hierarchy, Step 5 — 401-then-refresh-once, When to use

### Community 23 - "eToro ID Resolution"
Cohesion: 0.22
Nodes (8): 1. IDs are stable — persist a mapping for known assets/users, 2. Live-resolve only for unknowns, 3. The signed-in user is special, 4. Enrich instruments with metadata after ID resolution, 5. Never guess an ID, eToro ID Resolution, Instruments (symbol → instrumentID), Users (CID ↔ username, for mirror-display)

### Community 35 - "fear_greed.py"
Cohesion: 0.14
Nodes (5): classify_sentiment(), FearGreedState, generate_sentiment_alert(), get_fear_greed_index(), mock_fear_greed_source()

### Community 36 - ".place"
Cohesion: 0.23
Nodes (5): normalize_etoro_symbol(), _mock_resp(), test_etoro_broker_maps_crypto_pair_symbols_and_uses_real_vs_demo_urls(), test_etoro_broker_partial_close_sends_units_to_deduct_and_close_position_works(), test_etoro_broker_sell_on_open_long_routes_to_market_close_orders_endpoint()

### Community 37 - "create_app"
Cohesion: 0.12
Nodes (17): as_dict, create_app, _calc_equity, emergency_kill, export_trades, get_dashboard, get_health, get_market (+9 more)

### Community 38 - "macro_calendar.py"
Cohesion: 0.25
Nodes (6): _et_to_utc(), in_macro_blackout(), _is_us_dst(), _nth_weekday_of_month(), scheduled_events_near(), _to_utc()

### Community 39 - "crokbot_live_run.py"
Cohesion: 0.13
Nodes (4): CoinbaseFeed, parse_coinbase_book(), test_parse_coinbase_l2_book(), test_coinbase_feed_reuses_http_session_for_keepalive()

### Community 40 - "server.py"
Cohesion: 0.25
Nodes (5): ClosePositionRequest, ManualOrderRequest, ModeSwitchRequest, NewsInjectionRequest, ResyncRequest

### Community 41 - "test_etoro_crypto_24_7.py"
Cohesion: 0.13
Nodes (6): _resolve_instrument_id, redact_secrets(), is_crypto_symbol(), _resolve_instrument_id(), 9. Repository & Runtime API-Key Security Hardening (2026-12-06), test_etoro_identifies_crypto_symbols_as_24_7_and_equities_as_market_hours()

### Community 44 - "Integration Points"
Cohesion: 0.17
Nodes (11): 10. 5-Year Crypto Day-Trader Design Audit & V2 Engine Upgrades (2026-12-16), 4. Coinbase Day-Trader Review, World Event News & Outside Influences (2026-11-29), Completed (End-to-End Core), CrokBotTrading Progress, eToro Broker Implementation Fixed, eToro Credentials Required, Integration Points, Jev Integration (+3 more)

### Community 45 - "ExternalContextProvider"
Cohesion: 0.18
Nodes (8): ExternalContextProvider, test_dashboard_renders_auto_breaking_news_list_without_manual_input_box(), test_external_context_provider_auto_ingests_rss_and_fires_on_update(), test_dashboard_context_and_news_injection_endpoint(), _breakout_candles(), test_dashboard_clear_news_and_summary_risk_fields(), test_default_desk_disables_legacy_mm_and_house_churn_and_runs_trend_brackets(), test_live_runner_config_and_api_expose_24_7_crypto_schedule()

### Community 46 - "EToroBroker"
Cohesion: 0.16
Nodes (8): cmd_etoro_ping, cmd_etoro_ping(), EToroBroker, test_etoro_broker_balance_computes_available_cash_from_credit_minus_pending_orders(), test_etoro_broker_positions_map_instrument_ids_back_to_active_symbols(), _mock_resp(), test_etoro_broker_resolves_unknown_instrument_ids_to_real_tickers_via_api(), fake_get()

### Community 47 - "factory.py"
Cohesion: 0.32
Nodes (3): build_broker(), _resolve_etoro_credentials(), 6. Top-Bar Live / Paper Mode Switch & Safe Broker Hot-Swap (2026-11-29)

### Community 48 - "cli.py"
Cohesion: 0.07
Nodes (20): cmd_jev_ping, main, get_client, aggregate_trend_candles(), BacktestReport, cmd_backtest(), cmd_jev_ping(), main() (+12 more)

### Community 49 - "test_p1_persistence_metrics_news.py"
Cohesion: 0.22
Nodes (4): classify_news_headlines(), 8. 44-Hour Telemetry Audit Improvements: Live Fill Sync, Persistence, Security & Trailing Stops (2026-12-01), test_classify_news_headlines_detects_critical_world_and_macro_events(), test_news_classifier_uses_word_boundaries_avoiding_false_positives()

### Community 50 - ".__init__"
Cohesion: 0.38
Nodes (4): next_cap, stage_multiplier, next_cap(), stage_multiplier()

### Community 52 - "OrderBook"
Cohesion: 0.22
Nodes (13): _demo_book, _bg_loop, _demo_book(), BookLevel, OrderBook, book, test_compute_state, book() (+5 more)

### Community 55 - "test_no_secrets_in_repo.py"
Cohesion: 0.24
Nodes (5): _compile_word_regex(), _normalize_headline(), test_config_repr_and_str_never_expose_api_keys_or_secrets(), test_env_example_and_render_yaml_have_no_populated_secret_values(), test_no_api_keys_or_secret_files_tracked_in_git()

### Community 57 - "build_live_runner_config"
Cohesion: 0.31
Nodes (5): build_live_runner_config(), test_build_live_runner_config_defaults_to_paper_eur_300(), test_build_live_runner_config_live_mode_defaults_trust_stage_to_small(), test_build_live_runner_config_rejects_invalid_trust_stage_safely(), test_build_live_runner_config_respects_explicit_trust_stage_symbols_and_risk_caps()

### Community 58 - "candles.py"
Cohesion: 0.29
Nodes (3): closed_only(), parse_candles(), test_parse_candles_sorts_oldest_first_and_filters_unclosed()

### Community 61 - "_create_cloud_app"
Cohesion: 0.50
Nodes (3): _create_cloud_app(), _bg_loop(), _lifespan()

## Knowledge Gaps
- **13 isolated node(s):** `crokbot-trading`, `get_dashboard`, `export_trades`, `get_market`, `step` (+8 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 349 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **21 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Config` connect `Config` to `PositionManager`, `orchestrator.py`, `Config`, `test_daytrader_v2_upgrades.py`, `TradeStore`, `pytest`, `broker.py`, `.close`, `crokbot_live_run.py`, `server.py`, `test_etoro_crypto_24_7.py`, `ExternalContextProvider`, `factory.py`, `cli.py`, `test_p1_persistence_metrics_news.py`, `config.py`, `OrderBook`, `.save_state`, `test_no_secrets_in_repo.py`, `build_live_runner_config`, `_create_cloud_app`?**
  _High betweenness centrality (0.104) - this node is a cross-community bridge._
- **Are the 36 inferred relationships involving `Config` (e.g. with `_create_cloud_app` and `Bot`) actually correct?**
  _`Config` has 36 INFERRED edges - model-reasoned connections that need verification._
- **What connects `crokbot-trading`, `get_dashboard`, `export_trades` to the rest of the system?**
  _13 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `indicators.py` be split into smaller, more focused modules?**
  _Cohesion score 0.10317460317460317 - nodes in this community are weakly interconnected._
- **Why does `PaperBroker` connect `Config` to `PositionManager`, `orchestrator.py`, `test_daytrader_v2_upgrades.py`, `test_etoro_crypto_24_7.py`, `TradeStore`, `Config`, `Integration Points`, `Review Focus`, `ExternalContextProvider`, `factory.py`, `cli.py`, `broker.py`, `test_p1_persistence_metrics_news.py`, `services`, `OrderBook`, `.close`, `.save_state`, `test_no_secrets_in_repo.py`?**
  _High betweenness centrality (0.084) - this node is a cross-community bridge._
- **Are the 14 inferred relationships involving `Order` (e.g. with `CoinbaseAdvancedBroker` and `.open_orders()`) actually correct?**
  _`Order` has 14 INFERRED edges - model-reasoned connections that need verification._
- **Should `create_app` be split into smaller, more focused modules?**
  _Cohesion score 0.11956521739130435 - nodes in this community are weakly interconnected._