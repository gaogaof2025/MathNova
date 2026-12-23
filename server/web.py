"""Compatibility entry point for python -m server.web."""

from server.interfaces.http.__main__ import run

if __name__ == "__main__":
    run()
