"""Streamlit should render its credential prompt before initializing the graph."""

from streamlit.testing.v1 import AppTest


def test_missing_credentials_show_configuration_prompt_without_startup_error(
    monkeypatch,
):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda: False)

    app_test = AppTest.from_file("app.py").run()

    assert not app_test.exception
    assert any("GROQ_API_KEY is required" in error.value for error in app_test.error)
