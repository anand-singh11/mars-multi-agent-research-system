"""Package utility modules should import before API credentials are configured."""

import os
import subprocess
import sys


def test_telemetry_import_does_not_initialize_the_graph_without_credentials():
    environment = os.environ.copy()
    environment.pop("GROQ_API_KEY", None)
    environment.pop("TAVILY_API_KEY", None)
    result = subprocess.run(
        [sys.executable, "-c", "import mars.telemetry"],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    assert result.returncode == 0, result.stderr
