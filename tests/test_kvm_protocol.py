"""Check the KVM wire format against TESmart's DKS403-M24 command sheet."""

import unittest

from kvmcontrol import control_frame, decode_reply, query_frame
from kvmcontrol.standalone import _check_setting


# Command Code DKS403-M24.xlsx, Sheet1, column C, rows 3–55 and 57–69.
# Select the four-PC variant where TESmart lists more than one frame.
WORKBOOK_REQUESTS = """\
switch 1             | AA BB 03 00 00 68
switch 2             | AA BB 03 00 01 69
switch 3             | AA BB 03 00 02 6A
switch 4             | AA BB 03 00 03 6B
route A 1            | AA BB 03 01 00 69
route A 2            | AA BB 03 01 01 6A
route A 3            | AA BB 03 01 02 6B
route A 4            | AA BB 03 01 03 6C
route B 1            | AA BB 03 02 00 6A
route B 2            | AA BB 03 02 01 6B
route B 3            | AA BB 03 02 02 6C
route B 4            | AA BB 03 02 03 6D
route C 1            | AA BB 03 03 00 6B
route C 2            | AA BB 03 03 01 6C
route C 3            | AA BB 03 03 02 6D
route C 4            | AA BB 03 03 03 6E
switch next          | AA BB 03 FF 00 67
buzzer low           | AA BB 04 00 01 6A
buzzer medium        | AA BB 04 00 02 6B
buzzer high          | AA BB 04 00 03 6C
buzzer off           | AA BB 04 00 00 69
lighting off         | AA BB 05 02 00 6C
lighting basic       | AA BB 05 02 01 6D
lighting flowing     | AA BB 05 02 02 6E
lighting breathing   | AA BB 05 02 03 6F
focus 1              | AA BB 07 00 00 6C
focus 2              | AA BB 07 00 01 6D
focus 3              | AA BB 07 00 02 6E
focus 4              | AA BB 07 00 03 6F
focus next           | AA BB 07 FF 00 6B
compatibility on     | AA BB 08 00 01 6E
compatibility off    | AA BB 08 00 00 6D
network all          | AA BB 09 00 0F 7D
network off          | AA BB 09 00 00 6E
network except-1     | AA BB 09 00 0E 7C
network except-2     | AA BB 09 00 0D 7B
network except-3     | AA BB 09 00 0B 79
network except-4     | AA BB 09 00 07 75
mouse-switch on      | AA BB 0A 00 01 70
mouse-switch off     | AA BB 0A 00 00 6F
fan off              | AA BB 0B 00 00 70
fan auto             | AA BB 0B 00 01 71
fan low              | AA BB 0B 00 02 72
fan high             | AA BB 0B 00 03 73
audio-follow on      | AA BB 0C 00 01 72
audio-follow off     | AA BB 0C 00 00 71
audio 1              | AA BB 0D 00 00 72
audio 2              | AA BB 0D 00 01 73
audio 3              | AA BB 0D 00 02 74
audio 4              | AA BB 0D 00 03 75
audio next           | AA BB 0D FF 00 71
scan on              | AA BB 0F 00 01 75
scan off             | AA BB 0F 00 00 74
query topology       | AA BB 81 00 00 E6
query focus          | AA BB 82 00 FF E6
query routing        | AA BB 83 00 FF E7
query buzzer         | AA BB 84 00 FF E8
query lighting       | AA BB 85 00 FF E9
query mixed          | AA BB 87 00 FF EB
query compatibility  | AA BB 88 00 FF EC
query network        | AA BB 89 00 FF ED
query mouse-switch   | AA BB 8A 00 FF EE
query fan            | AA BB 8B 00 FF EF
query audio-follow   | AA BB 8C 00 FF F0
query audio          | AA BB 8D 00 FF F1
query scan           | AA BB 8F 00 FF F3
"""


class ControlFrameTests(unittest.TestCase):
    def test_all_documented_request_frames(self):
        for vector in WORKBOOK_REQUESTS.splitlines():
            invocation, expected = vector.split("|")
            command, *args = invocation.split()
            with self.subTest(invocation=invocation.strip()):
                if command == "query":
                    actual = query_frame(args[0])
                elif command == "route":
                    output, pc = args
                    actual = control_frame(command, pc, output)
                else:
                    actual = control_frame(command, args[0])
                self.assertEqual(actual, bytes.fromhex(expected))

    def test_rejects_invalid_pc_or_output(self):
        for command, value, output in [
            ("switch", "0", ""), ("focus", "5", ""),
            ("route", "1", "D"), ("route", "next", "A"),
        ]:
            with self.subTest(command=command, value=value, output=output):
                with self.assertRaises(ValueError):
                    control_frame(command, value, output)


