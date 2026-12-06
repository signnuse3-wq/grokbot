"""Broker factory for switching safely between Paper and Live execution."""
from __future__ import annotations

import os
from typing import Optional, Tuple

from ..config import Config
from .broker import Broker
from .coinbase_broker import CoinbaseAdvancedBroker
from .etoro import EToroBroker
from .paper import PaperBroker


def build_broker(cfg: Config, mode_override: Optional[str] = None) -> Tuple[Broker, str]:
    """Instantiate the broker matching ``mode`` ('paper' | 'live') and validate credentials."""
    mode = (mode_override or cfg.execution_mode or "paper").strip().lower()
    if mode not in ("paper", "live"):
        raise ValueError(f"Invalid execution mode '{mode}'; expected 'paper' or 'live'")

    if mode == "paper":
        return PaperBroker.from_config(cfg, initial_balance=cfg.initial_balance), "paper"

    # Determine target live venue
    venue = cfg.broker.strip().lower()
    if venue not in ("coinbase", "etoro"):
        if cfg.coinbase_api_key:
            venue = "coinbase"
        elif cfg.etoro_app_key or os.environ.get("ETORO_API_KEY"):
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

    etoro_key = cfg.etoro_app_key or os.environ.get("ETORO_API_KEY", "")
    etoro_user = cfg.etoro_username or os.environ.get("ETORO_USER_KEY", "")
    if not etoro_key.strip() or not etoro_user.strip():
        raise ValueError(
            "Missing eToro API credentials: set ETORO_APP_KEY and ETORO_USERNAME before switching to LIVE."
        )
    return EToroBroker(api_key=etoro_key, user_key=etoro_user), "etoro"
