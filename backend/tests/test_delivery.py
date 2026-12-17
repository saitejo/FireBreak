import asyncio
from types import SimpleNamespace as Row
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from backend.alerts import Alerter
from backend.memory import FirebreakMemory


def test_cloud_recovery_and_rollback(monkeypatch):
    monkeypatch.setattr("backend.memory.get_settings", lambda: Row(
        hindsight_enabled=False, HINDSIGHT_BANK_PREFIX="firebreak", HINDSIGHT_TIMEOUT_MS=2000))
    memory = FirebreakMemory()
    cloud = Mock()
    memory._writer = memory._client = cloud
    memory._banks_ready.add("demo")
    cloud.list_documents.return_value = Row(items=[Row(id="lesson-a", memory_unit_count=1)], next_cursor=None)
    cloud.retain.return_value = Row(success=True)
    rules = [dict(id=i, action="REVIEW", threat_class="privacy") for i in "ab"]
    try:
        for r in rules:
            memory.load_lesson("demo", r["id"], "private sample", "privacy", r["id"])
        memory.sync_lessons("demo", rules)
        memory._writes.submit(lambda: None).result(5)
        assert memory.status("demo")["synced_lessons"] == 2
        cloud.retain.assert_called_once()
        assert cloud.retain.call_args.kwargs["document_id"] == "lesson-b"
        assert "private sample" not in cloud.retain.call_args.kwargs["content"]
        memory.forget_lesson("demo", "b")
        cloud.recall.return_value = Row(results=[
            Row(id=i, document_id="lesson-" + i, tags=[], text=i, type="fact") for i in "ab"])
        assert [r["id"] for r in memory.recall("demo", "privacy")] == ["a"]
        cloud.recall.side_effect = TimeoutError
        assert memory.recall("demo", "private sample")[0]["source"] == "local"
        assert not memory.recent_ops(ws="other")
    finally:
        memory.close()


def test_band_requires_receipt(monkeypatch):
    monkeypatch.setattr("backend.alerts.get_settings", lambda: Row(
        band_enabled=False, BAND_ALERT_HANDLE="", BAND_ROOM_ID="room", ALERT_WEBHOOK_URL=""))
    alerts = Alerter()
    alerts._owner = str(uuid4())
    send = AsyncMock(side_effect=[Row(data=Row(success=False, id=None)), Row(data=Row(success=True, id="receipt"))])
    alerts._band = Row(agent_api_messages=Row(create_agent_chat_message=send))
    asyncio.run(alerts.send("test", "body"))
    assert not alerts.sent[-1]["channels"]
    asyncio.run(alerts.send("test", "body"))
    assert alerts.sent[-1]["band_receipt"] == "receipt"
    assert alerts.sent[-1]["channels"] == ["band"]
    assert alerts._owner in send.call_args.kwargs["message"].content
