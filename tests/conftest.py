import pytest

import custom_components.homecanvas  # noqa: F401  (must win over the plugin's test folder)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield
