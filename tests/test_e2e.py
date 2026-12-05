import os
import pytest
from agent_queue.scenarios import CASES, run

pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('name',list(CASES))
def test_scenario(name):
    if os.getenv('RUN_E2E')!='1': pytest.skip('set RUN_E2E=1 in the running lab stack')
    run(name)
