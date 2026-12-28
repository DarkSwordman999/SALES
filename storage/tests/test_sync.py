from unittest.mock import MagicMock
import pytest
from app.sync import verify
from app.registry import facts


def test_divergence():
    p, c = MagicMock(), MagicMock()
    p.execute.return_value.fetchone.return_value = (1, 2, 3)
    c.query.return_value.first_row = (1, 2, 4)
    with pytest.raises(ValueError):
        verify(p, c, facts["sale"])
