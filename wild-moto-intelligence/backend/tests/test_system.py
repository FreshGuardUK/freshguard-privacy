"""Migrations, AI-free operation, scheduling, exports, backups and the HTTP API."""

from __future__ import annotations

import ast
import csv
import io
from datetime import timedelta
from pathlib import Path  # noqa: F401  (used by WMI below)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from tests.conftest import FixtureFetcher, fixture_bytes
from wmi import db
from wmi.ai import guard as ai_guard
from wmi.db import utcnow
from wmi.exporters import PROFILES, specs_to_html, specs_to_json, validate_export_html
from wmi.models import AppSetting, Base, Finding, Source
from wmi.monitor.scanner import scan_source
from wmi.reports import to_csv, to_html

WMI = Path(__file__).resolve().parents[1] / "wmi"
RANGE = "https://www.honda.co.uk/motorcycles/range.html"

# ---------------------------------------------------------------------------
# Migrations
# ---------------------------------------------------------------------------


def test_migrations_upgrade_downgrade_and_match_models(tmp_path):
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    cfg = db.alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    engine.dispose()
    assert diffs == [], f"Models and migrations differ: {diffs}"


def test_migrations_with_drive_colon_in_path(tmp_path):
    """Regression: Windows CI failed with 'invalid interpolation syntax' for sqlite:///D%3A/... URLs.

    A colon in the path (like a Windows drive letter) used to be re-rendered as "%3A" and
    then broke Alembic's config parser. A folder named "D:" reproduces that on any OS.
    """
    folder = tmp_path / "D:" / "Wild Moto data"
    folder.mkdir(parents=True)
    url = f"sqlite:///{(folder / 'wmi.db').as_posix()}"
    db.init_engine(url=url)
    try:
        db.run_migrations()  # no explicit URL: uses the engine's own URL, like the app does
        assert db.alembic_config().get_main_option("sqlalchemy.url") == url
        from sqlalchemy import inspect

        assert "findings" in inspect(db.get_engine()).get_table_names()
    finally:
        db.get_engine().dispose()


def test_seed_is_idempotent_and_has_only_verified_sources(temp_db):
    from wmi.seed import seed_database

    with db.session_scope() as s:
        assert seed_database(s) == {"manufacturers": 0, "sources": 0}
        sources = s.scalars(select(Source)).all()
        assert len(sources) == 11 and all(src.verified and src.verification_note for src in sources)
        assert {src.manufacturer.slug for src in sources} == {"honda", "yamaha", "triumph"}


# ---------------------------------------------------------------------------
# AI-free monitoring (non-negotiable requirement)
# ---------------------------------------------------------------------------


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


@pytest.mark.parametrize("package", ["monitor", "adapters", "net", "extract"])
def test_monitoring_code_never_imports_ai(package):
    offenders = [str(p.relative_to(WMI)) for p in (WMI / package).rglob("*.py")
                 if any(m == "wmi.ai" or m.startswith("wmi.ai.") or m in ("anthropic", "openai") for m in _imports(p))]
    assert offenders == []


def test_scan_runs_with_ai_disabled_and_no_keys(temp_db, monkeypatch):
    monkeypatch.setattr(ai_guard, "check_operation", lambda *a, **k: (_ for _ in ()).throw(AssertionError("AI used")))
    with db.session_scope() as s:
        sid = s.scalar(select(Source.id).where(Source.url == RANGE))
        assert ai_guard.AiSettings.load(s).enabled is False
    out = scan_source(sid, fetcher=FixtureFetcher({RANGE: fixture_bytes("honda_range.html")}))
    assert out.status == "baseline"
    with db.session_scope() as s:
        assert ai_guard.usage_summary(s)["requests_this_month"] == 0


