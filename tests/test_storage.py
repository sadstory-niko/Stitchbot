import os
import time

from storage.db import SettingsRepo
from storage.tempfiles import TempStore


async def test_settings_repo(tmp_path):
    repo = SettingsRepo(tmp_path / "db.sqlite3")
    await repo.open()
    s = await repo.get(42)
    assert s.lang is None and s.params == {}
    s.lang = "en"
    s.params = {"width": 80}
    await repo.save(s)
    repo._cache.clear()  # force a real read
    s2 = await repo.get(42)
    assert s2.lang == "en" and s2.params == {"width": 80}
    await repo.delete(42)
    repo._cache.clear()
    assert (await repo.get(42)).lang is None
    await repo.close()


def test_temp_store_ttl(tmp_path):
    store = TempStore(tmp_path, ttl_min=1)
    p = store.new_source_path(1, ".png")
    p.write_bytes(b"x")
    assert store.touch(p)
    old = time.time() - 120
    os.utime(p.parent, (old, old))
    assert store.cleanup() == 1
    assert not p.exists()
    assert not store.touch(p)


def test_new_image_replaces_old(tmp_path):
    store = TempStore(tmp_path)
    a = store.new_source_path(5, ".jpg")
    a.write_bytes(b"a")
    b = store.new_source_path(5, ".png")
    assert not a.exists() and b.parent.exists()
