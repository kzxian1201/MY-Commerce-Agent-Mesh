"""Release scenarios. They run one by one here, so a failure names its scenario."""

import pytest

from evals import dataset, scenarios


@pytest.mark.parametrize("scenario", dataset.scenarios(), ids=lambda s: s["id"])
def test_scenario(scenario):
    row = scenarios.run_scenario(scenario)
    assert (row["error"], row["problems"]) == (None, [])