def test_ai_guard_requires_enable_key_approval_and_budget(temp_db, monkeypatch):
    with db.session_scope() as s:
        with pytest.raises(ai_guard.AiGuardError, match="disabled"):
            ai_guard.check_operation(s, operation="article", approved=True, estimated_input_tokens=1000)
        st = ai_guard.AiSettings.load(s)
        st.enabled = True
        st.monthly_budget_usd = 0.05
        st.save(s)
    monkeypatch.setattr(ai_guard.secrets, "has_secret", lambda name: False)
    with db.session_scope() as s:
        with pytest.raises(ai_guard.AiGuardError, match="No API key"):
            ai_guard.check_operation(s, operation="article", approved=True, estimated_input_tokens=1000)
    monkeypatch.setattr(ai_guard.secrets, "has_secret", lambda name: True)
    with db.session_scope() as s:
        with pytest.raises(ai_guard.AiGuardError, match="approval"):
            ai_guard.check_operation(s, operation="article", approved=False, estimated_input_tokens=1000)
        # 4000 output tokens on Opus 5.5 = $0.08 worst case > $0.05 budget.
        with pytest.raises(ai_guard.AiGuardError, match="budget"):
            ai_guard.check_operation(s, operation="article", approved=True, estimated_input_tokens=1000)
        st = ai_guard.AiSettings.load(s)
        st.monthly_budget_usd = 1.0
        st.save(s)
    with db.session_scope() as s:
        assert ai_guard.check_operation(s, operation="article", approved=True, estimated_input_tokens=1000)
        ai_guard.record_usage(s, provider="anthropic", model="claude-opus-5-5", operation="article", input_tokens=1000,
                              output_tokens=500, usage_exact=True, settings=ai_guard.AiSettings.load(s))
    with db.session_scope() as s:
        summary = ai_guard.usage_summary(s)
        assert summary["requests_this_month"] == 1 and summary["month_spend_usd"] == pytest.approx(0.014)
        assert summary["cost_is_estimate"] is True


# ---------------------------------------------------------------------------
# Scheduling
# ---------------------------------------------------------------------------


def test_due_sources_and_dispatch_respects_setting(temp_db):
    from wmi.monitor.scheduler import MonitorScheduler, due_source_ids

    with db.session_scope() as s:
        srcs = s.scalars(select(Source).order_by(Source.id)).all()
        for src in srcs:
            src.next_scan_at = utcnow() + timedelta(hours=5)
        srcs[0].next_scan_at = utcnow() - timedelta(minutes=1)
        srcs[1].next_scan_at = None  # never scheduled → due
        srcs[2].enabled = False
        srcs[2].next_scan_at = utcnow() - timedelta(days=1)
        ids = (srcs[0].id, srcs[1].id)
    assert set(due_source_ids()) == set(ids)

    class Recorder:
        def __init__(self):
            self.calls = []

        def submit(self, sid, trigger="manual", force_full=False):
            self.calls.append((sid, trigger, force_full))
            return True

    rec = Recorder()
    sched = MonitorScheduler(rec)  # type: ignore[arg-type]
    assert set(sched.dispatch_due()) == set(ids) and all(c[1] == "scheduled" for c in rec.calls)
    with db.session_scope() as s:
        s.merge(AppSetting(key="scheduling", value={"enabled": False}))
    assert sched.dispatch_due() == []
    assert sched.weekly_comprehensive() == []


def test_executor_refuses_duplicate_queueing(temp_db, monkeypatch):
    import threading

    from wmi.monitor import scheduler as sched_mod

    gate = threading.Event()
    monkeypatch.setattr(sched_mod, "scan_source", lambda sid, **kw: gate.wait(5))
    ex = sched_mod.ScanExecutor(1)
    assert ex.submit(1) is True
    assert ex.submit(1) is False
    gate.set()
    ex.shutdown()


def test_scheduler_starts_with_jobs(temp_db):
    from wmi.monitor.scheduler import MonitorScheduler, ScanExecutor

    ex = ScanExecutor(1)
    s = MonitorScheduler(ex)
    s.start()
    try:
        assert s.running and {j["id"] for j in s.jobs()} == {"dispatch_due", "housekeeping"}
    finally:
        s.shutdown()
        ex.shutdown()


