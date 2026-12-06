from unittest.mock import MagicMock

import pytest

from crokbot.execution.broker import Order
from crokbot.execution.coinbase_broker import CoinbaseAdvancedBroker


def test_coinbase_broker_places_post_only_limit_and_idempotent_client_order_id():
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "success": True,
        "success_response": {"order_id": "cb-ord-123", "product_id": "BTC-EUR"},
    }
    session.post.return_value = resp

    broker = CoinbaseAdvancedBroker(
        api_key="organizations/org1/apiKeys/key1",
        api_secret="",
        quote_currency="EUR",
        session=session,
        token_provider=lambda method, path: "mock-jwt-token",
    )
    order = Order(symbol="BTCUSDT", side="buy", qty=0.005, price=55_000.0, order_type="limit", post_only=True)
    placed = broker.place(order)

    assert placed.order_id == "cb-ord-123"
    assert placed.status == "new"
    call_args = session.post.call_args
    sent_json = call_args.kwargs["json"]
    assert sent_json["product_id"] == "BTC-EUR"
    assert sent_json["side"] == "BUY"
    assert sent_json["client_order_id"]
    lim_cfg = sent_json["order_configuration"]["limit_limit_gtc"]
    assert lim_cfg["post_only"] is True
    assert lim_cfg["base_size"] == "0.005"
    assert lim_cfg["limit_price"] == "55000.0"


def test_coinbase_broker_never_retries_post_on_timeout_at_most_once():
    import requests

    session = MagicMock()
    session.post.side_effect = requests.Timeout("gateway timeout")

    broker = CoinbaseAdvancedBroker(
        api_key="organizations/org1/apiKeys/key1",
        api_secret="",
        quote_currency="EUR",
        session=session,
        token_provider=lambda method, path: "mock-jwt-token",
    )
    order = Order(symbol="BTC-EUR", side="sell", qty=0.005, price=0.0, order_type="market")
    placed = broker.place(order)

    # At-most-once: never auto-retries order submission on timeout
    assert session.post.call_count == 1
    assert placed.status == "rejected"
    assert "timeout" in placed.reason.lower()
