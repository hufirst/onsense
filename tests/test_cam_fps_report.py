"""set_cam_fps가 요청값이 아니라 폰이 실제 적용한 값을 보고하는지 검증한다.

배경: 무료 티어는 연속 촬영을 2fps로 캡한다(Prefs.camFps의 coerceAtMost(2),
CameraService의 `if (req == 15) 2 else req`). 폰은 적용값을 응답 본문의 `fps`로 돌려주지만
PC가 이를 무시하고 요청값을 echo하면 사용자는 15fps가 걸린 줄 안다 — 암묵적 열화.
"""
import json

import pytest

from onsense import server


def _stub(monkeypatch, applied):
    def fake_plain(method, path):
        assert method == "POST"
        return json.dumps({"fps": applied, "status": "ok"}).encode()

    monkeypatch.setattr(server, "_plain", fake_plain)


def test_free_tier_cap_is_reported_not_echoed(monkeypatch):
    """15 요청 → 폰이 2 적용. 성공(✓)으로 위장하지 않고 실제 적용값을 알려야 한다."""
    _stub(monkeypatch, applied=2)
    out = server.set_cam_fps(15)
    assert "✓" not in out
    assert "2" in out
    assert "Pro" in out


@pytest.mark.parametrize("fps", [0, 2])
def test_applied_value_matches_request(monkeypatch, fps):
    """요청과 적용이 같으면 기존처럼 성공으로 보고한다."""
    _stub(monkeypatch, applied=fps)
    out = server.set_cam_fps(fps)
    assert out.startswith("✓")
    assert str(fps) in out


def test_missing_fps_field_falls_back_to_request(monkeypatch):
    """구버전 폰이 fps 필드를 안 주면 요청값 기준으로 성공 보고(기존 동작 유지)."""
    monkeypatch.setattr(server, "_plain", lambda m, p: json.dumps({"status": "ok"}).encode())
    out = server.set_cam_fps(2)
    assert out.startswith("✓")


def test_invalid_fps_rejected():
    assert server.set_cam_fps(7).startswith("❌")
