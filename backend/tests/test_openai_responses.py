"""OpenAI reasoning models go through the Responses API, where they can use tools while
reasoning (Chat Completions refuses that: "Function tools with reasoning_effort are not
supported ... use /v1/responses"). Older models stay on Chat Completions."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from app import llm, llm_turn
from app.llm import ToolSpec

CALC = ToolSpec(name="calculator", description="Evaluate arithmetic",
                parameters={"type": "object", "properties": {"expression": {"type": "string"}}})


def usage():
    return SimpleNamespace(input_tokens=10, output_tokens=5, input_tokens_details=SimpleNamespace(cached_tokens=4))


def call_item():
    return SimpleNamespace(type="function_call", call_id="c1", name="calculator", arguments='{"expression": "6*7"}')


def answer(text="42"):
    return SimpleNamespace(output=[SimpleNamespace(type="message")], output_text=text, usage=usage(),
                           status="completed", incomplete_details=None)


class ResponsesRoutingTests(unittest.TestCase):
    def fake_client(self, replies):
        sent = []
        replies = iter(replies)

        def create(**kw):
            sent.append(kw)
            return next(replies)

        client = SimpleNamespace(responses=SimpleNamespace(create=create),
                                 chat=SimpleNamespace(completions=SimpleNamespace(create=mock.Mock(side_effect=AssertionError("chat used")))))
        return client, sent

    def test_tool_loop_uses_responses_without_temperature(self) -> None:
        first = SimpleNamespace(output=[call_item()], output_text="", usage=usage(), status="completed", incomplete_details=None)
        client, sent = self.fake_client([first, answer()])
        with mock.patch.object(llm, "_openai_client", return_value=client), mock.patch.object(llm, "require_provider"):
            out = llm.complete(provider="openai", model="gpt-6-luna", system="s", user="q", tools=[CALC],
                               tool_executor=lambda n, a: "42", max_tool_steps=3)
        self.assertEqual(out.text, "42")
        self.assertEqual([t.name for t in out.tool_calls], ["calculator"])
        self.assertNotIn("temperature", sent[0])
        self.assertEqual(sent[0]["tools"][0]["name"], "calculator")  # flat Responses tool form
        self.assertFalse(sent[0]["store"])
        # The tool result goes back with the model's own output before it
        self.assertEqual(sent[1]["input"][-1], {"type": "function_call_output", "call_id": "c1", "output": "42"})
        self.assertEqual((out.prompt_tokens, out.completion_tokens, out.cache_read_tokens), (20, 10, 8))

    def test_output_limit_is_flagged(self) -> None:
        cut = answer("The FY2024 and F")
        cut.status, cut.incomplete_details = "incomplete", SimpleNamespace(reason="max_output_tokens")
        client, _ = self.fake_client([cut])
        with mock.patch.object(llm, "_openai_client", return_value=client), mock.patch.object(llm, "require_provider"):
            out = llm.complete(provider="openai", model="gpt-6.2-sol", system="s", user="q")
        self.assertTrue(out.cut_off)

    def test_chat_turn_converts_history_and_tools(self) -> None:
        client, sent = self.fake_client([answer("done")])
        history = [
            {"role": "user", "content": "6*7?"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "name": "calculator", "arguments": {"expression": "6*7"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "42"},
        ]
        tools = [{"type": "function", "function": {"name": "calculator", "description": "d", "parameters": {"type": "object"}}}]
        with mock.patch.object(llm_turn, "_openai_client", return_value=client), mock.patch.object(llm_turn, "require_provider"):
            out = llm_turn.chat_turn(provider="openai", model="gpt-6-luna", system="s", messages=history,
                                     tools=tools, trailer="notes")
        self.assertEqual(out.text, "done")
        items = sent[0]["input"]
        self.assertEqual(items[1]["type"], "function_call")
        self.assertEqual(items[2], {"type": "function_call_output", "call_id": "c1", "output": "42"})
        self.assertEqual(items[-1], {"role": "developer", "content": "notes"})
        self.assertEqual(sent[0]["tools"][0]["name"], "calculator")

    def test_older_models_stay_on_chat_completions(self) -> None:
        msg = SimpleNamespace(content="42", tool_calls=None)
        chat = mock.Mock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                                                      usage=None))
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=chat)),
                                 responses=SimpleNamespace(create=mock.Mock(side_effect=AssertionError("responses used"))))
        with mock.patch.object(llm, "_openai_client", return_value=client), mock.patch.object(llm, "require_provider"):
            out = llm.complete(provider="openai", model="gpt-4o-mini", system="s", user="q")
        self.assertEqual(out.text, "42")
        self.assertIn("temperature", chat.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
