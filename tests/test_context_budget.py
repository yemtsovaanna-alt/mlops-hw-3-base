import json
import unittest

from context_budget import ContextBudgetExceeded, encode, fit


class ContextBudgetTest(unittest.TestCase):
    def test_priorities_and_tool_pairing(self):
        messages = [{"role": "system", "content": "Инструкция"},
                    {"role": "user", "content": "старый вопрос" * 60},
                    {"role": "assistant", "content": "старый ответ"},
                    {"role": "user", "name": "user_preferences", "content": '["Linux"]'},
                    {"role": "user", "content": "Текущий вопрос"},
                    {"role": "assistant", "tool_calls": [{"id": "s", "function": {"name": "search_knowledge"}}]},
                    {"role": "tool", "tool_call_id": "s", "content": json.dumps({"documents": ["важный", "хвост" * 500]})}]
        payload = {"messages": messages, "tools": [{"name": "search_knowledge"}]}
        body, removed = fit(payload, 600)
        self.assertLessEqual(len(body), 600)
        actual = json.loads(body)["messages"]
        self.assertEqual(actual[:2], [messages[0], messages[4]])
        self.assertEqual(actual[-2], messages[-2])
        self.assertEqual(json.loads(actual[-1]["content"]), {"documents": ["важный"]})
        self.assertEqual(list(removed.values()), [1, 1, 1])
        self.assertEqual(len(messages), 7)

    def test_current_question_cannot_be_trimmed(self):
        payload = {"messages": [{"role": "user", "content": "вопрос"}]}
        self.assertEqual(fit(payload, len(encode(payload)))[0], encode(payload))
        with self.assertRaises(ContextBudgetExceeded):
            fit(payload, len(encode(payload)) - 1)
