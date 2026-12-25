"""Child process for the restart tests: handles one message and dies without cleanup at a chosen point."""

import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "cores")]

from adapters.compose import Slice  # noqa: E402
from adapters.llm.scripted import ScriptedModel  # noqa: E402
from mesh_runtime.quota import Quota  # noqa: E402
from tests.helpers import SECRET, SHOP_A, calls, raw_message, signed  # noqa: E402

TEXT = "order SYN-1001 rosak, refund RM45, call 012-3456789"
DRAFT = {"order_id": "SYN-1001", "amount_minor": 4500, "reason": "damaged"}


def die(*_):
    mesh.returns_guard._proc.kill()  # a machine failure takes the child process too
    mesh.returns_guard._proc.wait()
    os._exit(9)


if __name__ == "__main__":
    point, state = sys.argv[1], Path(sys.argv[2])
    mesh = Slice(state_dir=state)
    script = [die] if point == "before_model" else [calls(("policy.lookup", {"query": "rosak"}), ("refund.draft", DRAFT)), die]
    copilot = mesh.copilot(ScriptedModel(script), quota=Quota({("t-demo", "shop-a"): 9}))
    if point == "after_draft_stored":
        copilot = mesh.copilot(ScriptedModel([lambda m, t: 1 / 0]), quota=Quota({("t-demo", "shop-a"): 9}))
        mesh.journal.append, real = (lambda s, r, k=None: die() if s == "inbox.done" else real(s, r, k)), mesh.journal.append
    mesh.handle(mesh.channel(SHOP_A, SECRET), copilot, *signed(raw_message(TEXT, mid="crash-1")))
