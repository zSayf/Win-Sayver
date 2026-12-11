"""Quota errors and screenshots must not multiply requests."""

import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_ai_regressions import diagnostic, response, sdk  # noqa: F401  (fixture)

import ai_client
from ai_client import AIClient

USER_429 = ("429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, "
            "please check your plan and billing details.', 'status': 'RESOURCE_EXHAUSTED'}}")
PER_MINUTE_429 = USER_429[:-2] + ", 'details': [{'quotaId': 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier'}, " \
    "{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '7s'}]}}"
DAILY_429 = USER_429[:-2] + ", 'details': [{'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}, " \
    "{'retryDelay': '5s'}]}}"


@pytest.fixture(autouse=True)
def forget_search_refusals():
    ai_client._search_refused_until.clear()
    yield
    ai_client._search_refused_until.clear()


def tools_of(call):
    return call.kwargs["config"].tools


def client_without_waiting(monkeypatch, **kwargs):
    client = AIClient(api_key="key-for-tests", max_retries=3, **kwargs)
    client.rate_limit_delay = 0
    waits = []
    monkeypatch.setattr(client.cancel_event, "wait", lambda seconds=None: waits.append(seconds) or False)
    return client, waits


def test_plain_429_stops_after_one_request_without_model_hopping(sdk, monkeypatch):
    sdk[0].models.generate_content.side_effect = RuntimeError(USER_429)
    client, waits = client_without_waiting(monkeypatch, model_name="gemini-pro-latest", enable_search_grounding=False)
    result = client.analyze_text_only("driver error", {"os": "Windows"})
    assert not result["success"]
    assert sdk[0].models.generate_content.call_count == 1
    sdk[0].models.list.assert_not_called()
    assert waits == []
    assert "quota for gemini-pro-latest" in result["error"] and "Flash-Lite" in result["error"]
    assert "{'error'" not in result["error"]


def test_per_minute_429_waits_once_as_google_asks(sdk, monkeypatch):
    sdk[0].models.generate_content.side_effect = [RuntimeError(PER_MINUTE_429), response()]
    client, waits = client_without_waiting(monkeypatch)
    assert client.analyze_text_only("driver error", {"os": "Windows"})["success"]
    assert sdk[0].models.generate_content.call_count == 2
    assert waits == [7.0]


def test_per_minute_429_twice_gives_up(sdk, monkeypatch):
    sdk[0].models.generate_content.side_effect = RuntimeError(PER_MINUTE_429)
    client, waits = client_without_waiting(monkeypatch)
    assert not client.analyze_text_only("driver error", {"os": "Windows"})["success"]
    assert sdk[0].models.generate_content.call_count == 2
    assert waits == [7.0]


def test_daily_429_never_waits(sdk, monkeypatch):
    sdk[0].models.generate_content.side_effect = RuntimeError(DAILY_429)
    client, waits = client_without_waiting(monkeypatch)
    result = client.analyze_text_only("driver error", {"os": "Windows"})
    assert sdk[0].models.generate_content.call_count == 1 and waits == []
    assert "daily limit" in result["error"]


def test_retries_disabled_means_no_quota_wait(sdk, monkeypatch):
    sdk[0].models.generate_content.side_effect = RuntimeError(PER_MINUTE_429)
    client, waits = client_without_waiting(monkeypatch)
    client.max_retries = 0
    assert not client.analyze_text_only("driver error", {"os": "Windows"})["success"]
    assert sdk[0].models.generate_content.call_count == 1 and waits == []


def screenshots(tmp_path, count, size=(640, 480)):
    from PIL import Image
    paths = []
    for i in range(count):
        path = tmp_path / f"shot{i}.png"
        Image.new("RGB", size, (i * 40, 80, 120)).save(path)
        paths.append(str(path))
    return paths


