"""Docker can accept a connection before the process inside it has started."""

from unittest.mock import Mock

import pytest

from ops import check_stack


def test_wait_retries_reset_then_unindexed_then_ready(monkeypatch):
    send = Mock(
        side_effect=[ConnectionResetError(), '{"indexed":false}', '{"indexed":true}']
    )
    delay = Mock()
    monkeypatch.setattr(check_stack, "request", send)
    monkeypatch.setattr(check_stack.time, "sleep", delay)
    result = check_stack.wait_for(
        "http://localhost/api/health", lambda d: d["indexed"], 10
    )
    assert result["indexed"]
    assert send.call_count == 3 and delay.call_count == 2


def test_wait_does_not_mask_unavailable_service(monkeypatch):
    send = Mock(side_effect=ConnectionResetError())
    monkeypatch.setattr(check_stack, "request", send)
    with pytest.raises(SystemExit, match="Нет готовности"):
        check_stack.wait_for("http://localhost/api/health", lambda d: d["indexed"], 0)
    assert send.call_count == 1
