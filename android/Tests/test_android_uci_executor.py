import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app/src/main/python'))
from android_uci import AndroidTransport, open_oex


class Child:
    def __init__(self):
        self.stopped = threading.Event()
        self.writes = []
    def read(self, fd):
        self.stopped.wait(4)
    def waitForExit(self):
        self.stopped.wait(4)
        return 0
    def writeUtf8(self, value):
        self.writes.append(value)
    def stop(self, force):
        self.stopped.set()


class Protocol:
    def connection_made(self, transport):
        pass
    def process_exited(self):
        pass
    def connection_lost(self, failure):
        pass


class ExecutorTests(unittest.IsolatedAsyncioTestCase):
    async def test_blocking_pipes_do_not_starve_launch_scan_write_and_stop(self):
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=1))
        child = Child()
        transport = AndroidTransport(child, Protocol())
        try:
            await asyncio.sleep(.05)
            self.assertEqual(await asyncio.wait_for(asyncio.to_thread(lambda: "scan"), .5), "scan")
            class Launcher:
                def openOexEngine(self, id):
                    return child
            self.assertIs(await asyncio.wait_for(open_oex(Launcher(), "test-id"), .5), child)
            transport.write(b"uci\n")
            for _ in range(50):
                if child.writes:
                    break
                await asyncio.sleep(.01)
            self.assertEqual(child.writes, ["uci\n"])
        finally:
            transport.close()
            await asyncio.wait_for(transport._tasks[0], 1)
        self.assertTrue(child.stopped.is_set())


if __name__ == "__main__":
    unittest.main()
