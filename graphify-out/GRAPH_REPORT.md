# Graph Report - grokbot  (2026-12-16)

## Corpus Check
- 73 files · ~43,581 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 4 file(s) not represented in the graph (top: (none) 3, .example 1)

## Summary
- 931 nodes · 2767 edges · 54 communities (36 shown, 18 thin omitted)
- Extraction: 83% EXTRACTED · 17% INFERRED · 0% AMBIGUOUS · INFERRED: 461 edges (avg confidence: 0.75)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `75d6f386`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- OrderBook
- Config
- create_app
- .get_context
- Config
- test_parser.py
- orchestrator.py
- PaperBroker
- target_url
- .tick
- ComputedState
- eToro API Conventions
- Review Focus
- test_coinbase_external_context.py
- services
- external_context.py
- test_desk.py
- CoinbaseAdvancedBroker
- steps
- eToro Account Snapshot
- .close
- Building an eToro API Client
- eToro ID Resolution
- crokbot-trading
- fear_greed.py
- CoinbaseFeed
- create_app
- macro_calendar.py
- server.py
- broker.py
- Integration Points
- ExternalContextProvider
- EToroBroker
- main
- cli.py
- test_p1_persistence_metrics_news.py
- .__init__
- CoinbaseCandleFeed
- test_desk_wiring_and_dashboard.py

## God Nodes (most connected - your core abstractions)
1. `Config` - 127 edges
2. `Order` - 84 edges
3. `PaperBroker` - 80 edges
4. `RiskEngine` - 58 edges
5. `Desk` - 56 edges
6. `create_app()` - 45 edges
7. `ComputedState` - 44 edges
8. `TradeStore` - 40 edges
9. `OrderBook` - 40 edges
10. `Candle` - 35 edges

## Surprising Connections (you probably didn't know these)
- `Task 2: Desk Instrumentation & Live Event Streaming` --references--> `Desk`  [INFERRED]
  docs/superpowers/plans/2026-10-28-trading-dashboard.md → crokbot/desk/orchestrator.py
- `Completed (End-to-End Core)` --references--> `PaperBroker`  [INFERRED]
  PROGRESS.md → crokbot/execution/paper.py
- `9. Repository & Runtime API-Key Security Hardening (2026-12-06)` --references--> `Config`  [INFERRED]
  PROGRESS.md → crokbot/config.py
- `9. Repository & Runtime API-Key Security Hardening (2026-12-06)` --references--> `_require_auth()`  [INFERRED]
  PROGRESS.md → crokbot/dashboard/server.py
- `Pro Day-Trader Full Trading Dashboard Implementation Plan` --references--> `Desk`  [INFERRED]
  docs/superpowers/plans/2026-10-28-trading-dashboard.md → crokbot/desk/orchestrator.py

## Import Cycles
- None detected.

## Communities (54 total, 18 thin omitted)

### Community 0 - "OrderBook"
Cohesion: 0.06
Nodes (44): _demo_book, _bg_loop, _returns, compute_state, mid_price, order_imbalance, price_change_bps, realized_vol (+36 more)

### Community 1 - "Config"
Cohesion: 0.20
Nodes (23): _gated, house_policy, market_maker_policy, Config, JevAnswers, _state, test_directional_flat_without_edge, test_directional_goes_long_on_confident_edge (+15 more)

### Community 2 - "create_app"
Cohesion: 0.13
Nodes (9): as_dict(), create_app(), _calc_equity(), emergency_kill(), get_summary(), inject_world_news(), _require_auth(), set_mode() (+1 more)

### Community 3 - ".get_context"
Cohesion: 0.18
Nodes (3): classify_perp_funding(), current_session_window(), ExternalContext

### Community 4 - "Config"
Cohesion: 0.06
Nodes (42): gate_and_place, Broker, Order, gate_and_place(), RiskDecision, RiskEngine, _to_utc_dt(), BracketPosition (+34 more)

### Community 5 - "test_parser.py"
Cohesion: 0.11
Nodes (30): _flatten, answers_to_dict, as_bool, as_float, as_int, extract_line, extract_lines, parse_answers (+22 more)

### Community 6 - "orchestrator.py"
Cohesion: 0.07
Nodes (37): aggregate_trend_candles(), BacktestReport, run_backtest(), Candle, closed_only(), parse_candles(), compute_pair_signal(), atr() (+29 more)

### Community 8 - "PaperBroker"
Cohesion: 0.11
Nodes (19): cmd_demo, _new_id, cmd_demo(), _d(), PaperBroker, main, handle_signal, start_server (+11 more)

