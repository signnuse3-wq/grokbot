# Graph Report - grokbot (Coin Day Trading Edition)

## Corpus Check
- 35 Python files (~15,000 words)
- Verdict: corpus is compact and well-structured for a crypto trading desk

## Summary
- 242 nodes · 629 edges · 14 communities
- Cohesion focused on core trading domain

## Core Architecture Map

### **Pipeline Flow (State → Jev → Policy → Risk → Execution)**
1. **State Computation**: `compute_state()` - calculates mid_price, spread, imbalance, realized vol
2. **Jev Client**: LLM-based decision battery with confidence gating
3. **Policy Composition**: MarketMakerBot, HouseBot, DirectionalBot
4. **Risk Engine**: Hardcoded max notional, price bands, daily loss limit
5. **Execution**: PaperBroker (simulator) ↔ EToroBroker (live) via common Broker protocol

## New Features Added

### **1. Multi-Asset Portfolio Management** (`risk/portfolio_risk.py`)
- Coin profiles for BTC, ETH, SOL, ADA, DOT with specialized parameters
- Exposure limits: Max 30% single coin, max 50% to top 10 coins
- Correlation checks: Detects BTC-ETH and altcoin correlations
- Dynamic risk adjustment: Tighter controls for volatile coins

### **2. Liquidity-Aware Order Sizing** (`execution/liquidity.py`)
- Slippage estimation using orderbook depth
- Dynamic position sizing based on liquidity + volatility
- Liquidity scores (0-1) for each coin pair

### **3. Fear & Greed Index Integration** (`market/fear_greed.py`)
- Sentiment classification for market timing
- Auto-adjust position multipliers based on market sentiment
- Alert generation for extreme market conditions

### **4. Real-Time Alert System** (`alerts/alerts.py`)
- Multi-channel alerts: Console, Discord, Telegram, Log
- Alert levels: INFO, WARNING, CRITICAL
- Specific alerts: Pump signals, whale transfers, correlation breaks

### **5. Enhanced eToro Broker** (`execution/etoro.py`)
- Verified API endpoints for crypto trading
- Rate limiting: 20 req/min with 3s spacing
- Instrument ID resolution with fallbacks

## God Nodes (Most Connected)
1. `Config` - 64 edges (central config for all components)
2. `Order` - 50 edges (trading primitives)
3. `PaperBroker` - 49 edges (execution hub)
4. `Desk` - 44 edges (orchestrator)
5. `compute_state()` - 40 edges (market state calculation)
6. `ComputedState` - 39 edges (state container)
7. `RiskEngine` - 28 edges (risk validation)
8. `JevClient` - 28 edges (LLM decision client)

## Import Cycles
- **None detected** - clean architecture with strict separation of layers

## Test Coverage
- 34 tests passing
- Coverage for indicators, paper broker, parser, policy, risk, desk integration

## Deployment Notes
- Uses Omniroute router at `localhost:20128` for Jev client
- Model: `openrouter/typesafe/jev-router`
- Confidence gate: responses < 0.6 treated as no-op
- Paper mode by default; set `EXECUTION_MODE=live` for eToro
