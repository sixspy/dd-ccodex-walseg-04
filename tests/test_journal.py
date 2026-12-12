def _login(client):
    client.post("/api/auth/login", json={"login": "walseg01", "password": "walseg01"})


def test_journal_seed_rows(client):
    _login(client)
    res = client.get("/api/journal/recent")
    assert res.status_code == 200
    items = res.json()["items"]
    assert len(items) >= 1
    assert any(row["action"] == "seed_segment" for row in items)


def test_slotbook_discover(client):
    _login(client)
    res = client.get("/api/slotbook/faults")
    items = res.json()["items"]
    assert len(items) == 15
    # 切口 04 已按甲路径接线，其余切口仍为空桩。
    by_slug = {item["slug"]: item for item in items}
    assert by_slug["double_footer"]["wired"] is True
    assert all(item["wired"] is False for item in items if item["slug"] != "double_footer")
    slugs = {item["slug"] for item in items}
    assert "torn_magic" in slugs
    assert "mix_read_quarantine" in slugs
