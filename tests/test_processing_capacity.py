import threading
import time
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from processing_capacity import ProcessingCapacity, CapacityBusy, InsufficientInputSpace


class SharedProcessingCapacityTests(unittest.TestCase):
    def wait_for(self, predicate):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.01)
        self.fail("worker did not reach the expected scheduler state")

    def test_studio_and_converter_are_exclusive_and_fifo(self):
        capacity = ProcessingCapacity()
        order, running, peak = [], 0, 0
        guard = threading.Lock()

        def worker(key, kind):
            nonlocal running, peak
            with capacity.slot(key, kind=kind):
                with guard:
                    running += 1
                    peak = max(peak, running)
                    order.append(key)
                time.sleep(.03)
                with guard:
                    running -= 1

        with capacity.slot("initial", kind="studio"):
            first = threading.Thread(target=worker, args=("converter", "converter"))
            second = threading.Thread(target=worker, args=("studio", "studio"))
            first.start()
            self.wait_for(lambda: capacity.status()["waiting_count"] == 1)
            second.start()
            self.wait_for(lambda: capacity.status()["waiting_count"] == 2)
            self.assertEqual(order, [])
            self.assertEqual(capacity.status()["active"]["job_key"], "initial")
        first.join(3)
        second.join(3)
        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(order, ["converter", "studio"])
        self.assertEqual(peak, 1)
        self.assertEqual(capacity.status()["active_count"], 0)

    def test_waiting_cancellation_does_not_wait_for_owner_or_leak_ticket(self):
        capacity = ProcessingCapacity()
        cancel, stopped = threading.Event(), threading.Event()
        entered = []

        def check():
            if cancel.is_set():
                raise InterruptedError("cancelled")

        def worker():
            try:
                with capacity.slot("cancelled", check_cancelled=check):
                    entered.append(True)
            except InterruptedError:
                stopped.set()

        with capacity.slot("owner"):
            thread = threading.Thread(target=worker)
            thread.start()
            self.wait_for(lambda: capacity.status()["waiting_count"] == 1)
            cancel.set()
            self.assertTrue(stopped.wait(1), "cancellation must work while the owner is still busy")
            self.assertEqual(capacity.status()["waiting_count"], 0)
            self.assertEqual(capacity.status()["active"]["job_key"], "owner")
        thread.join(1)
        self.assertEqual(entered, [])
        with capacity.slot("next"):
            self.assertEqual(capacity.status()["active"]["job_key"], "next")

    def test_failure_releases_slot_and_nested_stages_do_not_deadlock(self):
        capacity = ProcessingCapacity()
        with self.assertRaisesRegex(ValueError, "render failed"):
            with capacity.slot("same"):
                with capacity.slot("same"):
                    self.assertEqual(capacity.status()["active_count"], 1)
                with self.assertRaisesRegex(RuntimeError, "different job"):
                    with capacity.slot("different"):
                        pass
                raise ValueError("render failed")
        with capacity.slot("next"):
            self.assertEqual(capacity.status()["active"]["job_key"], "next")
        self.assertEqual(capacity.status()["waiting_count"], 0)

    def test_active_render_blocks_new_copies_but_allows_own_source_and_zero_byte_links(self):
        capacity = ProcessingCapacity()
        with tempfile.TemporaryDirectory() as directory, capacity.slot("studio:one"):
            with self.assertRaises(CapacityBusy):
                with capacity.input_allocation(directory, 1024, job_key="studio:two"):
                    self.fail("a new source must not consume an active render's disk budget")
            with capacity.input_allocation(directory, 0, job_key="studio:two"):
                self.assertEqual(capacity.status()["receiving_count"], 0)
            with capacity.input_allocation(directory, 1024, job_key="studio:one"):
                self.assertEqual(capacity.status()["receiving_count"], 1)
        self.assertEqual(capacity.status()["receiving_count"], 0)

    def test_receiver_prevents_render_start_until_copy_commits_and_releases_on_error(self):
        capacity = ProcessingCapacity()
        entered = threading.Event()

        def worker():
            with capacity.slot("studio:next"):
                entered.set()

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(OSError, "copy failed"):
                with capacity.input_allocation(directory, 1024, job_key="studio:upload"):
                    thread = threading.Thread(target=worker)
                    thread.start()
                    self.wait_for(lambda: capacity.status()["waiting_count"] == 1)
                    self.assertFalse(entered.is_set())
                    with self.assertRaises(CapacityBusy):
                        with capacity.input_allocation(directory, 1024, job_key="converter:second"):
                            pass
                    raise OSError("copy failed")
            thread.join(2)
            self.assertTrue(entered.is_set())
            self.assertEqual(capacity.status()["receiving_count"], 0)
            with patch("processing_capacity.shutil.disk_usage", return_value=SimpleNamespace(free=1023)):
                with self.assertRaises(InsufficientInputSpace):
                    with capacity.input_allocation(directory, 1024, reserve_bytes=0):
                        pass


if __name__ == "__main__":
    unittest.main()
