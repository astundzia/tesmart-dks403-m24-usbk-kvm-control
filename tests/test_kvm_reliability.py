"""Test controller recovery with a portable driver simulator and real POSIX PTYs."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import select
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from kvmcontrol import standalone as kvmcontrol


ROUTING = bytes.fromhex("AA BB 83 00 FF E7")
ROUTED_B_TO_3 = bytes.fromhex("AA BB 83 06 01 00 02 02 03 00 F6")
ROUTED_B_TO_2 = bytes.fromhex("AA BB 83 06 01 00 02 01 03 00 F5")
ROUTE_B_TO_3 = bytes.fromhex("AA BB 03 02 02 6C")
FOCUS = bytes.fromhex("AA BB 82 00 FF E6")
FOCUS_PC2 = bytes.fromhex("AA BB 82 01 01 E9")
FOCUS_NEXT = bytes.fromhex("AA BB 07 FF 00 6B")


class PortableRecoveryTests(unittest.TestCase):
    def run_with_driver(self, args, candidates, respond):
        """Keep the CLI, controller and serial session real. Replace the OS driver and clock."""
        requests, opened, closed, read_timeouts = [], [], [], []
        elapsed = 0.0

        def advance(seconds):
            nonlocal elapsed
            self.assertGreaterEqual(seconds, 0)
            elapsed += seconds

        def open_port(port):
            opened.append(port)
            pending = b""

            def write(frame, deadline, mark_started):
                nonlocal pending
                self.assertGreater(deadline, elapsed)
                mark_started()  # After this point an OS error can mean a partial or complete write.
                requests.append((port, frame))
                pending = respond(port, frame) or b""

            def read(timeout):
                nonlocal pending
                read_timeouts.append(timeout)
                result, pending = pending, b""
                if not result:
                    advance(timeout)
                return result

            return lambda: closed.append(port), lambda: None, write, read

        native_open = "_open_windows" if os.name == "nt" else "_open_posix"
        clock = SimpleNamespace(monotonic=lambda: elapsed, sleep=advance)
        out, err = io.StringIO(), io.StringIO()
        with patch.object(kvmcontrol, native_open, side_effect=open_port), \
             patch.object(kvmcontrol, "time", clock), \
             patch.object(kvmcontrol, "auto_candidates", side_effect=candidates), \
             redirect_stdout(out), redirect_stderr(err):
            code = kvmcontrol.main(args)
        self.assertEqual(closed, opened, "each opened session should be released before reconnecting")
        return code, out.getvalue(), err.getvalue(), requests, read_timeouts, elapsed

    def test_uncertain_next_write_is_never_repeated_after_com_renumbering(self):
        old = kvmcontrol.PortInfo("COM7", "FTDI", "adapter-A")
        new = kvmcontrol.PortInfo("COM27", "FTDI", "adapter-A")
        other = kvmcontrol.PortInfo("COM7", "FTDI", "adapter-B")
        focus_pc3 = bytes.fromhex("AA BB 82 01 02 EA")

        for moved in (True, False):
            with self.subTest(kvm_advanced=moved):
                unplugged = False
                empty_scans = 0

                def candidates(*, deadline):
                    nonlocal empty_scans
                    if not unplugged:
                        return [old]
                    if not empty_scans:
                        empty_scans += 1
                        return []
                    return [other, new]  # COM7 now belongs to a different adapter.

                def respond(port, frame):
                    nonlocal unplugged
                    if unplugged:
                        self.assertEqual(port, new.device)
                    if frame == FOCUS_NEXT:
                        self.assertFalse(unplugged, "next was retransmitted after an uncertain write")
                        unplugged = True
                        raise OSError("adapter disconnected during write")
                    if frame == ROUTING:
                        return ROUTED_B_TO_2
                    self.assertEqual(frame, FOCUS)
                    return focus_pc3 if unplugged and moved else FOCUS_PC2

                code, out, err, requests, _, _ = self.run_with_driver(
                    ["--port", "auto", "--deadline", "2", "focus", "next"], candidates, respond
                )
                self.assertEqual(empty_scans, 1)
                self.assertEqual(requests[:3], [(old.device, ROUTING), (old.device, FOCUS), (old.device, FOCUS_NEXT)])
                self.assertEqual(sum(frame == FOCUS_NEXT for _, frame in requests), 1)
                self.assertIn((new.device, FOCUS), requests)
                if moved:
                    self.assertEqual(code, 0, err)
                    self.assertIn("Verified focus next (PC3)", out)
                else:
                    self.assertNotEqual(code, 0)
                    self.assertIn("attempted only once", err)

    def test_originally_duplicated_identity_cannot_redirect_a_retry(self):
        # Discovery clears duplicate identities. Later, just one adapter at a time
        # is attached, so each can appear to have that same "unique" identity.
        original = kvmcontrol.PortInfo("COM7", "FTDI")
        duplicate = kvmcontrol.PortInfo("COM12", "FTDI")
        replacement = kvmcontrol.PortInfo("COM27", "FTDI", "cloned serial")
        stage = "both"
        original_writes = 0

        def candidates(*, deadline):
            if stage == "both":
                return [original, duplicate]
            if stage == "only original":
                return [original._replace(identity="cloned serial")]
            return [replacement]

        def respond(port, frame):
            nonlocal stage, original_writes
            if port == duplicate.device:
                return b""  # The second adapter has no responding KVM yet.
            if frame == ROUTING:
                return ROUTED_B_TO_2
            self.assertEqual(frame, ROUTE_B_TO_3)
            self.assertEqual(port, original.device, "replayed the setter on another physical KVM")
            original_writes += 1
            stage = "only original" if original_writes == 1 else "only replacement"
            raise OSError("disconnected during the write")

        code, _, error, requests, _, _ = self.run_with_driver(
            ["--port", "auto", "--deadline", "3", "--retries", "3", "route", "B", "3"],
            candidates, respond,
        )
        self.assertEqual(code, 1)
        self.assertIn("previously detected KVM adapter (COM7)", error)
        self.assertEqual(original_writes, 2)
        self.assertNotIn(replacement.device, [port for port, _ in requests])

    def test_valid_probe_counts_even_if_the_driver_fails_during_close(self):
        devices = [kvmcontrol.PortInfo("COM7"), kvmcontrol.PortInfo("COM12")]
        controller = kvmcontrol.Controller(kvmcontrol._parse_arguments(["--port", "auto", "status"]))

        @contextmanager
        def session(port, *, deadline):
            yield lambda frame, timeout: ROUTED_B_TO_2
            if port == "COM7":
                raise OSError("driver failed while closing the port")

        with patch.object(kvmcontrol, "auto_candidates", return_value=devices), \
             patch.object(kvmcontrol, "serial_session", session):
            with self.assertRaises(kvmcontrol.AmbiguousKVM):
                controller._choose(time.monotonic() + 1)

    def test_silent_port_caps_long_driver_read_at_operation_deadline(self):
        code, _, err, requests, waits, elapsed = self.run_with_driver(
            ["--port", "COM12", "--deadline", "0.25", "--timeout", "5", "--retries", "10", "query", "focus"],
            lambda **_: self.fail("pinned port should bypass discovery"),
            lambda port, frame: b"",
        )
        self.assertEqual(code, 1)
        self.assertIn("deadline expired", err)
        self.assertEqual(requests, [("COM12", FOCUS)])
        self.assertEqual(waits, [0.25])
        self.assertEqual(elapsed, 0.25)


@unittest.skipUnless(os.name == "posix", "requires POSIX pseudo-terminals")
class ReconnectTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.masters = {}
        self.requests = []

    def adapter(self, name):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        self.masters[master] = name
        return os.ttyname(slave)

    def exercise(self, args, respond, candidates=lambda **_: []):
        """Run the CLI while a device worker answers complete six-byte requests."""
        stop = threading.Event()

        def device():
            buffers = {fd: bytearray() for fd in self.masters}
            while not stop.is_set():
                for fd in select.select(list(self.masters), [], [], 0.02)[0]:
                    buf = buffers[fd]
                    buf.extend(os.read(fd, 256))
                    while len(buf) >= 6:
                        frame = bytes(buf[:6])
                        del buf[:6]
                        name = self.masters[fd]
                        self.requests.append((name, frame))
                        reply = respond(name, frame)
                        if reply:
                            os.write(fd, reply)

        out, err = io.StringIO(), io.StringIO()
        with ThreadPoolExecutor(max_workers=1) as pool:
            worker = pool.submit(device)
            try:
                with patch.dict(os.environ), patch.object(kvmcontrol, "auto_candidates", side_effect=candidates):
                    os.environ.pop("KVM_PORT", None)
                    with redirect_stdout(out), redirect_stderr(err):
                        code = kvmcontrol.main(["--timeout", "0.12", "--deadline", "3", *args])
            finally:
                stop.set()
                worker.result(timeout=1)
        return code, out.getvalue(), err.getvalue()

    def test_watch_reconnects_under_new_name_and_replays_unchanged_status(self):
        before = self.directory / "usb-before"
        before.symlink_to(self.adapter("before"))
        after = self.directory / "usb-after"
        replacement = self.adapter("after")
        offline_polls = set()
        recovered = threading.Event()
        watchdog = time.monotonic() + 3

        def candidates(deadline):
            if recovered.is_set():
                raise KeyboardInterrupt
            if time.monotonic() >= watchdog:
                self.fail("watch did not complete the simulated disconnect/reconnect")
            if before.exists():
                path = before
            else:
                # Keep USB physically absent for two entire watch poll deadlines.
                offline_polls.add(deadline)
                if len(offline_polls) <= 2:
                    return []
                if not after.exists():
                    after.symlink_to(replacement)
                path = after
            return [kvmcontrol.PortInfo(str(path), "USB UART", "ftdi-watch-01")]

        def respond(name, frame):
            if frame == ROUTING:
                return ROUTED_B_TO_2
            self.assertEqual(frame, FOCUS)
            if name == "before":
                before.unlink()
            else:
                recovered.set()
            return FOCUS_PC2

        code, out, err = self.exercise(["--deadline", "0.12", "watch", "--interval", "0.03"],
                                       respond, candidates)
        self.assertEqual(code, 130, err)
        self.assertEqual(err.count("Waiting for KVM"), 1)
        self.assertEqual(err.count("KVM reconnected"), 1)
        self.assertEqual(out.count("A=PC1 B=PC2 C=PC1"), 2)
        self.assertEqual(out.count("focus: PC2"), 2)
        self.assertIn(("before", ROUTING), self.requests)
        self.assertIn(("after", ROUTING), self.requests)

    def test_noisy_data_echo_and_corrupt_frame_before_valid_reply(self):
        port = self.adapter("kvm")

        def respond(_, frame):
            self.assertEqual(frame, FOCUS)
            corrupt = FOCUS_PC2[:-1] + b"\x00"
            return b"\x00\x11\x13\xaa" + frame + ROUTED_B_TO_2 + corrupt + FOCUS_PC2

        code, out, err = self.exercise(["--port", port, "--retries", "0", "query", "focus"], respond)
        self.assertEqual(code, 0, err)
        self.assertIn("focus: PC2", out)
        self.assertEqual(self.requests, [("kvm", FOCUS)])

    def test_global_deadline_caps_a_long_read_and_many_retries(self):
        port = self.adapter("kvm")
        start = time.monotonic()
        code, _, err = self.exercise(
            ["--port", port, "--timeout", "3", "--retries", "10", "--deadline", "0.15", "query", "focus"],
            lambda *_: None,
        )
        elapsed = time.monotonic() - start
        self.assertNotEqual(code, 0)
        self.assertTrue(err.strip())
        self.assertEqual(self.requests, [("kvm", FOCUS)])
        self.assertGreaterEqual(elapsed, 0.1)
        self.assertLess(elapsed, 1.5)

    def test_pinned_symlink_replugged_after_first_request(self):
        link = self.directory / "uart"
        link.symlink_to(self.adapter("unplugged"))
        replacement = self.adapter("replugged")

        def respond(name, frame):
            self.assertEqual(frame, FOCUS)
            if name == "unplugged":
                link.unlink()
                time.sleep(0.03)
                link.symlink_to(replacement)
                return None
            return FOCUS_PC2

        code, output, error = self.exercise(["--port", str(link), "query", "focus"], respond)
        self.assertEqual(code, 0, error)
        self.assertIn("PC2", output)
        self.assertEqual(self.requests, [("unplugged", FOCUS), ("replugged", FOCUS)])

    def test_autodiscovery_follows_adapter_to_a_new_device_path(self):
        old = self.directory / "uart-before"
        old.symlink_to(self.adapter("before"))
        new = self.directory / "uart-after"
        new_device = self.adapter("after")

        def candidates(**_):
            path = old if old.exists() else new
            return [kvmcontrol.PortInfo(str(path), "USB UART", "ftdi-test-01")]

        def respond(name, frame):
            if frame == ROUTING:
                return ROUTED_B_TO_2
            self.assertEqual(frame, FOCUS)
            if name == "before":
                old.unlink()
                new.symlink_to(new_device)
                return None
            return FOCUS_PC2

        code, output, error = self.exercise(["query", "focus"], respond, candidates)
        self.assertEqual(code, 0, error)
        self.assertIn("PC2", output)
        self.assertIn(("before", ROUTING), self.requests)
        self.assertIn(("after", ROUTING), self.requests)
        self.assertIn(("after", FOCUS), self.requests)

    def test_two_verified_candidates_never_receive_a_setter(self):
        paths = [self.adapter(name) for name in ("first", "second")]

        def candidates(**_):
            return [kvmcontrol.PortInfo(path, "USB UART", path) for path in paths]

        def respond(_, frame):
            self.assertEqual(frame, ROUTING)
            return ROUTED_B_TO_2

        code, _, error = self.exercise(["route", "B", "3"], respond, candidates)
        self.assertNotEqual(code, 0)
        self.assertTrue(error.strip())
        self.assertEqual({name for name, _ in self.requests}, {"first", "second"})

    def test_busy_candidate_does_not_redirect_a_switch(self):
        paths = [self.adapter(name) for name in ("busy", "available")]

        def candidates(**_):
            return [kvmcontrol.PortInfo(path) for path in paths]

        def respond(name, frame):
            self.assertEqual((name, frame), ("available", ROUTING))
            return ROUTED_B_TO_2

        with kvmcontrol.serial_session(paths[0]):
            code, _, error = self.exercise(["--deadline", "0.35", "route", "B", "3"], respond, candidates)
        self.assertNotEqual(code, 0)
        self.assertIn("busy or inaccessible", error)
        self.assertIn(("available", ROUTING), self.requests)

    def test_replacement_kvm_between_enumeration_and_open_receives_no_setter(self):
        link = self.directory / "serial"
        link.symlink_to(self.adapter("A"))
        replacement = self.adapter("B")
        replace_on_scan = threading.Event()
        applied = threading.Event()
        identity = "A"

        def candidates(**_):
            nonlocal identity
            snapshot = kvmcontrol.PortInfo(str(link), "USB UART", identity)
            if replace_on_scan.is_set():
                # The OS assigned B the port just after enumeration returned A.
                link.unlink()
                link.symlink_to(replacement)
                identity = "B"
                replace_on_scan.clear()
            return [snapshot]

        def respond(name, frame):
            if name == "B":
                self.assertEqual(frame, ROUTING, "the other KVM must receive only identification probes")
                return ROUTED_B_TO_2
            if frame == ROUTE_B_TO_3:
                applied.set()
                return None
            self.assertEqual(frame, ROUTING)
            if applied.is_set():
                # Lose A's readback so the operation tries to reconnect to its bound adapter.
                replace_on_scan.set()
                return None
            return ROUTED_B_TO_2

        code, _, err = self.exercise(["--deadline", "0.9", "route", "B", "3"], respond, candidates)
        self.assertNotEqual(code, 0)
        self.assertIn("unconfirmed", err.lower())
        self.assertEqual(self.requests.count(("A", ROUTE_B_TO_3)), 1)
        self.assertNotIn(("B", ROUTE_B_TO_3), self.requests)

    def test_watch_recovers_when_only_one_of_two_kvms_remains(self):
        first = kvmcontrol.PortInfo(self.adapter("first"), "USB UART", "A")
        second = kvmcontrol.PortInfo(self.adapter("second"), "USB UART", "B")
        unplugged = threading.Event()
        recovered = threading.Event()
        watchdog = time.monotonic() + 3

        def candidates(**_):
            if recovered.is_set():
                raise KeyboardInterrupt
            if time.monotonic() >= watchdog:
                self.fail("watch did not resume after the second adapter was removed")
            return [first] if unplugged.is_set() else [first, second]

        def respond(name, frame):
            if frame == ROUTING:
                if name == "second":
                    unplugged.set()
                return ROUTED_B_TO_2
            self.assertEqual((name, frame), ("first", FOCUS))
            recovered.set()
            return FOCUS_PC2

        code, out, err = self.exercise(["watch", "--interval", "0.02"], respond, candidates)
        self.assertEqual(code, 130, err)
        self.assertIn("Multiple KVMs", err)
        self.assertEqual(err.count("Waiting for KVM"), 1)
        self.assertEqual(out.count("focus: PC2"), 1)

    def test_applied_route_is_not_replayed_if_first_verification_is_lost(self):
        port = self.adapter("kvm")
        checks, writes = 0, 0

        def respond(_, frame):
            nonlocal checks, writes
            if frame == ROUTE_B_TO_3:
                writes += 1
                return None
            self.assertEqual(frame, ROUTING)
            if not writes:
                return ROUTED_B_TO_2
            checks += 1
            return ROUTED_B_TO_3 if checks > 1 else None

        code, _, error = self.exercise(["--port", port, "route", "B", "3"], respond)
        self.assertEqual(code, 0, error)
        self.assertEqual(self.requests.count(("kvm", ROUTE_B_TO_3)), 1)
        self.assertGreaterEqual(checks, 2)

    def test_stale_routing_requires_a_second_absolute_write(self):
        port = self.adapter("kvm")
        writes = 0

        def respond(_, frame):
            nonlocal writes
            if frame == ROUTE_B_TO_3:
                writes += 1
                return None
            self.assertEqual(frame, ROUTING)
            return ROUTED_B_TO_3 if writes >= 2 else ROUTED_B_TO_2

        code, _, error = self.exercise(["--port", port, "route", "B", "3"], respond)
        self.assertEqual(code, 0, error)
        self.assertEqual(writes, 2)

    def test_reused_port_with_no_kvm_response_receives_only_probes(self):
        link = self.directory / "uart"
        link.symlink_to(self.adapter("kvm"))
        replacement = self.adapter("other")
        sent = False

        def respond(name, frame):
            nonlocal sent
            if name == "other":
                self.assertEqual(frame, ROUTING)
                return None
            if frame == ROUTE_B_TO_3:
                sent = True
                link.unlink()
                link.symlink_to(replacement)
                return None
            self.assertEqual(frame, ROUTING)
            return None if sent else ROUTED_B_TO_2

        code, _, error = self.exercise(["--port", str(link), "route", "B", "3"], respond)
        self.assertNotEqual(code, 0)
        self.assertTrue(error.strip())
        self.assertEqual(self.requests.count(("kvm", ROUTE_B_TO_3)), 1)
        self.assertIn(("other", ROUTING), self.requests)

    def test_next_is_not_replayed_after_lost_readback(self):
        port = self.adapter("kvm")
        writes = 0

        def respond(_, frame):
            nonlocal writes
            if frame == ROUTING:
                return ROUTED_B_TO_2
            if frame == FOCUS_NEXT:
                writes += 1
                return None
            self.assertEqual(frame, FOCUS)
            return FOCUS_PC2 if writes == 0 else None

        code, _, error = self.exercise(["--port", port, "focus", "next"], respond)
        self.assertNotEqual(code, 0)
        self.assertTrue(error.strip())
        self.assertEqual(writes, 1)
        self.assertLess(self.requests.index(("kvm", FOCUS)), self.requests.index(("kvm", FOCUS_NEXT)))
        self.assertEqual(self.requests[-1], ("kvm", FOCUS))


if __name__ == "__main__":
    unittest.main()
