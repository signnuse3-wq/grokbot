"""Broker factory for switching safely between Paper, eToro Demo, and Live execution."""
from __future__ import annotations

import os
from typing import Optional, Tuple

from ..config import Config
from .broker import Broker
from .coinbase_broker import CoinbaseAdvancedBroker
from .etoro import EToroBroker
from .paper import PaperBroker


def _resolve_etoro_credentials(cfg: Config) -> Tuple[str, str]:
    api_key = (cfg.etoro_app_key or os.environ.get("ETORO_API_KEY", "")).strip()
    user_key = (cfg.etoro_username or os.environ.get("ETORO_USER_KEY", "")).strip()
    return api_key, user_key


def build_broker(
    cfg: Config,
    mode_override: Optional[str] = None,
    broker_override: Optional[str] = None,
    etoro_env_override: Optional[str] = None,
) -> Tuple[Broker, str]:
    """Instantiate the broker matching ``mode`` ('paper' | 'demo' | 'live') and validate credentials."""
    mode = (mode_override or cfg.execution_mode or "paper").strip().lower()
    if mode not in ("paper", "demo", "live"):
        raise ValueError(f"Invalid execution mode '{mode}'; expected 'paper', 'demo', or 'live'")

    if mode == "paper":
        return PaperBroker.from_config(cfg, initial_balance=cfg.initial_balance), "paper"

    known_symbols = tuple(s for s in (cfg.primary_symbol, cfg.secondary_symbol) if s)
    etoro_key, etoro_user = _resolve_etoro_credentials(cfg)

    # eToro Demo account mode — real API against eToro's demo environment
    if mode == "demo":
        if not etoro_key or not etoro_user:
            raise ValueError(
                "Missing eToro API credentials: set ETORO_API_KEY and ETORO_USER_KEY "
                "(or ETORO_APP_KEY / ETORO_USERNAME) before switching to DEMO."
            )
        return (
            EToroBroker(
                api_key=etoro_key,
                user_key=etoro_user,
                env="demo",
                known_symbols=known_symbols,
            ),
            "etoro",
        )

    # Live real-money venue selection
    venue = (broker_override or cfg.broker or "").strip().lower()
    if venue not in ("coinbase", "etoro"):
        if cfg.coinbase_api_key.strip():
            venue = "coinbase"
        elif etoro_key:
            venue = "etoro"
        else:
            venue = "coinbase"

    if venue == "coinbase":
        if not cfg.coinbase_api_key.strip() or not cfg.coinbase_api_secret.strip():
            raise ValueError(
                "Missing Coinbase API credentials: set COINBASE_API_KEY and COINBASE_API_SECRET before switching to LIVE."
            )
        return (
            CoinbaseAdvancedBroker(
                api_key=cfg.coinbase_api_key,
                api_secret=cfg.coinbase_api_secret,
                quote_currency=cfg.quote_currency,
            ),
            "coinbase",
        )

    if not etoro_key or not etoro_user:
        raise ValueError(
            "Missing eToro API credentials: set ETORO_API_KEY and ETORO_USER_KEY "
            "(or ETORO_APP_KEY / ETORO_USERNAME) before switching to LIVE."
        )
    target_env = (etoro_env_override or "real").strip().lower()
    return (
        EToroBroker(
            api_key=etoro_key,
            user_key=etoro_user,
            env=target_env,
            known_symbols=known_symbols,
        ),
        "etoro",
    )
