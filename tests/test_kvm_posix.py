"""Check native serial settings and readiness with local pseudo-terminals."""

from concurrent.futures import ThreadPoolExecutor
import errno
import os
import select
import time
import unittest

from kvmcontrol import standalone as kvm

if os.name == "posix":
    import fcntl
    import resource
    import termios


@unittest.skipUnless(os.name == "posix", "requires POSIX pseudo-terminals")
class NativeSerialTests(unittest.TestCase):
    def setUp(self):
        self.master, self.slave = os.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, self.slave)
        self.port = os.ttyname(self.slave)

    def test_session_sets_raw_9600_8n1_and_releases_port(self):
        with kvm.serial_session(self.port):
            inputs, outputs, control, local, rx_speed, tx_speed, _ = termios.tcgetattr(self.slave)
            self.assertEqual((inputs, outputs, local), (0, 0, 0))
            self.assertEqual((rx_speed, tx_speed), (termios.B9600, termios.B9600))
            self.assertEqual(control & termios.CSIZE, termios.CS8)
            disabled = termios.PARENB | termios.CSTOPB | termios.CRTSCTS
            self.assertEqual(control & disabled, 0)
            with self.assertRaises(OSError) as busy:
                with kvm.serial_session(self.port):
                    self.fail("A second session acquired the same serial port")
            self.assertEqual(busy.exception.errno, errno.EBUSY)

        # A process can reopen the port immediately after the exclusive session.
        with kvm.serial_session(self.port):
            pass

    def test_read_and_write_descriptor_above_select_limit(self):
        limit = resource.RLIMIT_NOFILE
        soft, hard = resource.getrlimit(limit)
        if soft != resource.RLIM_INFINITY and soft <= 1024:
            if hard != resource.RLIM_INFINITY and hard <= 1024:
                self.skipTest("process descriptor limit does not permit fd 1024")
            resource.setrlimit(limit, (1025, hard))
            self.addCleanup(resource.setrlimit, limit, (soft, hard))
        try:
            high_fd = fcntl.fcntl(self.slave, fcntl.F_DUPFD, 1024)
        except OSError as exc:
            if exc.errno in (errno.EINVAL, errno.EMFILE):
                self.skipTest("process descriptor limit does not permit fd 1024")
            raise
        self.addCleanup(os.close, high_fd)
        kvm._configure_tty(high_fd)
        request = bytes.fromhex("AA BB 82 00 FF E6")
        reply = bytes.fromhex("AA BB 82 01 01 E9")

        def device():
            self.assertTrue(select.select([self.master], [], [], 2)[0], "No request on PTY")
            self.assertEqual(os.read(self.master, len(request)), request)
            os.write(self.master, reply)

        with ThreadPoolExecutor(max_workers=1) as pool:
            response = pool.submit(device)
            kvm._write_frame(high_fd, request, time.monotonic() + 1, lambda: None)
            self.assertEqual(kvm._read_posix_chunk(high_fd, 1), reply)
            response.result()
        self.assertEqual(kvm._read_posix_chunk(high_fd, 0.01), b"")


if __name__ == "__main__":
    unittest.main()
