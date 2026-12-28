from app.registry import physical_mappings as tables


def test_keys():
    for table in tables.values():
        assert set(table.key.split(",")) <= table.fields.keys()
    assert "sale_id" in tables["sale"].key
