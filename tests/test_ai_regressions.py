"""Offline integration regressions for the actual GenAI response shapes."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from google.genai import types

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "win_sayver_poc"))
import ai_client
from ai_client import AIClient, AIClientError, GroundingResponse
from prompt_engineer import PromptEngineer, PromptEngineeringError


def diagnostic(**overrides):
    value = dict(confidence_score=0.8, problem_summary="A driver failed", solutions=[
        dict(title="Check driver", description="Review Device Manager", risk_level="low")],
        risk_assessment="Save work before changes", prevention_tips=["Use vendor updates"],
        when_to_seek_help="If the error returns", thinking_process=["The error identifies a driver"])
    value.update(overrides)
    return value


def response(text=None, total=246, thinking=20, grounding=True):
    metadata = types.GroundingMetadata(
        web_search_queries=["Windows driver support"],
        grounding_chunks=[types.GroundingChunk(web=types.GroundingChunkWeb(
            title="Microsoft Support", uri="https://support.microsoft.com/windows"))],
        grounding_supports=[types.GroundingSupport(
            segment=types.Segment(text="driver", start_index=0, end_index=6), grounding_chunk_indices=[0])],
    ) if grounding else None
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(parts=[types.Part(text=text or json.dumps(diagnostic()))]),
                                    grounding_metadata=metadata)],
        usage_metadata=types.GenerateContentResponseUsageMetadata(total_token_count=total, thoughts_token_count=thinking),
    )


@pytest.fixture
def sdk(monkeypatch):
    models = SimpleNamespace(generate_content=Mock(return_value=response()),
                             generate_content_stream=Mock(return_value=iter([response()])),
                             list=Mock(return_value=[]))
    client = SimpleNamespace(models=models, close=Mock())
    factory = Mock(return_value=client)
    monkeypatch.setattr(ai_client.genai, "Client", factory)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    return client, factory


def test_idle_startup_needs_no_credentials(sdk):
    client = AIClient()
    assert client.client is None
    assert client.analyze_text_only("driver error", {"os": "Windows"})["success"] is False
    sdk[1].assert_not_called()


def test_keys_are_per_client_and_reconfiguration_recreates_sdk(sdk):
    client = AIClient(api_key="first", timeout_seconds=17, max_retries=2)
    assert sdk[1].call_args.kwargs["api_key"] == "first"
    assert sdk[1].call_args.kwargs["http_options"].timeout == 17000
    assert sdk[1].call_args.kwargs["http_options"].retry_options.attempts == 1
    client.set_api_key("second")
    assert sdk[1].call_count == 2
    sdk[0].close.assert_called_once()
    assert "GEMINI_API_KEY" not in os.environ


def test_real_sdk_usage_grounding_and_prevention_survive(sdk):
    client = AIClient(api_key="test")
    result = client.analyze_text_only("driver error", {"os": "Windows"})
    assert result["success"]
    metadata = result["analysis"]["grounding_metadata"]
    assert metadata["sources"][0]["title"] == "Microsoft Support"
    assert metadata["citations"][0]["source_indices"] == [0]
    assert result["analysis"]["prevention_tips"] == ["Use vendor updates"]
    assert client.get_usage_stats()["total_tokens_used"] == 246
    assert client.get_usage_stats()["thinking_tokens_used"] == 20
    assert client.request_count == 1


def test_streaming_uses_final_cumulative_usage_once(sdk):
    content = json.dumps(diagnostic())
    sdk[0].models.generate_content_stream.return_value = iter([
        response(content[:35], total=100), response(content[35:], total=246)])
    client = AIClient(api_key="test", enable_streaming=True)
    result = client.analyze_text_only("driver error", {"os": "Windows"})
    assert result["success"]
    assert client.total_tokens_used == 246
    sdk[0].models.generate_content.assert_not_called()


def test_search_setting_url_context_and_cot_are_honored(sdk):
    client = AIClient(api_key="test", enable_search_grounding=False,
                      url_context=["https://support.microsoft.com/windows"],
                      enable_chain_of_thought=False, performance_mode="speed")
    assert client.analyze_text_only("driver error", {"os": "Windows"})["success"]
    args = sdk[0].models.generate_content.call_args.kwargs
    assert all(tool.google_search is None for tool in args["config"].tools)
    assert any(tool.url_context is not None for tool in args["config"].tools)
    assert "https://support.microsoft.com/windows" in str(args["contents"])
    assert not client.prompt_engineer.use_chain_of_thought


def test_no_fabricated_success_on_bad_json(sdk):
    sdk[0].models.generate_content.return_value = response("not a diagnostic JSON response")
    result = AIClient(api_key="test").analyze_text_only("driver error", {"os": "Windows"})
    assert result["success"] is False
    assert "error" in result
    assert sdk[0].models.generate_content.call_count == 1


@pytest.mark.parametrize("invalid", ["broken", "{\"confidence_score\": 0.5}", "[]",
    json.dumps(diagnostic(confidence_score=float("nan"))),
    json.dumps(diagnostic(solutions=["restart"])),
    json.dumps(diagnostic(problem_summary=""))])
def test_parser_fails_closed(invalid):
    with pytest.raises(PromptEngineeringError):
        PromptEngineer().validate_prompt_response(invalid)


def test_code_fenced_valid_json(sdk):
    assert PromptEngineer().validate_prompt_response("```json\n" + json.dumps(diagnostic()) + "\n```")["confidence_score"] == 0.8


def test_retries_are_bounded_and_permanent_errors_do_not_retry(sdk):
    sdk[0].models.generate_content.side_effect = RuntimeError("503 unavailable")
    client = AIClient(api_key="test", max_retries=2)
    client.rate_limit_delay = 0
    assert not client.analyze_text_only("driver error", {"os": "Windows"})["success"]
    assert sdk[0].models.generate_content.call_count == 3
    sdk[0].models.generate_content.reset_mock(side_effect=True)
    sdk[0].models.generate_content.side_effect = RuntimeError("403 permission denied")
    assert not client.analyze_text_only("driver error", {"os": "Windows"})["success"]
    assert sdk[0].models.generate_content.call_count == 1


def test_cancellation_prevents_network_call(sdk):
    client = AIClient(api_key="test")
    client.cancel()
    assert not client.analyze_text_only("driver error", {"os": "Windows"})["success"]
    sdk[0].models.generate_content.assert_not_called()


def test_discovery_is_real_and_filtered(sdk):
    sdk[0].models.list.return_value = [
        types.Model(name="models/gemini-current-flash", supported_actions=["generateContent"]),
        types.Model(name="models/gemini-1.5-pro", supported_actions=["generateContent"]),
        types.Model(name="models/gemini-image-only", supported_actions=["predict"]),
        types.Model(name="models/text-embedding-004", supported_actions=["embedContent"]),
    ]
    client = AIClient(api_key="test")
    sdk[0].models.list.assert_not_called()
    assert client.get_available_models() == ["gemini-current-flash"]


def test_worker_does_no_probe_or_extra_text_for_images(sdk, monkeypatch):
    from ai_config_panel import AIConfiguration
    from ai_workflow import AIAnalysisWorker, AnalysisRequest
    worker = AIAnalysisWorker(AnalysisRequest(images=["placeholder.png"], error_description="error",
        system_specs={"os": "Windows"}, ai_config=AIConfiguration(api_key="test")))
    image = Mock(return_value=[{"analysis": diagnostic(grounding_metadata={"sources": ["source"]})}])
    monkeypatch.setattr(worker, "_process_images", image)
    text = Mock()
    monkeypatch.setattr(worker, "_perform_text_analysis", text)
    probe = Mock(side_effect=AssertionError("normal analysis cannot probe"))
    monkeypatch.setattr(AIClient, "test_connection", probe)
    completed = []
    worker.analysis_completed.connect(completed.append)
    worker.run()
    probe.assert_not_called()
    text.assert_not_called()
    assert completed[0].success
    assert completed[0].metadata["grounding_metadata"]["sources"] == ["source"]
    assert completed[0].metadata["prevention_tips"] == ["Use vendor updates"]


def test_404_fallback_discovers_supported_model_within_budget(sdk):
    sdk[0].models.generate_content.side_effect = [RuntimeError("404 model not found"), response()]
    sdk[0].models.list.return_value = [types.Model(name="models/gemini-current-flash", supported_actions=["generateContent"])]
    client = AIClient(api_key="test", model_name="saved-model", max_retries=1)
    client.rate_limit_delay = 0
    result = client.analyze_text_only("driver error", {"os": "Windows"})
    assert result["success"]
    assert result["analysis"]["analysis_metadata"]["model_used"] == "gemini-current-flash"
    assert sdk[0].models.generate_content.call_count == 2
    assert sdk[0].models.list.call_count == 1
    assert client.total_tokens_used == 246


def test_provider_model_version_replaces_alias(sdk):
    provided = response()
    provided.model_version = "gemini-provider-exact-version"
    sdk[0].models.generate_content.return_value = provided
    result = AIClient(api_key="test").analyze_text_only("driver error", {"os": "Windows"})
    assert result["analysis"]["analysis_metadata"]["model_used"] == "gemini-provider-exact-version"


@pytest.mark.parametrize("model,budget,expected", [
    ("gemini-flash-latest", "4096", "HIGH"), ("gemini-flash-latest", "0", "MINIMAL"),
    ("gemini-pro-latest", "0", "LOW"), ("gemini-3.6-flash", "2048", "MEDIUM")])
def test_newer_models_map_budget_to_effort(sdk, model, budget, expected):
    client = AIClient(api_key="test", model_name=model, thinking_budget=budget)
    assert client._get_thinking_config().thinking_config.thinking_level.value == expected


def test_25_budget_and_performance_setting(sdk):
    client = AIClient(api_key="test", model_name="gemini-2.5-pro", thinking_budget="0")
    assert client._get_thinking_config().thinking_config.thinking_budget == 128
    client = AIClient(api_key="test", model_name="gemini-2.5-flash", thinking_budget="-1", performance_mode="quality")
    assert client._get_thinking_config().thinking_config.thinking_budget == 8192


def test_bad_image_never_transmits(sdk, tmp_path):
    fake = tmp_path / "fake.png"
    fake.write_text("not an image")
    with pytest.raises(ai_client.ImageProcessingError):
        AIClient(api_key="test").analyze_error_screenshot(str(fake), {"os": "Windows"})
    sdk[0].models.generate_content.assert_not_called()


def test_real_image_has_one_request_and_correct_mime(sdk, tmp_path):
    from PIL import Image
    path = tmp_path / "screenshot.png"
    Image.new("RGB", (640, 480), "white").save(path)
    result = AIClient(api_key="test").analyze_error_screenshot(str(path), {"os": "Windows"})
    assert result["success"]
    assert sdk[0].models.generate_content.call_count == 1
    assert sdk[0].models.generate_content.call_args.kwargs["contents"][1].inline_data.mime_type == "image/png"


def test_cancel_during_stream_counts_received_usage(sdk):
    client = AIClient(api_key="test", enable_streaming=True)
    def stream():
        yield response('{"confidence_score":', total=100)
        client.cancel()
        yield response('0.8}', total=150)
    sdk[0].models.generate_content_stream.return_value = stream()
    result = client.analyze_text_only("driver error", {"os": "Windows"})
    assert not result["success"]
    assert result["cancelled"]
    assert client.total_tokens_used == 150
    assert sdk[0].models.generate_content_stream.call_count == 1


def test_explicit_connection_test_uses_plain_text_not_json(sdk):
    sdk[0].models.generate_content.return_value = response("Connection test successful")
    client = AIClient(api_key="test", enable_search_grounding=True)
    assert client.test_connection()["success"]
    call = sdk[0].models.generate_content.call_args.kwargs
    assert not call["config"].tools
    assert call["config"].response_mime_type is None


def test_secret_redacted_from_provider_error(sdk):
    sdk[0].models.generate_content.side_effect = RuntimeError("403 key secret-for-test failed")
    result = AIClient(api_key="secret-for-test").analyze_text_only("driver error", {"os": "Windows"})
    assert "secret-for-test" not in result["error"]
    assert "[redacted]" in result["error"]
