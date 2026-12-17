"""TDD tests for crokbot_live_run.py environment & trust-stage configuration."""
from __future__ import annotations

import crokbot_live_run


def test_build_live_runner_config_defaults_to_paper_eur_300():
    cfg = crokbot_live_run.build_live_runner_config({})
    assert cfg.execution_mode == "paper"
    assert cfg.broker == "paper"
    assert cfg.trust_stage == "paper"
    assert cfg.quote_currency == "EUR"
    assert cfg.primary_symbol == "BTC-EUR"
    assert cfg.secondary_symbol == "ETH-EUR"
    assert cfg.initial_balance == 300.0
    assert cfg.max_position_notional == 300.0
    assert cfg.max_order_notional == 300.0


def test_build_live_runner_config_live_mode_defaults_trust_stage_to_small():
    """Booting into live mode with unset or paper TRUST_STAGE must drop to 'small' (0.25x)."""
    cfg_unset = crokbot_live_run.build_live_runner_config(
        {"EXECUTION_MODE": "live", "BROKER": "coinbase"}
    )
    assert cfg_unset.execution_mode == "live"
    assert cfg_unset.broker == "coinbase"
    assert cfg_unset.trust_stage == "small"

    cfg_paper_stage = crokbot_live_run.build_live_runner_config(
        {"EXECUTION_MODE": "live", "BROKER": "coinbase", "TRUST_STAGE": "paper"}
    )
    assert cfg_paper_stage.trust_stage == "small"


def test_build_live_runner_config_respects_explicit_trust_stage_symbols_and_risk_caps():
    cfg = crokbot_live_run.build_live_runner_config(
        {
            "EXECUTION_MODE": "live",
            "BROKER": "coinbase",
            "TRUST_STAGE": "scale",
            "QUOTE_CURRENCY": "USD",
            "PRIMARY_SYMBOL": "BTC-USD",
            "SECONDARY_SYMBOL": "ETH-USD",
            "INITIAL_BALANCE": "1000.0",
            "MAX_POSITION_NOTIONAL": "500.0",
            "MAX_ORDER_NOTIONAL": "250.0",
        }
    )
    assert cfg.execution_mode == "live"
    assert cfg.broker == "coinbase"
    assert cfg.trust_stage == "scale"
    assert cfg.quote_currency == "USD"
    assert cfg.primary_symbol == "BTC-USD"
    assert cfg.secondary_symbol == "ETH-USD"
    assert cfg.initial_balance == 1000.0
    assert cfg.max_position_notional == 500.0
    assert cfg.max_order_notional == 250.0


def test_build_live_runner_config_rejects_invalid_trust_stage_safely():
    cfg_live = crokbot_live_run.build_live_runner_config(
        {"EXECUTION_MODE": "live", "TRUST_STAGE": "bogus"}
    )
    assert cfg_live.trust_stage == "small"

    cfg_paper = crokbot_live_run.build_live_runner_config(
        {"EXECUTION_MODE": "paper", "TRUST_STAGE": "bogus"}
    )
    assert cfg_paper.trust_stage == "paper"
