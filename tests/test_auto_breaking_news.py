from datetime import datetime, timezone
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.paper import PaperBroker
from crokbot.market.external_context import ExternalContextProvider, parse_rss_feed


SAMPLE_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Breaking Crypto &amp; Macro Wire</title>
    <item>
      <title>Spot Bitcoin ETF inflow surges to record $950M - CoinDesk</title>
      <pubDate>Sun, 29 Nov 2026 20:35:00 GMT</pubDate>
    </item>
    <item>
      <title>Federal Reserve signals steady rates ahead of December FOMC</title>
      <pubDate>Sun, 29 Nov 2026 20:20:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""


def test_parse_rss_feed_extracts_titles_and_rfc2822_timestamps():
    fallback_ts = datetime(2026, 11, 29, 20, 40, tzinfo=timezone.utc).timestamp()
    items = parse_rss_feed(SAMPLE_RSS, default_ts=fallback_ts)
    assert len(items) == 2
    assert "Spot Bitcoin ETF inflow surges" in items[0].title
    expected_ts = datetime(2026, 11, 29, 20, 35, tzinfo=timezone.utc).timestamp()
    assert items[0].published_ts == expected_ts


def test_external_context_provider_auto_ingests_rss_and_fires_on_update():
    mock_session = MagicMock()
    rss_resp = MagicMock()
    rss_resp.status_code = 200
    rss_resp.content = SAMPLE_RSS

    funding_resp = MagicMock()
    funding_resp.status_code = 200
    funding_resp.json.return_value = {"data": [{"fundingRate": "0.0001"}]}

    def side_effect(url, **kwargs):
        if "okx.com" in url:
            return funding_resp
        return rss_resp

    mock_session.get.side_effect = side_effect

    updates = []
    prov = ExternalContextProvider(
        enable_network=True,
        ttl_seconds=60.0,
        session=mock_session,
        on_update=lambda ctx: updates.append(ctx),
    )
    now_dt = datetime(2026, 11, 29, 20, 45, tzinfo=timezone.utc)
    ctx = prov.get_context(now=now_dt)

    assert len(ctx.news_headlines) >= 2
    assert ctx.news_impact in ("medium", "high")
    assert any("ETF inflow" in h for h in ctx.news_headlines)
    assert len(updates) == 1


def test_dashboard_renders_auto_breaking_news_list_without_manual_input_box():
    cfg = Config()
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    prov = ExternalContextProvider(enable_network=False)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore(), context_provider=prov)
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    html = client.get("/").text
    assert 'id="auto-news-list"' in html
    assert 'id="news-inject-text"' not in html
    desk.close()
