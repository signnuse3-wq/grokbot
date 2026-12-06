"""Automated secret-leak & API-key exposure guards across repository and runtime."""
import re
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import requests
from fastapi.testclient import TestClient

from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.broker import Order
from crokbot.execution.coinbase_broker import CoinbaseAdvancedBroker
from crokbot.execution.etoro import EToroBroker
from crokbot.execution.paper import PaperBroker

FORBIDDEN_FILENAMES = (
    ".env",
    ".env.local",
    ".env.production",
    ".env.live",
    "cdp_api_key.json",
)

SECRET_PATTERNS = (
    ("GitHub PAT", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{20,}\b")),
    ("GitHub Fine-Grained PAT", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("Private Key PEM", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("OpenAI / Router Secret Key", re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9]{20,}")),
    ("Masked/Partial sk- Key Prefix", re.compile(r"(?<![A-Za-z0-9_-])sk-[0-9a-fA-F]{3,}\.\.\.[0-9a-fA-F]{3,}")),
    ("Google API Key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Render API Key", re.compile(r"\brnd_[A-Za-z0-9]{20,}\b")),
    (
        "Coinbase CDP UUID API Key",
        re.compile(
            r"organizations/[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}/apiKeys/[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}"
        ),
    ),
    ("Hardcoded JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\b")),
    ("URL Basic-Auth Credentials", re.compile(r"https?://[^/\s:@]+:[^/\s:@]+@")),
)

SENSITIVE_ENV_KEYS = {
    "DASHBOARD_API_TOKEN",
    "COINBASE_API_KEY",
    "COINBASE_API_SECRET",
    "ETORO_APP_KEY",
    "ETORO_API_KEY",
    "ETORO_USER_KEY",
    "ETORO_USERNAME",
    "ETORO_PASSWORD",
    "ETORO_ACCOUNT_ID",
    "OMNIROUTE_API_KEY",
}


def test_no_api_keys_or_secret_files_tracked_in_git():
    repo_root = Path(__file__).resolve().parent.parent
    tracked = subprocess.check_output(
        ["git", "ls-files"], cwd=str(repo_root), text=True
    ).splitlines()

    leaked_files = [
        f for f in tracked
        if Path(f).name.lower() in FORBIDDEN_FILENAMES
        or Path(f).suffix.lower() in (".pem", ".key", ".p12", ".pfx")
    ]
    assert leaked_files == [], f"Forbidden credential file(s) tracked in git: {leaked_files}"

    findings = []
    for rel_path in tracked:
        full = repo_root / rel_path
        if not full.is_file():
            continue
        try:
            content = full.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(content):
                findings.append(f"{rel_path}: matched {label}")

    assert findings == [], f"Potential secret(s) detected in tracked files: {findings}"


def test_env_example_and_render_yaml_have_no_populated_secret_values():
    repo_root = Path(__file__).resolve().parent.parent
    env_example = (repo_root / ".env.example").read_text(encoding="utf-8")
    for raw_line in env_example.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue
        key, val = [p.strip() for p in line.split("=", 1)]
        if key in SENSITIVE_ENV_KEYS:
            assert val == "", f".env.example must keep {key} blank, got non-empty value"

    render_yaml = (repo_root / "render.yaml").read_text(encoding="utf-8")
    for secret_key in ("DASHBOARD_API_TOKEN", "OMNIROUTE_API_KEY", "COINBASE_API_KEY", "COINBASE_API_SECRET", "ETORO_API_KEY", "ETORO_USER_KEY"):
        block_re = re.compile(rf"-\s*key:\s*{secret_key}\s*\n\s*([^\n]+)")
        match = block_re.search(render_yaml)
        assert match is not None, f"{secret_key} missing from render.yaml"
        next_line = match.group(1).strip()
        assert next_line == "sync: false", f"render.yaml {secret_key} must use 'sync: false', got: {next_line}"


def test_config_repr_and_str_never_expose_api_keys_or_secrets():
    fake_pem = "-----BEGIN " + "EC PRIVATE KEY-----\nSUPERSECRET\n-----END " + "EC PRIVATE KEY-----"
    fake_sk = "sk-" + "live-super-secret-omniroute-key"
    cfg = Config(
        omniroute_api_key=fake_sk,
        coinbase_api_key="organizations/live-org/apiKeys/live-key-id",
        coinbase_api_secret=fake_pem,
        etoro_username="secret-etoro-user-key",
        etoro_password="secret-etoro-password",
        etoro_app_key="secret-etoro-partner-key",
        dashboard_api_token="secret-dashboard-bearer-token",
    )
    rendered = f"{cfg!r} | {cfg!s}"
    for secret_val in (
        fake_sk,
        "organizations/live-org/apiKeys/live-key-id",
        "SUPERSECRET",
        "secret-etoro-user-key",
        "secret-etoro-password",
        "secret-etoro-partner-key",
        "secret-dashboard-bearer-token",
    ):
        assert secret_val not in rendered, f"Config leaked secret into repr/str: {secret_val}"


def test_broker_errors_redact_api_keys_and_bearer_tokens_from_order_reason():
    fake_jwt = "eyJhbGciOiJFUzI1NiJ9" + "." + "eyJzdWIiOiIxMjMifQ" + "." + "sig1234567890"
    fake_pem = "-----BEGIN " + "EC PRIVATE KEY-----\nMYPEMSECRET\n-----END " + "EC PRIVATE KEY-----"
    cb_session = MagicMock()
    cb_session.post.side_effect = requests.RequestException(
        f"Auth failed for organizations/my-org/apiKeys/my-secret-id with Bearer {fake_jwt}"
    )
    cb = CoinbaseAdvancedBroker(
        api_key="organizations/my-org/apiKeys/my-secret-id",
        api_secret=fake_pem,
        session=cb_session,
        token_provider=lambda m, p: fake_jwt,
    )
    cb_order = cb.place(Order(symbol="BTC-EUR", side="buy", qty=0.001, price=0.0, order_type="market"))
    assert cb_order.status == "rejected"
    assert "my-secret-id" not in cb_order.reason
    assert "eyJhbGciOiJFUzI1NiJ9" not in cb_order.reason

    et_broker = EToroBroker(api_key="etoro-secret-app-key-999", user_key="etoro-secret-user-key-888")
    et_broker._rate_limit = lambda: None  # type: ignore[method-assign]
    et_broker._instrument_id = lambda s: 100000  # type: ignore[method-assign]
    et_resp = MagicMock(status_code=401, text="Invalid x-api-key=etoro-secret-app-key-999 or x-user-key=etoro-secret-user-key-888")
    et_broker.session = MagicMock()
    et_broker.session.post.return_value = et_resp

    et_order = et_broker.place(Order(symbol="BTC", side="buy", qty=0.01, price=50_000.0, order_type="market"))
    assert et_order.status == "rejected"
    assert "etoro-secret-app-key-999" not in et_order.reason
    assert "etoro-secret-user-key-888" not in et_order.reason


def test_public_non_loopback_mutations_rejected_when_dashboard_api_token_unset(tmp_path):
    cfg = Config(
        dashboard_api_token="",
        events_path=str(tmp_path / "events.jsonl"),
        state_path=str(tmp_path / "state.json"),
    )
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)

    # Simulate an external non-loopback caller hitting a public cloud deployment
    public_client = TestClient(app, client=("203.0.113.42", 54321))
    assert public_client.get("/api/health").status_code == 200
    assert public_client.post("/api/mode", json={"mode": "live"}).status_code == 403
    assert public_client.post("/api/orders/manual", json={"symbol": "BTC-EUR", "side": "buy", "qty": 0.001}).status_code == 403
    assert public_client.post("/api/emergency/kill").status_code == 403
    desk.close()
