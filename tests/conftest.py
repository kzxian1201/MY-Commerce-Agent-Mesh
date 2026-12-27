import pytest

from evals.offline import forbid_network

from adapters.compose import STATE_ENV
from tests.helpers import buyer_ctx, open_slice


forbid_network()  # tests use scripted models and loopback servers only


@pytest.fixture(scope="session", autouse=True)
def no_real_state_dir():
    """Tests never open the state directory a developer has configured."""
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv(STATE_ENV, raising=False)
        yield


@pytest.fixture(scope="session")
def mesh(tmp_path_factory, no_real_state_dir):
    """One running slice, including the external process. Orders are shared: use fresh traces."""
    with open_slice(state_dir=tmp_path_factory.mktemp("state")) as s:
        yield s


@pytest.fixture
def ctx(mesh):
    return buyer_ctx(mesh)
