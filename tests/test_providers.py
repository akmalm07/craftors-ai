import json

import pytest

from craftors.providers import Collector, TOOL, request_for


@pytest.mark.parametrize("name,key", [
    ("openai","OPENAI_API_KEY"),("compatible","COMPATIBLE_API_KEY"),
    ("gemini","GEMINI_API_KEY"),("anthropic","ANTHROPIC_API_KEY"),
])
def test_provider_contracts(monkeypatch, name, key):
    monkeypatch.setenv(key, "fixture-secret")
    monkeypatch.setenv("COMPATIBLE_BASE_URL","https://example.test/v1")
    monkeypatch.setenv("COMPATIBLE_MODEL","fixture-model")
    provider = request_for({"prompt":"Make a stand."}, name)
    assert "fixture-secret" not in json.dumps(provider.body)
    collector = Collector(name)
    plan = {"message":"Use the stand template.","operations":[{"tool":"create_project_specification","family":"stand"}]}
    arguments = json.dumps(plan)
    if name in {"openai","compatible"}:
        assert provider.endpoint.endswith("/chat/completions")
        if name == "openai":
            geometry = provider.body["tools"][0]["function"]["parameters"]["$defs"]["Operation"]["anyOf"]
            primitive = next(branch for branch in geometry if branch["properties"]["tool"]["enum"] == ["create_primitive"])
            component = next(branch for branch in geometry if branch["properties"]["tool"]["enum"] == ["create_component"])
            assert primitive["properties"]["feature"] == {"$ref": "#/$defs/Feature"}
            assert primitive["properties"]["component_id"]["type"] == "string"
            assert component["properties"]["component"]["properties"]["features"]["minItems"] == 1
        for index in (arguments[:18], arguments[18:]):
            collector.accept({"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":index}}]}}]})
        collector.accept({"usage":{"prompt_tokens":15,"completion_tokens":20}})
        assert collector.usage["input_tokens"] == 15
    elif name == "anthropic":
        assert provider.body["tool_choice"]["name"] == TOOL
        collector.accept({"type":"message_start","message":{"usage":{"input_tokens":15}}})
        collector.accept({"type":"content_block_delta","delta":{"type":"input_json_delta","partial_json":arguments}})
    else:
        assert "streamGenerateContent" in provider.endpoint
        collector.accept({"candidates":[{"content":{"parts":[{"functionCall":{"name":TOOL,"args":plan}}]}}],
                          "usageMetadata":{"promptTokenCount":15,"candidatesTokenCount":20}})
    assert collector.result().operations[0].family == "stand"


def test_invalid_provider_payload_never_executes():
    collector=Collector("gemini")
    collector.direct={"message":"Unexpected data","operations":[{"tool":"execute_python"}]}
    with pytest.raises(ValueError):
        collector.result()