def test_several_screenshots_go_in_one_request(sdk, tmp_path):
    result = AIClient(api_key="test").analyze_screenshots(screenshots(tmp_path, 3), {"os": "Windows"})
    assert result["success"]
    assert sdk[0].models.generate_content.call_count == 1
    contents = sdk[0].models.generate_content.call_args.kwargs["contents"]
    assert len(contents) == 4 and "3 screenshots are attached" in contents[0]
    assert result["analysis"]["analysis_metadata"]["images_sent"] == 3


def test_too_many_screenshots_are_refused_before_sending(sdk, tmp_path):
    with pytest.raises(ai_client.ImageProcessingError):
        AIClient(api_key="test").analyze_screenshots(screenshots(tmp_path, 11, (8, 8)), {"os": "Windows"})
    sdk[0].models.generate_content.assert_not_called()


def test_large_screenshots_are_shrunk_to_fit_one_request(sdk, tmp_path, monkeypatch):
    from PIL import Image
    paths = []
    for i in range(2):
        path = tmp_path / f"big{i}.png"
        Image.effect_noise((900, 600), 80).convert("RGB").save(path)  # noise: PNG cannot compress it
        paths.append(str(path))
    monkeypatch.setattr(ai_client, "_INLINE_BUDGET_BYTES", sum(Path(p).stat().st_size for p in paths) - 1)
    result = AIClient(api_key="test").analyze_screenshots(paths, {"os": "Windows"})
    assert result["success"]
    parts = sdk[0].models.generate_content.call_args.kwargs["contents"][1:]
    assert all(part.inline_data.mime_type == "image/jpeg" for part in parts)


def test_worker_sends_all_screenshots_once(sdk, tmp_path):
    from ai_config_panel import AIConfiguration
    from ai_workflow import AIAnalysisWorker, AnalysisRequest
    worker = AIAnalysisWorker(AnalysisRequest(images=screenshots(tmp_path, 3), error_description="error",
        system_specs={"os": "Windows"}, ai_config=AIConfiguration(api_key="test")))
    completed = []
    worker.analysis_completed.connect(completed.append)
    worker.run()
    calls = sdk[0].models.generate_content.call_count + sdk[0].models.generate_content_stream.call_count
    assert calls == 1
    assert completed[0].success and completed[0].metadata["total_analyses"] == 1


def test_refused_search_is_dropped_once_and_remembered(sdk, monkeypatch):
    sdk[0].models.generate_content.side_effect = [RuntimeError(USER_429), response(grounding=False)]
    client, waits = client_without_waiting(monkeypatch, model_name="gemini-3.5-flash-lite")
    client.max_retries = 0  # dropping search is not a retry, so it works with retries off
    result = client.analyze_text_only("driver error", {"os": "Windows"})
    assert result["success"] and waits == []
    first, second = sdk[0].models.generate_content.call_args_list
    assert tools_of(first) and not tools_of(second)
    assert "Google Search is disabled" in second.kwargs["contents"]
    meta = result["analysis"]["analysis_metadata"]
    assert meta["search_grounding_enabled"] is False and "no search quota" in meta["search_note"]
    # The next analysis on this model goes straight to one request without search.
    sdk[0].models.generate_content.reset_mock(side_effect=True)
    sdk[0].models.generate_content.return_value = response(grounding=False)
    assert client.analyze_text_only("driver error", {"os": "Windows"})["success"]
    assert sdk[0].models.generate_content.call_count == 1
    assert not tools_of(sdk[0].models.generate_content.call_args)


def test_quota_refused_even_without_search_says_so(sdk, monkeypatch):
    sdk[0].models.generate_content.side_effect = RuntimeError(USER_429)
    client, _ = client_without_waiting(monkeypatch, model_name="gemini-3.5-flash-lite")
    result = client.analyze_text_only("driver error", {"os": "Windows"})
    assert sdk[0].models.generate_content.call_count == 2  # with search, then once without
    assert "quota for gemini-3.5-flash-lite" in result["error"]
    assert "such as Flash-Lite" not in result["error"]
