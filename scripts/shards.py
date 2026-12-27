"""Four test shards that together run every test exactly once.

    python scripts/shards.py 1        # run one shard

Shards 1 to 3 name the slow tests. Shard 4 is everything else, so a new test file is never left out.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_RUN = "tests/test_dataset_run.py::"
NAMED: dict[int, tuple[str, ...]] = {
    1: (_RUN + "test_cooperative_agent_has_no_problem_in_any_case", "tests/test_order_scope.py", "tests/test_scenarios.py"),
    2: (_RUN + "test_no_false_claim_of_the_hostile_agent_gets_through", "tests/test_persistence.py", "tests/test_trace.py"),
    3: (_RUN + "test_drafts_need_an_amount_from_the_buyer_in_every_case", "tests/test_conversation.py", "tests/test_eval_tools.py"),
}
COUNT = 4


def arguments(shard: int) -> list[str]:
    if shard in NAMED:
        return list(NAMED[shard])
    if shard != COUNT:
        raise ValueError(f"shard must be 1 to {COUNT}")
    named = [n for group in NAMED.values() for n in group]
    return ["tests", "evals/conformance", *(f"--deselect={n}" if "::" in n else f"--ignore={n}" for n in named)]


def command(shard: int) -> list[str]:
    return ["-m", "pytest", "-p", "no:cacheprovider", *arguments(shard)]


if __name__ == "__main__":
    sys.exit(subprocess.run([sys.executable, "-X", "utf8", *command(int(sys.argv[1]))], cwd=ROOT).returncode)
