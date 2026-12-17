from types import SimpleNamespace

import pytest
from PIL import Image

from invoicelens.llm import INVOICE_SCHEMA
from invoicelens.providers import FastRouterLLM, ImagePart, ModelError, to_anthropic_id, to_fastrouter_id


def test_model_ids():
    assert to_fastrouter_id("claude-opus-5-5") == "anthropic/claude-opus-5.5"
    assert to_fastrouter_id("claude-haiku-5-5") == "anthropic/claude-haiku-5.5"
    assert to_fastrouter_id("openai/gpt-5") == "openai/gpt-5"
    assert to_anthropic_id("anthropic/claude-sonnet-5.5") == "claude-sonnet-5-5"


def test_invoice_schema_is_strict():
    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                yield node
            for v in node.values():
                yield from objects(v)
        elif isinstance(node, list):
            for v in node:
                yield from objects(v)

    found = list(objects(INVOICE_SCHEMA))
    assert len(found) == 2  # Invoice and LineItem (inlined, no $ref)
    for obj in found:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])
    assert INVOICE_SCHEMA["properties"]["total"]["type"] == ["number", "null"]
    assert "$defs" not in INVOICE_SCHEMA and "$ref" not in str(INVOICE_SCHEMA)


class FakeOpenAI:
    """Just enough of the openai client for FastRouterLLM."""

    def __init__(self, content='{"ok": true}', finish_reason="stop"):
        self.sent = None

        def create(**kwargs):
            self.sent = kwargs
            message = SimpleNamespace(content=content, refusal=None)
            usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20, cost=0.0012)
            return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish_reason)], usage=usage)

        self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))


def test_fastrouter_sends_images_and_schema_and_reads_usage():
    client = FakeOpenAI()
    llm = FastRouterLLM(model="claude-haiku-5-5", client=client)
    data, usage = llm.json("system", ["Page 1:", ImagePart(Image.new("RGB", (10, 10)))], {"type": "object"}, "x")
    assert data == {"ok": True}
    assert usage.cost_usd == 0.0012 and usage.input_tokens == 100
    sent = client.sent
    assert sent["model"] == "anthropic/claude-haiku-5.5"
    assert sent["response_format"]["json_schema"]["strict"] is True
    content = sent["messages"][1]["content"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_fastrouter_cut_off_answer_is_an_error():
    llm = FastRouterLLM(client=FakeOpenAI(content='{"a"', finish_reason="length"))
    with pytest.raises(ModelError, match="cut off"):
        llm.json("s", ["x"], {}, "x")


def test_fastrouter_non_json_is_an_error():
    with pytest.raises(ModelError, match="not JSON"):
        FastRouterLLM(client=FakeOpenAI(content="sorry, I can't")).json("s", ["x"], {}, "x")


def test_broken_json_is_retried_once(invoice_pdf):
    from fakes import INVOICE

    from invoicelens import ingest
    from invoicelens.llm import extract_invoice
    from invoicelens.providers import BadJsonError, FakeLLM

    answers = iter([BadJsonError("Expecting ',' delimiter"), INVOICE])

    def respond(name, parts):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    llm = FakeLLM(respond=respond)
    invoice, _ = extract_invoice(ingest.load(invoice_pdf), llm)
    assert invoice.total == 1575.0
    assert len(llm.calls) == 2 and "unusable" in llm.calls[1][1][-1]
