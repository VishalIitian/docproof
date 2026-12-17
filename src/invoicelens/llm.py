"""Stage 1: read the page images with a vision model and fill the Invoice schema.

The model returns values only, never boxes: models are unreliable at coordinates, so grounding.py finds each value
on the page instead.
"""

from __future__ import annotations

import os

from .models import Invoice, Page, Usage

DEFAULT_MODEL = os.environ.get("INVOICELENS_MODEL", "claude-opus-5-5")


def extract_invoice(pages: list[Page], model: str | None = None) -> tuple[Invoice, Usage]:
    """TODO (milestone 1).

    1. Encode each page.image as PNG, base64 it, and make an image content block:
           {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}}
       Put all the images first, then one text block with your instructions.
    2. Call the Anthropic SDK with structured output, so the reply is already a validated Invoice:
           client = anthropic.Anthropic()   # reads `ant auth login` or ANTHROPIC_API_KEY
           response = client.messages.parse(model=..., max_tokens=16000,
                                             messages=[{"role": "user", "content": blocks}],
                                             output_format=Invoice)
           invoice = response.parsed_output
    3. Check response.stop_reason before trusting the output: "refusal" and "max_tokens" mean no usable answer.
    4. Fill Usage from response.usage.input_tokens / output_tokens, and time the call.

    Prompt ideas to measure in the evals: copy numbers exactly as printed; leave a field null rather than guess;
    dates as YYYY-MM-DD; one LineItem per printed row.
    """
    raise NotImplementedError("LLM extraction is milestone 1 in docs/ROADMAP.md")