def test_weekly_comprehensive_catch_up(temp_db):
    from wmi.monitor.scheduler import MonitorScheduler

    class Recorder:
        def __init__(self):
            self.calls = []

        def submit(self, sid, trigger="manual", force_full=False):
            self.calls.append((sid, trigger, force_full))
            return True

    rec = Recorder()
    sched = MonitorScheduler(rec)  # type: ignore[arg-type]
    first = sched.weekly_comprehensive_if_due()
    assert len(first) == 11 and all(c[1:] == ("weekly", True) for c in rec.calls)
    assert sched.weekly_comprehensive_if_due() == []  # ran moments ago → not due
    with db.session_scope() as s:
        row = s.get(AppSetting, "last_comprehensive_scan")
        row.value = {"at": (utcnow() - timedelta(days=8)).isoformat()}
    assert len(sched.weekly_comprehensive_if_due()) == 11  # PC was off for a week → catches up


@pytest.fixture()
def backup_db(temp_db, monkeypatch):
    """Point the backup module at the temporary test database."""
    from wmi.config import reset_settings_cache

    monkeypatch.setenv("WMI_DATABASE_URL", temp_db)
    reset_settings_cache()
    yield temp_db
    reset_settings_cache()


def test_auto_backup_due_and_pruning(backup_db):
    import os
    import time

    from wmi import backup
    from wmi.config import get_settings

    first = backup.auto_backup_if_due()
    assert first is not None and first.name.startswith("wmi-auto-")
    assert backup.auto_backup_if_due() is None  # newest is fresh
    manual = backup.create_backup()
    # Make 20 old automatic backups, then a due run must prune down to the newest 14.
    for i in range(20):
        p = get_settings().backups_dir / f"wmi-auto-2026010{i % 9 + 1}-0000{i:02d}.db"
        p.write_bytes(first.read_bytes())
        old = time.time() - (30 + i) * 86400
        os.utime(p, (old, old))
    os.utime(first, (time.time() - 2 * 86400,) * 2)
    newest = backup.auto_backup_if_due()
    autos = [b for b in backup.list_backups() if b["name"].startswith("wmi-auto-")]
    assert newest is not None and len(autos) == 14
    assert any(b["name"] == newest.name for b in autos)
    assert manual.exists()  # manual backups are never pruned


def test_backup_names_unique_within_same_second(backup_db):
    from wmi import backup

    names = {backup.create_backup().name for _ in range(3)}
    assert len(names) == 3


# ---------------------------------------------------------------------------
# Exports & reports
# ---------------------------------------------------------------------------

SPECS = [
    {"group": "Engine", "field": "Engine Displacement (cc)", "value": "649cc"},
    {"group": "Engine", "field": "Max. Power", "value": "70kW <b>@</b> 12,000rpm & more"},
    {"group": "Chassis", "field": "Seat Height (mm)", "value": "810mm"},
]


def test_spec_html_export_is_escaped_semantic_and_valid():
    html = specs_to_html("CBR650R", 2026, SPECS, PROFILES["generic_semantic"], ["https://www.honda.co.uk/x"])
    assert "<b>" not in html and "&lt;b&gt;" in html and "&amp; more" in html
    assert 'style=' not in html and "<th scope=\"row\">" in html and "<h3>" in html and "<h4>Engine</h4>" in html
    assert validate_export_html(html) == []


def test_export_validation_catches_problems():
    assert validate_export_html('<h2>x</h2><h4>y</h4><table style="x"></table><script>1</script>')


def test_spec_json_export_with_mappings():
    from wmi.exporters import profile_from_dict

    prof = profile_from_dict({"key": "custom", "field_mappings": {"Seat Height (mm)": "Seat height"}, "include_groups": ["Chassis"]})
    out = specs_to_json("CBR650R", 2026, SPECS, prof)
    assert '"Seat height"' in out and "Engine" not in out


