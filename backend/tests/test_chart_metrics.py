"""Per-run metrics for the customizable charts (app.lab.chart_metrics)."""

from __future__ import annotations

import unittest
from unittest import mock

from app import lab
from app.schemas import BatchAttempt, BatchItem, BatchRun, BatchSummary


def batch(passes: int, items: list[BatchItem], **summary) -> BatchRun:
    return BatchRun(id="E2E-T", configuration_id="c", configuration_name="cfg", architecture="prompt-chaining",
                    mode="pipeline", benchmark_id="finqa", size=len(items), budget_usd=1.0, concurrency=1,
                    passes=passes, status="completed", created_at="2026-12-01T00:00:00+00:00", ran_by="Riley",
                    summary=BatchSummary(**summary), items=items)


def item(i: int, status: str, attempts: list[tuple[str, float]]) -> BatchItem:
    return BatchItem(index=i, task_id=f"t{i}", question="q", status=status,
                     attempts=[BatchAttempt(pass_index=p, status=s, latency_sec=lat) for p, (s, lat) in enumerate(attempts)])


class ChartMetricsTests(unittest.TestCase):
    def setUp(self) -> None:
        for name, value in (("agent_count", lambda _id: 3),):
            p = mock.patch(f"app.batches.{name}", value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(lab, "_usage", lambda b: {"tokens_per_question": 100.0, "llm_calls_per_question": 2.0,
                                                         "tool_calls_per_question": 1.0})
        p.start()
        self.addCleanup(p.stop)

    def test_one_pass_has_no_reliability_figures(self) -> None:
        b = batch(1, [item(0, "passed", [("passed", 2.0)]), item(1, "failed", [("failed", 4.0)]),
                      item(2, "error", [("error", 0.0)])], cost_usd=0.3, pass_all_rate=0.5)
        m = lab.chart_metrics(b)
        self.assertIsNone(m["right_every_pass"])
        self.assertIsNone(m["same_result_every_pass"])
        self.assertAlmostEqual(m["error_rate"], 1 / 3)
        self.assertAlmostEqual(m["cost_per_question_usd"], 0.1)
        self.assertAlmostEqual(m["time_p50_sec"], 3.0)  # errors don't count toward time
        self.assertEqual((m["agents"], m["ran_by"], m["multi_agent"]), (3, "Riley", True))
        self.assertEqual(m["architecture_name"], "Prompt chain")

    def test_repeated_runs_get_reliability(self) -> None:
        b = batch(2, [item(0, "passed", [("passed", 1.0), ("passed", 1.0)]),
                      item(1, "mixed", [("passed", 1.0), ("failed", 1.0)])], cost_usd=0.4, pass_all_rate=0.5)
        m = lab.chart_metrics(b)
        self.assertEqual(m["right_every_pass"], 0.5)
        self.assertEqual(m["same_result_every_pass"], 0.5)


if __name__ == "__main__":
    unittest.main()
