import logging
import json
import re
from typing import Protocol


THINK_TAG = re.compile(r"<\s*/?\s*think\b[^<>]*>", re.IGNORECASE)
THINK_MARKER = re.compile(r"<\s*/?\s*think\b", re.IGNORECASE)
THINK_OPEN = re.compile(r"<think>", re.IGNORECASE)
THINK_CLOSE = re.compile(r"</think>", re.IGNORECASE)
JSON_FENCE = re.compile(r"```(?:json)?[^\S\r\n]*\r?\n(.*?)\r?\n```", re.DOTALL | re.IGNORECASE)


class InvalidModelOutput(ValueError):
    pass


class ProviderMessage(Protocol):
    @property
    def content(self) -> str | None: ...


def final_content(message: ProviderMessage) -> str:
    logging.getLogger(__name__).debug("[MODEL_OUTPUT]: final_content")
    if not isinstance(message.content, str) or not message.content.strip():
        raise InvalidModelOutput("missing_content")
    return message.content


def normalize_content(raw: str) -> str:
    logging.getLogger(__name__).debug("[MODEL_OUTPUT]: normalize_content")
    if not isinstance(raw, str):
        raise InvalidModelOutput("missing_content")

    content = raw.strip()
    while opening := THINK_OPEN.match(content):
        closing = THINK_TAG.search(content, opening.end())
        if closing is None or not THINK_CLOSE.fullmatch(closing.group()):
            raise InvalidModelOutput("invalid_thinking_block")
        content = content[closing.end():].lstrip()

    if not content or THINK_MARKER.search(content):
        raise InvalidModelOutput("invalid_final_content")
    return content


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    logging.getLogger(__name__).debug("[MODEL_OUTPUT]: _unique_fields")
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise InvalidModelOutput("duplicate_json_fields")
    return fields


def parse_object(raw: str) -> dict[str, object]:
    logging.getLogger(__name__).debug("[MODEL_OUTPUT]: parse_object")
    content = normalize_content(raw)
    if fenced := JSON_FENCE.fullmatch(content):
        content = fenced.group(1)
    try:
        fields = json.loads(content, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as exc:
        raise InvalidModelOutput("invalid_json") from exc
    if not isinstance(fields, dict):
        raise InvalidModelOutput("expected_json_object")
    return fields


def required_text(value: object) -> str:
    logging.getLogger(__name__).debug("[MODEL_OUTPUT]: required_text")
    if not isinstance(value, str) or not value.strip():
        raise InvalidModelOutput("expected_nonempty_text")

    if THINK_MARKER.search(value):
        raise InvalidModelOutput("unexpected_thinking_tag")
    return value.strip()
