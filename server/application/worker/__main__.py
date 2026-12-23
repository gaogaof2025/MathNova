import asyncio

from server.application.worker.runtime import run_worker


if __name__ == "__main__":
    asyncio.run(run_worker())
