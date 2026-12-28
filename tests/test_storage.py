import asyncio
import pathlib

from poolguy.core.storage import SQLiteStorage


async def test_query_missing_table_returns_empty(tmp_path):
    storage = SQLiteStorage(str(tmp_path / "fresh.db"))
    assert await storage.query("eventsub_messages") == []
    assert await storage.query("tokens", "name = ?", ("twitch",)) == []


async def test_load_queue_on_fresh_db_returns_none(tmp_path):
    storage = SQLiteStorage(str(tmp_path / "fresh.db"))
    assert await storage.load_queue("alerts") is None


async def test_insert_then_query_roundtrip(tmp_path):
    db_file = tmp_path / "roundtrip.db"
    storage = SQLiteStorage(str(db_file))
    await storage.insert(
        "eventsub_messages", {"message_id": "abc123", "received_at": 1.0}
    )
    rows = await storage.query("eventsub_messages", "message_id = ?", ("abc123",))
    assert len(rows) == 1
    assert rows[0]["message_id"] == "abc123"


async def test_insert_adds_missing_column_to_existing_table(tmp_path):
    storage = SQLiteStorage(str(tmp_path / "evolve.db"))
    await storage.insert("events", {"message_id": "m1", "kept": "a"})
    # a field appears later that the original table never had
    await storage.insert("events", {"message_id": "m2", "kept": "b", "brand_new": "c"})
    rows = await storage.query("events", "message_id = ?", ("m2",))
    assert len(rows) == 1
    assert rows[0]["kept"] == "b"
    assert rows[0]["brand_new"] == "c"


async def test_insert_adds_multiple_missing_columns(tmp_path):
    storage = SQLiteStorage(str(tmp_path / "multi.db"))
    await storage.insert("events", {"message_id": "m1"})
    await storage.insert("events", {"message_id": "m2", "field_a": "1", "field_b": "2"})
    rows = await storage.query("events", "message_id = ?", ("m2",))
    assert rows[0]["field_a"] == "1"
    assert rows[0]["field_b"] == "2"


async def test_insert_upsert_with_new_column(tmp_path):
    storage = SQLiteStorage(str(tmp_path / "upsert.db"))
    await storage.insert("events", {"message_id": "m1", "kept": "a"})
    await storage.insert("events", {"message_id": "m1", "kept": "b", "brand_new": "c"})
    rows = await storage.query("events", "message_id = ?", ("m1",))
    assert len(rows) == 1
    assert rows[0]["kept"] == "b"
    assert rows[0]["brand_new"] == "c"


async def test_queue_save_load_roundtrip(tmp_path):
    storage = SQLiteStorage(str(tmp_path / "queue.db"))
    await storage.save_queue("alerts", [{"message_id": "m1"}])
    assert await storage.load_queue("alerts") == [{"message_id": "m1"}]
