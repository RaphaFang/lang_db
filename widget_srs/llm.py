"""LLM 入口：預設用本機 Ollama 的 Qwen，不用 API key、資料不出電腦。

LANG_LLM_MODEL 可換模型；名稱以 "claude" 開頭時改走 Claude API（需 ANTHROPIC_API_KEY）。
"""

import os

MODEL = os.environ.get("LANG_LLM_MODEL", "qwen3.8:27b")


def is_claude():
    return MODEL.startswith("claude")


def structured(system, prompt, schema):
    """回傳符合 schema（pydantic model）的物件；格式不對會丟 ValidationError。"""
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
    """逐段吐出純文字（批改用）。"""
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