def test_csv_report_neutralises_formula_injection():
    rows = [{"id": 1, "title": "=HYPERLINK(\"http://evil\")", "new_value": "+1", "manufacturer": "Honda"}]
    parsed = list(csv.DictReader(io.StringIO(to_csv(rows))))
    assert parsed[0]["title"].startswith("'=") and parsed[0]["new_value"] == "'+1"


def test_html_report_escapes_content():
    row = {"id": 1, "detected_at": "2026-11-21T10:00:00", "manufacturer": "Honda", "category": "pricing",
           "title": "<script>alert(1)</script>", "previous_value": "£1", "new_value": "£2", "confidence": "high",
           "uk_relevance": "uk_official", "review_status": "new", "source_name": "S", "source_url": "javascript:x",
           "item_url": ""}
    html = to_html([row], {"title": "R", "generated_at": "now", "filters": "none"})
    assert "<script>alert" not in html and "&lt;script&gt;" in html


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@pytest.fixture()
def client(temp_db, tmp_path, monkeypatch):
    monkeypatch.setenv("WMI_FRONTEND_DIST", str(tmp_path / "no-dist"))
    from wmi.config import reset_settings_cache
    from wmi.main import create_app

    reset_settings_cache()
    with TestClient(create_app()) as c:
        yield c


def test_api_core_endpoints(client):
    for path in ("/api/health", "/api/overview", "/api/manufacturers", "/api/sources", "/api/adapters", "/api/findings",
                 "/api/models", "/api/dealerships", "/api/settings", "/api/ai/usage", "/api/scheduler", "/api/scans"):
        assert client.get(path).status_code == 200, path
    ov = client.get("/api/overview").json()
    assert ov["manufacturers"] == {"total": 22, "monitored": 3} and ov["ai"]["enabled"] is False


def test_api_local_only_protections(client):
    assert client.get("/api/health", headers={"host": "attacker.example"}).status_code == 403
    assert client.post("/api/system/backups", headers={"origin": "https://attacker.example"}).status_code == 403
    assert client.post("/api/dealerships", headers={"origin": "http://127.0.0.1:8765"},
                       json={"name": "OK Motorcycles", "website_url": "https://www.ok-motorcycles.co.uk/"}).status_code == 201


def test_api_source_validation(client):
    honda = next(m for m in client.get("/api/manufacturers").json() if m["slug"] == "honda")
    bad = client.post("/api/sources", json={"manufacturer_id": honda["id"], "name": "x", "url": "https://evil.example.com/",
                                            "source_type": "page", "adapter": "page_text"})
    assert bad.status_code == 422 and "outside the allowed domains" in bad.json()["detail"]
    bad_adapter = client.post("/api/sources", json={"manufacturer_id": honda["id"], "name": "x", "url": "https://www.honda.co.uk/",
                                                    "source_type": "page", "adapter": "nope"})
    assert bad_adapter.status_code == 422
    ok = client.post("/api/sources", json={"manufacturer_id": honda["id"], "name": "Honda UK homepage", "url": "https://www.honda.co.uk/",
                                           "source_type": "page", "adapter": "page_text"})
    assert ok.status_code == 201 and ok.json()["verified"] is False


def test_api_dealership_crud_and_validation(client):
    r = client.post("/api/dealerships", json={"name": "Example Motorcycles", "website_url": "https://www.example-motorcycles.co.uk/",
                                              "brands": ["honda", "triumph"], "crawl_paths": ["/new-bikes"]})
    assert r.status_code == 201 and r.json()["domain"] == "example-motorcycles.co.uk"
    did = r.json()["id"]
    assert client.patch(f"/api/dealerships/{did}", json={"brands": ["yamaha"]}).json()["brands"] == ["yamaha"]
    assert client.post("/api/dealerships", json={"name": "x", "website_url": "http://10.0.0.5/"}).status_code == 422
    assert client.post("/api/dealerships", json={"name": "x", "website_url": "https://a.co.uk", "brands": ["acme"]}).status_code == 422
    assert client.post("/api/dealerships", json={"name": "x", "website_url": "https://a.co.uk", "crawl_paths": ["../etc"]}).status_code == 422
    assert client.delete(f"/api/dealerships/{did}").status_code == 204