### Community 9 - "target_url"
Cohesion: 0.07
Nodes (29): concurrency, cancel-in-progress, group, DEFAULT_URL, INPUT_URL, SECRET_URL, SINGLE_PING, single_ping (+21 more)

### Community 11 - "ComputedState"
Cohesion: 0.12
Nodes (18): place_manual_order, step, step, step, step, _render_state, directional_prompt, house_prompt (+10 more)

### Community 12 - "eToro API Conventions"
Cohesion: 0.11
Nodes (18): Authentication: Bearer OR API key, never both, Closing positions, Comma-separated list query params must use a literal `,`, Demo vs. real environments, Determining a user-key's environment (probing), eToro API Conventions, Field-name casing varies by endpoint, Leverage (+10 more)

### Community 13 - "Review Focus"
Cohesion: 0.17
Nodes (9): PerformanceMetrics, Global Constraints, Pro Day-Trader Full Trading Dashboard Implementation Plan, Review Focus, Task 1: Trade Data Model, PnL Engine & Event Store, Task 2: Desk Instrumentation & Live Event Streaming, Task 3: FastAPI Backend Server & WebSocket Broadcaster, Task 4: Professional Day-Trader Frontend Terminal (+1 more)

### Community 14 - "test_coinbase_external_context.py"
Cohesion: 0.15
Nodes (17): parse_coinbase_book(), sentiment_adjusted_policy(), _base_qty(), directional_policy(), _eth_btc_falling_sharply(), _eth_btc_rising_sharply(), _gated(), house_policy() (+9 more)

### Community 15 - "services"
Cohesion: 0.11
Nodes (16): Architecture (5 Strictly Separated Layers), Cloud Deployment (Render), GrokBot Trading Desk (`crokbot`), Quick Start, key, sync, value, services (+8 more)

### Community 16 - "external_context.py"
Cohesion: 0.17
Nodes (9): classify_dated_news(), _compile_word_regex(), _decay_impact(), NewsItem, _normalize_headline(), parse_rss_feed(), 7. Automatic Multi-Source Breaking-News Ingestion (2026-11-29), test_parse_rss_feed_extracts_titles_and_rfc2822_timestamps() (+1 more)

### Community 17 - "test_desk.py"
Cohesion: 0.19
Nodes (14): build_desk, build_desk(), FakeJev, DirectionalBot, HouseBot, MarketMakerBot, _default_bots(), _desk (+6 more)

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
Cohesion: 0.28
Nodes (13): _create_cloud_app, _lifespan, TradeStore, Desk, test_dashboard_renders_auto_breaking_news_list_without_manual_input_box(), test_dashboard_clear_news_and_summary_risk_fields(), test_dashboard_html_renders_top_bar_paper_and_live_buttons_with_red_active_highlight(), test_mode_switch_rejects_live_when_credentials_missing_and_stays_in_paper() (+5 more)

### Community 22 - "Building an eToro API Client"
Cohesion: 0.22
Nodes (8): Building an eToro API Client, Sanity checks before merging, Step 1 — Two distinct clients (Public API + SSO/STS), Step 2 — Discriminated-union credentials, Step 3 — Retry strategy by HTTP error class, Step 4 — Typed error class hierarchy, Step 5 — 401-then-refresh-once, When to use

### Community 23 - "eToro ID Resolution"
Cohesion: 0.22
Nodes (8): 1. IDs are stable — persist a mapping for known assets/users, 2. Live-resolve only for unknowns, 3. The signed-in user is special, 4. Enrich instruments with metadata after ID resolution, 5. Never guess an ID, eToro ID Resolution, Instruments (symbol → instrumentID), Users (CID ↔ username, for mirror-display)

### Community 35 - "fear_greed.py"
Cohesion: 0.14
Nodes (5): classify_sentiment(), FearGreedState, generate_sentiment_alert(), get_fear_greed_index(), mock_fear_greed_source()

### Community 36 - "CoinbaseFeed"
Cohesion: 0.33
Nodes (3): CoinbaseFeed, 10. 5-Year Crypto Day-Trader Design Audit & V2 Engine Upgrades (2026-12-16), test_coinbase_feed_reuses_http_session_for_keepalive()

### Community 37 - "create_app"
Cohesion: 0.12
Nodes (17): as_dict, create_app, _calc_equity, emergency_kill, export_trades, get_dashboard, get_health, get_market (+9 more)

### Community 38 - "macro_calendar.py"
Cohesion: 0.23
Nodes (7): _et_to_utc(), in_macro_blackout(), _is_us_dst(), _nth_weekday_of_month(), scheduled_events_near(), _to_utc(), test_macro_calendar_detects_2026_fomc_and_nfp_blackout_windows()

