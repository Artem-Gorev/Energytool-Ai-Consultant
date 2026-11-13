import unittest
from types import SimpleNamespace

from backend.agent.model_output import InvalidModelOutput, final_content, parse_object


class ModelOutputTests(unittest.TestCase):
    def test_normalizes_prefix_and_full_json_fence(self):
        body = '{"action":"consult"}'
        for raw in (body, "<think>черновик</think>" + body,
                    "<think>один</think><think>два</think>\n```json\n" + body + "\n```"):
            with self.subTest(raw=raw):
                self.assertEqual(parse_object(raw), {"action": "consult"})

    def test_invalid_thinking_or_json_is_rejected(self):
        for raw in (
            "", "<think>тайна", "<think", "</think>{}", "{}<think>тайна</think>",
            "<think>один<think>два</think>три</think>{}", "<think>тайна</think>",
            "предисловие {}", "{} послесловие", '{"a":1,"a":2}', "[]",
        ):
            with self.subTest(raw=raw), self.assertRaises(InvalidModelOutput):
                parse_object(raw)

    def test_provider_message_uses_only_content(self):
        message = SimpleNamespace(content="{}", reasoning_content="private", reasoning="private")
        self.assertEqual(final_content(message), "{}")
        message.content = None
        with self.assertRaises(InvalidModelOutput):
            final_content(message)


if __name__ == "__main__":
    unittest.main()
