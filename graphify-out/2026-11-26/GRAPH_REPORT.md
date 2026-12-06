# Graph Report - grokbot  (2026-11-12)

## Corpus Check
- Corpus is ~21,325 words - fits in a single context window. You may not need a graph.

## Summary
- 395 nodes · 1176 edges · 21 communities (8 shown, 13 thin omitted)
- Extraction: 86% EXTRACTED · 14% INFERRED · 0% AMBIGUOUS · INFERRED: 162 edges (avg confidence: 0.89)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- Desk & Sizing Configuration
- Dashboard Server & WebSocket API
- Trading Bots & Jev Policy
- Broker Execution & Order Models
- Desk Orchestrator & Trust Ladder
- CLI Commands & Live Runners
- eToro Exchange Broker Integration
- Jev Battery Parsing & Types
- Real-time WebSocket Connection Manager
- eToro Account Snapshot Docs
- eToro Instrument ID Resolution Docs
- Package Metadata
- Project Milestones & Progress

## God Nodes (most connected - your core abstractions)
1. `Config` - 56 edges
2. `Order` - 44 edges
3. `PaperBroker` - 40 edges
4. `Desk` - 38 edges
5. `ComputedState` - 38 edges
6. `compute_state()` - 34 edges
7. `TradeStore` - 32 edges
8. `create_app()` - 31 edges
9. `OrderBook` - 27 edges
10. `RiskEngine` - 25 edges

## Surprising Connections (you probably didn't know these)
- `eToro Public API Conventions` --references--> `EToroBroker`  [INFERRED]
  docs/etoro/api-conventions.md → crokbot/execution/etoro.py
- `ETH/BTC Cross-Pair Filter Signal Display` --conceptually_related_to--> `compute_pair_signal()`  [INFERRED]
  dashboard.html → crokbot/math/indicators.py
- `GrokBot Day-Trader Terminal UI` --references--> `create_app()`  [EXTRACTED]
  dashboard.html → crokbot/dashboard/server.py
- `Trading Dashboard Architecture Plan` --references--> `create_app()`  [EXTRACTED]
  docs/superpowers/plans/2026-10-28-trading-dashboard.md → crokbot/dashboard/server.py
- `Pro Day-Trader Dashboard Milestone` --references--> `TradeStore`  [EXTRACTED]
  PROGRESS.md → crokbot/dashboard/store.py

## Import Cycles
- None detected.

## Communities (21 total, 13 thin omitted)

### Community 0 - "Desk & Sizing Configuration"
Cohesion: 0.09
Nodes (29): Config, place_manual_order(), Intent, directional_prompt(), house_prompt(), market_maker_prompt(), _render_state(), _base_qty() (+21 more)

### Community 1 - "Dashboard Server & WebSocket API"
Cohesion: 0.06
Nodes (19): as_dict(), create_app(), _calc_equity(), get_summary(), on_trade_recorded(), websocket_stream(), ManualOrderRequest, PerformanceMetrics (+11 more)

### Community 2 - "Trading Bots & Jev Policy"
Cohesion: 0.10
Nodes (20): build_desk(), Bot, DirectionalBot, HouseBot, MarketMakerBot, Desk, Broker, BookLevel (+12 more)

### Community 3 - "Broker Execution & Order Models"
Cohesion: 0.13
Nodes (21): cmd_demo(), Order, _new_id(), PaperBroker, gate_and_place(), RiskEngine, test_paper_broker_fill_tracking_and_pnl(), test_paper_broker_multi_symbol_prices_and_risk_equity() (+13 more)

### Community 4 - "Desk Orchestrator & Trust Ladder"
Cohesion: 0.07
Nodes (16): next_cap(), stage_multiplier(), Fill, Side, compute_pair_ratio(), compute_pair_signal(), realized_vol(), realized_vol_from_log() (+8 more)

### Community 5 - "CLI Commands & Live Runners"
Cohesion: 0.09
Nodes (19): cmd_dashboard(), run_loop(), cmd_etoro_ping(), cmd_jev_ping(), _demo_book(), FakeJev, main(), compute_state() (+11 more)

### Community 6 - "eToro Exchange Broker Integration"
Cohesion: 0.08
Nodes (6): EToroBroker, get_client(), _heuristic_answer(), JevClient, eToro Public API Conventions, eToro API Client Architecture

### Community 7 - "Jev Battery Parsing & Types"
Cohesion: 0.17
Nodes (15): answers_to_dict(), as_bool(), as_float(), as_int(), extract_line(), extract_lines(), _flatten(), parse_answers() (+7 more)

## Knowledge Gaps
- **10 isolated node(s):** `crokbot-trading`, `CrokBot Project Progress`, `Pro Day-Trader Dashboard Milestone`, `GrokBot Day-Trader Terminal UI`, `ETH/BTC Cross-Pair Filter Signal Display` (+5 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 140 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **13 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Config` connect `Desk & Sizing Configuration` to `Dashboard Server & WebSocket API`, `Trading Bots & Jev Policy`, `Broker Execution & Order Models`, `Desk Orchestrator & Trust Ladder`, `eToro Exchange Broker Integration`?**
  _High betweenness centrality (0.105) - this node is a cross-community bridge._
- **Are the 10 inferred relationships involving `Config` (e.g. with `Bot` and `Desk`) actually correct?**
  _`Config` has 10 INFERRED edges - model-reasoned connections that need verification._
- **What connects `crokbot-trading`, `CrokBot Project Progress`, `Pro Day-Trader Dashboard Milestone` to the rest of the system?**
  _10 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Desk & Sizing Configuration` be split into smaller, more focused modules?**
  _Cohesion score 0.09325396825396826 - nodes in this community are weakly interconnected._
- **Why does `create_app()` connect `Dashboard Server & WebSocket API` to `Desk & Sizing Configuration`, `Trading Bots & Jev Policy`, `Desk Orchestrator & Trust Ladder`, `CLI Commands & Live Runners`, `eToro Exchange Broker Integration`, `Real-time WebSocket Connection Manager`?**
  _High betweenness centrality (0.094) - this node is a cross-community bridge._
- **Are the 5 inferred relationships involving `Order` (e.g. with `Desk` and `EToroBroker`) actually correct?**
  _`Order` has 5 INFERRED edges - model-reasoned connections that need verification._
- **Should `Dashboard Server & WebSocket API` be split into smaller, more focused modules?**
  _Cohesion score 0.05888376856118792 - nodes in this community are weakly interconnected._