import pytest

from adapters.compose import STATE_ENV, Slice


@pytest.fixture(scope="session", autouse=True)
def no_real_state_dir():
    """Tests never open the state directory a developer has configured."""
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv(STATE_ENV, raising=False)
        yield


@pytest.fixture(scope="session")
def mesh(tmp_path_factory, no_real_state_dir):
    """One running slice, including the external process. Orders are shared: use fresh traces."""
    with Slice(state_dir=tmp_path_factory.mktemp("state")) as s:
        yield s


@pytest.fixture
def ctx(mesh):
    from tests.helpers import SHOP_A
    return mesh.issuer.mint(SHOP_A, actor_id="assistant", role="agent")
