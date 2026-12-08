"""Ordinary ways a test starts workers: a multiprocessing Pool and Manager, asyncio subprocesses, a shell pipeline."""
import asyncio
import json
import multiprocessing
import subprocess
import sys


def square(number):
    """Return number times itself."""
    return number * number


async def child():
    """Run echo through asyncio and return its output."""
    process = await asyncio.create_subprocess_exec("echo", "hi", stdout=asyncio.subprocess.PIPE)
    output, _ = await process.communicate()
    return output


def manager():
    """Share a dict through a multiprocessing Manager (a server on a unix socket)."""
    with multiprocessing.Manager() as shared:
        found = shared.dict()
        found["a"] = 1
        return dict(found)


WAYS = {
    "pool_fork": lambda: multiprocessing.get_context("fork").Pool(2).map(square, [1, 2]),
    "pool_spawn": lambda: multiprocessing.get_context("spawn").Pool(2).map(square, [1, 2]),
    "pool_forkserver": lambda: multiprocessing.get_context("forkserver").Pool(2).map(square, [1, 2]),
    "manager": manager,
    "asyncio_subprocess": lambda: asyncio.run(child()),
    "shell_pipeline": lambda: subprocess.run("printf 'a\\nb\\n' | sort -r | head -1", shell=True, check=True,
                                             capture_output=True, text=True).stdout,
}


if __name__ == "__main__":
    met = {}
    for name in sys.argv[1:]:
        try:
            WAYS[name]()
            met[name] = "works"
        except Exception as error:  # every failure is a result here
            met[name] = type(error).__name__
    print(json.dumps(met))