class StatusFrameTests(unittest.TestCase):
    def test_setter_readback_uses_correct_query_and_payload_field(self):
        # Lighting and fan return a mode count before their value. Network
        # returns the mask before keyboard focus. Check the whole switch too.
        cases = [
            ("switch", "2", "", {"routing": [1, 1, 2, 1, 3, 1], "focus": [1]}, True),
            ("switch", "2", "", {"routing": [1, 1, 2, 1, 3, 1], "focus": [0]}, False),
            ("switch", "2", "", {"routing": [1, 1, 2, 0, 3, 1], "focus": [1]}, False),
            ("route", "4", "C", {"routing": [3, 3, 1, 0, 2, 1]}, True),
            ("focus", "4", "", {"focus": [3]}, True),
            ("audio", "3", "", {"audio": [2]}, True),
            ("audio-follow", "on", "", {"audio-follow": [1]}, True),
            ("buzzer", "low", "", {"buzzer": [1]}, True),
            ("lighting", "flowing", "", {"lighting": [5, 2]}, True),
            ("compatibility", "on", "", {"compatibility": [1]}, True),
            ("network", "except-2", "", {"network": [13, 2]}, True),
            ("mouse-switch", "off", "", {"mouse-switch": [0]}, True),
            ("fan", "low", "", {"fan": [4, 2]}, True),
            ("scan", "on", "", {"scan": [1]}, True),
        ]
        for command, value, output, observed, expected in cases:
            with self.subTest(command=command, observed=observed):
                read = lambda topic: bytes(observed[topic])
                matched, _ = _check_setting(read, command, control_frame(command, value, output), None)
                self.assertEqual(matched, expected)

    def test_queries_and_example_replies(self):
        cases = [
            ("topology", "AA BB 81 00 00 E6", "AA BB 81 01 43 2A", "0x43"),
            ("focus", "AA BB 82 00 FF E6", "AA BB 82 01 01 E9", "PC2"),
            ("routing", "AA BB 83 00 FF E7", "AA BB 83 06 01 00 02 01 03 00 F5",
             "A=PC1 B=PC2 C=PC1"),
            ("buzzer", "AA BB 84 00 FF E8", "AA BB 84 01 03 ED", "high"),
            ("mixed", "AA BB 87 00 FF EB", "AA BB 87 03 00 00 00 EF", "raw=00 00 00"),
            ("mixed", "AA BB 87 00 FF EB", "AA BB 87 04 01 00 01 02 F4", "focus=PC2 A=PC1 B=PC2 C=PC3"),
            ("network", "AA BB 89 00 FF ED", "AA BB 89 02 02 00 F2", "mask=0x02 focus=PC1"),
            ("fan", "AA BB 8B 00 FF EF", "AA BB 8B 02 04 00 F6", "off"),
        ]
        for topic, request, reply, expected in cases:
            with self.subTest(topic=topic, reply=reply):
                self.assertEqual(query_frame(topic), bytes.fromhex(request))
                self.assertEqual(decode_reply(topic, bytes.fromhex(reply)), expected)

    def test_switch_readback_includes_focus_and_supports_unmixing_next(self):
        read = lambda topic: bytes({"routing": [1, 1, 2, 1, 3, 1], "focus": [0]}[topic])
        matched, desc = _check_setting(read, "switch", control_frame("switch", "2"), None)
        self.assertFalse(matched)
        self.assertIn("focus=PC1", desc)

        unified = lambda topic: bytes({"routing": [1, 1, 2, 1, 3, 1], "focus": [1]}[topic])
        matched, desc = _check_setting(unified, "switch", control_frame("switch", "next"), 1, was_mixed=True)
        self.assertTrue(matched)
        self.assertIn("focus=PC2", desc)
        with self.assertRaises(ValueError):
            _check_setting(unified, "switch", control_frame("switch", "next"), None)

    def test_rejects_corrupt_or_unrelated_status_frames(self):
        cases = [
            ("focus", "", "no reply"),
            ("focus", "AA BB 82 01", "truncated payload"),
            ("focus", "AA BB 82 01 01", "missing checksum"),
            ("focus", "AA BB 82 01 01 E8", "bad checksum"),
            ("focus", "AA BB 8D 01 01 F4", "audio-channel reply to focus query"),
            ("focus", "AA BB 82 01 04 EC", "unknown PC"),
            ("routing", "AA BB 83 06 01 00 02 01 04 00 F6", "unknown output"),
            ("routing", "AA BB 83 06 01 00 02 01 03 04 F9", "unknown PC"),
            ("routing", "AA BB 83 06 01 00 02 01 02 00 F4", "duplicate output"),
        ]
        for topic, reply, reason in cases:
            with self.subTest(reason=reason):
                with self.assertRaises(ValueError):
                    decode_reply(topic, bytes.fromhex(reply))


if __name__ == "__main__":
    unittest.main()
