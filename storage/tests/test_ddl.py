from migrations.ch import ddl
from app.registry import facts


def test_ddl():
    for m in facts.values():
        assert m.key in ddl(m) and "_version UInt64" in ddl(m)
    assert "toYYYYMM" in ddl(facts["sale"])
