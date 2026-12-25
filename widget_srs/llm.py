"""The text model: local Qwen through Ollama by default, no API key, nothing leaves the machine.

LANG_LLM_MODEL picks another model; names starting with "claude" use the Claude API
(needs ANTHROPIC_API_KEY).
"""

import os

MODEL = os.environ.get("LANG_LLM_MODEL", "qwen3.8:27b")


def is_claude():
    return MODEL.startswith("claude")


def structured(system, prompt, schema):
    """Return an object matching schema (a pydantic model); raises ValidationError if malformed."""
    if is_claude():
        import anthropic

        resp = anthropic.Anthropic().messages.parse(
            model=MODEL,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_format=schema,
        )
        return resp.parsed_output

    import ollama

    resp = ollama.chat(
        model=MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        format=schema.model_json_schema(),
        think=False,
        options={"temperature": 0.3},
    )
    return schema.model_validate_json(resp["message"]["content"])


def stream(prompt):
    """Yield plain text piece by piece (used for grading)."""
    if is_claude():
        import anthropic

        with anthropic.Anthropic().messages.stream(
            model=MODEL,
            max_tokens=16000,
            messages=[{"role": "user", "content": prompt}],
        ) as s:
            yield from s.text_stream
        return

    import ollama

    for part in ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        think=False,
        stream=True,
        options={"temperature": 0.3},
    ):
        yield part["message"]["content"]