def test_api_review_workflow_and_reports(client):
    sid = next(s["id"] for s in client.get("/api/sources").json() if s["url"] == RANGE)
    routes = {RANGE: fixture_bytes("honda_range.html")}
    f = FixtureFetcher(routes)
    scan_source(sid, fetcher=f)
    routes[RANGE] = fixture_bytes("honda_range.html").decode().replace("£8,799", "£8,999", 1)
    scan_source(sid, fetcher=f)
    findings = client.get("/api/findings?group=model_intelligence&status=new").json()
    assert findings["total"] == 1
    fid = findings["items"][0]["id"]
    assert findings["items"][0]["category"] == "pricing" and findings["items"][0]["evidence"]
    r = client.patch(f"/api/findings/{fid}", json={"review_status": "reviewed", "review_note": "Updated dealer sites"})
    assert r.json()["review_status"] == "reviewed" and r.json()["reviewed_at"]
    assert client.get("/api/findings?status=new").json()["total"] == 0
    for fmt in ("csv", "json", "html"):
        rep = client.get(f"/api/reports/findings?format={fmt}&status=reviewed")
        assert rep.status_code == 200 and "attachment" in rep.headers["content-disposition"] and "£8,999" in rep.text
    snap = client.get(f"/api/findings/{fid}").json()["snapshot_id"]
    diff = client.get(f"/api/snapshots/{snap}/diff").json()
    assert diff["items"]["modified"][0]["changes"][0]["field"] in ("price_gbp", "price_text")
    doc = client.get(f"/api/snapshots/{snap}").json()["documents"][0]
    raw = client.get(f"/api/snapshots/{snap}/documents/{doc['id']}/raw")
    assert raw.headers["content-type"].startswith("text/plain") and "attachment" in raw.headers["content-disposition"]


def test_api_model_spec_export(client):
    spec_url = "https://www.honda.co.uk/motorcycles/range/super-sport/cbr650r/specifications-and-price.html"
    sid = next(s["id"] for s in client.get("/api/sources").json() if s["url"] == spec_url)
    scan_source(sid, fetcher=FixtureFetcher({spec_url: fixture_bytes("honda_cbr650r_specs.html")}))
    model = next(m for m in client.get("/api/models?with_specs=true").json() if m["name"] == "CBR650R")
    html = client.get(f"/api/models/{model['id']}/export?format=html")
    assert html.status_code == 200 and html.headers["content-type"].startswith("text/plain") and "649cc" in html.text
    detail = client.get(f"/api/models/{model['id']}").json()
    assert len(detail["specs"]) == 36 and detail["colours"]


def test_api_backup_and_restore(client):
    b = client.post("/api/system/backups").json()
    assert client.get("/api/system/backups").json()[0]["name"] == b["name"]
    client.post("/api/dealerships", json={"name": "Added after backup", "website_url": "https://www.after.co.uk/"})
    assert client.post("/api/system/restore", json={"name": b["name"]}).status_code == 422  # confirm required
    r = client.post("/api/system/restore", json={"name": b["name"], "confirm": True})
    assert r.status_code == 200 and r.json()["safety_copy"].startswith("wmi-pre-restore-")
    assert client.get("/api/dealerships").json() == []
    assert client.post("/api/system/restore", json={"name": "../../etc/passwd", "confirm": True}).status_code == 422


def test_api_ai_settings_never_return_keys(client, monkeypatch):
    from wmi import secrets

    stored = {}
    monkeypatch.setattr(secrets, "set_secret", lambda n, v: stored.__setitem__(n, v))
    monkeypatch.setattr(secrets, "has_secret", lambda n: n in stored)
    assert client.post("/api/settings/ai/key", json={"provider": "anthropic", "api_key": "sk-ant-test-1234567890"}).status_code == 204
    body = client.get("/api/settings").text + client.get("/api/ai/usage").text
    assert "sk-ant-test" not in body and '"anthropic":true' in body.replace(" ", "")
