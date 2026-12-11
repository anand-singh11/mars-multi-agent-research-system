# mars/__init__.py
"""MARS Multi-Agent Research System package."""


__all__ = ["app"]


def __getattr__(name: str):
    if name == "app":
        from mars.graph import app

        return app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
