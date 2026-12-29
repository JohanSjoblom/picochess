import asyncio
import os
import subprocess
import sys
import unittest

from picochess import gather_main_tasks, wait_for_shutdown_cleanup
from mainloop import process_queued_event, track_event_task


class TestMainTaskShutdown(unittest.IsolatedAsyncioTestCase):
    async def test_expected_task_cancellation_is_clean_during_shutdown(self):
        shutdown_requested = asyncio.Event()
        shutdown_requested.set()
        task = asyncio.create_task(asyncio.sleep(60))
        task.cancel()

        await gather_main_tasks({task}, shutdown_requested)

    async def test_unexpected_task_cancellation_still_propagates(self):
        shutdown_requested = asyncio.Event()
        task = asyncio.create_task(asyncio.sleep(60))
        task.cancel()

        with self.assertRaises(asyncio.CancelledError):
            await gather_main_tasks({task}, shutdown_requested)

    async def test_application_exception_still_propagates_during_shutdown(self):
        shutdown_requested = asyncio.Event()
        shutdown_requested.set()

        async def fail():
            raise RuntimeError("task failed")

        with self.assertRaisesRegex(RuntimeError, "task failed"):
            await gather_main_tasks({asyncio.create_task(fail())}, shutdown_requested)

    async def test_intentional_shutdown_waits_for_cleanup_completion(self):
        shutdown_requested = asyncio.Event()
        shutdown_complete = asyncio.Event()
        shutdown_requested.set()

        wait_task = asyncio.create_task(wait_for_shutdown_cleanup(shutdown_requested, shutdown_complete))
        await asyncio.sleep(0)
        self.assertFalse(wait_task.done())

        shutdown_complete.set()
        await wait_task

    async def test_normal_task_completion_does_not_wait_for_shutdown_cleanup(self):
        shutdown_requested = asyncio.Event()
        shutdown_complete = asyncio.Event()

        await wait_for_shutdown_cleanup(shutdown_requested, shutdown_complete)

    async def test_tracked_event_task_is_retained_until_completion(self):
        event_tasks = set()
        release_task = asyncio.Event()
        task = asyncio.create_task(release_task.wait())

        track_event_task(task, event_tasks)
        self.assertIn(task, event_tasks)

        release_task.set()
        await task
        await asyncio.sleep(0)
        self.assertNotIn(task, event_tasks)

    async def test_tracked_event_task_exception_is_retrieved_and_logged(self):
        event_tasks = set()

        async def fail():
            raise RuntimeError("event failed")

        with self.assertLogs("picochess", level="ERROR") as captured:
            task = asyncio.create_task(fail())
            track_event_task(task, event_tasks)
            await asyncio.sleep(0)
            await asyncio.sleep(0)

        self.assertNotIn(task, event_tasks)
        self.assertIn("Unhandled exception while processing main event", captured.output[0])

    async def test_queued_event_is_completed_after_handler_finishes(self):
        queue = asyncio.Queue()
        await queue.put("event")
        event = await queue.get()
        release_handler = asyncio.Event()

        async def handle(received_event):
            self.assertEqual(received_event, "event")
            await release_handler.wait()

        task = asyncio.create_task(process_queued_event(event, handle, queue))
        join_task = asyncio.create_task(queue.join())
        await asyncio.sleep(0)
        self.assertFalse(join_task.done())

        release_handler.set()
        await task
        await asyncio.wait_for(join_task, timeout=0.1)

    async def test_failed_queued_event_is_still_completed(self):
        queue = asyncio.Queue()
        await queue.put("event")
        event = await queue.get()

        async def fail(_event):
            raise RuntimeError("event failed")

        with self.assertRaisesRegex(RuntimeError, "event failed"):
            await process_queued_event(event, fail, queue)

        await asyncio.wait_for(queue.join(), timeout=0.1)


class TestEndProcess(unittest.TestCase):
    """The process must end even while a board search thread is still running."""

    def _run_exit(self, worker: str, exit_status: int, worker_timeout: float) -> subprocess.CompletedProcess:
        script = f"""
import asyncio, threading, time
import picochess

def board_search():
    while True:
        time.sleep(0.1)

def mail():
    time.sleep(0.5)
    print("mail sent", flush=True)

async def main():
    picochess.EXIT_WORKER_TIMEOUT = {worker_timeout}
    asyncio.get_running_loop().run_in_executor(None, {worker})
    if {worker} is board_search:
        threading.Thread(target=board_search).start()
    await asyncio.sleep(0.1)
    await picochess.end_process({exit_status})

asyncio.run(main())
"""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return subprocess.run(
            [sys.executable, "-c", script], cwd=root, capture_output=True, text=True, timeout=60, check=False
        )

    def test_exit_does_not_wait_for_a_board_search(self):
        result = self._run_exit("board_search", 0, 0.5)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_restart_does_not_wait_for_a_board_search(self):
        result = self._run_exit("board_search", 75, 30)
        self.assertEqual(75, result.returncode, result.stderr)

    def test_exit_lets_a_short_job_finish(self):
        result = self._run_exit("mail", 0, 30)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("mail sent", result.stdout)