### Community 40 - "server.py"
Cohesion: 0.09
Nodes (7): _env_bool, ManualOrderRequest, ModeSwitchRequest, NewsInjectionRequest, test_config_repr_and_str_never_expose_api_keys_or_secrets(), test_env_example_and_render_yaml_have_no_populated_secret_values(), test_no_api_keys_or_secret_files_tracked_in_git()

### Community 41 - "broker.py"
Cohesion: 0.14
Nodes (6): _resolve_instrument_id, Fill, redact_secrets(), Side, build_cdp_jwt(), _resolve_instrument_id()

### Community 44 - "Integration Points"
Cohesion: 0.17
Nodes (11): 4. Coinbase Day-Trader Review, World Event News & Outside Influences (2026-11-29), 9. Repository & Runtime API-Key Security Hardening (2026-12-06), Completed (End-to-End Core), CrokBotTrading Progress, eToro Broker Implementation Fixed, eToro Credentials Required, Integration Points, Jev Integration (+3 more)

### Community 45 - "ExternalContextProvider"
Cohesion: 0.25
Nodes (4): ExternalContextProvider, test_external_context_provider_auto_ingests_rss_and_fires_on_update(), test_dashboard_context_and_news_injection_endpoint(), test_external_context_provider_manual_news_injection()

### Community 46 - "EToroBroker"
Cohesion: 0.28
Nodes (4): cmd_etoro_ping, cmd_etoro_ping(), EToroBroker, test_etoro_broker_balance_computes_available_cash_from_credit_minus_pending_orders()

### Community 47 - "main"
Cohesion: 0.29
Nodes (3): build_broker(), main(), 6. Top-Bar Live / Paper Mode Switch & Safe Broker Hot-Swap (2026-11-29)

### Community 48 - "cli.py"
Cohesion: 0.14
Nodes (12): cmd_jev_ping, main, get_client, cmd_backtest(), cmd_jev_ping(), main(), _synthetic_walk_candles(), get_client() (+4 more)

### Community 49 - "test_p1_persistence_metrics_news.py"
Cohesion: 0.40
Nodes (3): classify_news_headlines(), test_classify_news_headlines_detects_critical_world_and_macro_events(), test_news_classifier_uses_word_boundaries_avoiding_false_positives()

### Community 50 - ".__init__"
Cohesion: 0.21
Nodes (6): next_cap, stage_multiplier, next_cap(), stage_multiplier(), Inventory, Position

### Community 52 - "test_desk_wiring_and_dashboard.py"
Cohesion: 0.83
Nodes (3): _book(), _breakout_candles(), test_default_desk_disables_legacy_mm_and_house_churn_and_runs_trend_brackets()

## Knowledge Gaps
- **13 isolated node(s):** `crokbot-trading`, `get_dashboard`, `export_trades`, `get_market`, `step` (+8 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 324 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **18 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Config` connect `Config` to `OrderBook`, `Config`, `orchestrator.py`, `crokbot_live_run.py`, `server.py`, `broker.py`, `ComputedState`, `Integration Points`, `ExternalContextProvider`, `test_coinbase_external_context.py`, `main`, `cli.py`, `test_desk.py`, `.__init__`, `test_p1_persistence_metrics_news.py`, `test_desk_wiring_and_dashboard.py`, `.close`?**
  _High betweenness centrality (0.124) - this node is a cross-community bridge._
- **Are the 34 inferred relationships involving `Config` (e.g. with `_create_cloud_app` and `Bot`) actually correct?**
  _`Config` has 34 INFERRED edges - model-reasoned connections that need verification._
- **What connects `crokbot-trading`, `get_dashboard`, `export_trades` to the rest of the system?**
  _13 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `OrderBook` be split into smaller, more focused modules?**
  _Cohesion score 0.06233538191395961 - nodes in this community are weakly interconnected._
- **Why does `PaperBroker` connect `PaperBroker` to `OrderBook`, `Config`, `orchestrator.py`, `server.py`, `broker.py`, `Integration Points`, `Review Focus`, `test_coinbase_external_context.py`, `main`, `cli.py`, `services`, `test_desk.py`, `ExternalContextProvider`, `test_desk_wiring_and_dashboard.py`, `.close`, `test_p1_persistence_metrics_news.py`?**
  _High betweenness centrality (0.089) - this node is a cross-community bridge._
- **Are the 16 inferred relationships involving `Order` (e.g. with `CoinbaseAdvancedBroker` and `.open_orders()`) actually correct?**
  _`Order` has 16 INFERRED edges - model-reasoned connections that need verification._
- **Should `create_app` be split into smaller, more focused modules?**
  _Cohesion score 0.13157894736842105 - nodes in this community are weakly interconnected._