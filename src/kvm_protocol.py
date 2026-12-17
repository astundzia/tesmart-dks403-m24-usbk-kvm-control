"""Protocol API for callers importing the original module."""

from kvmcontrol import (
    CONTROL_CHOICES, HEADER, ON_OFF, OUTPUTS, PCS, QUERY_OPCODES,
    control_frame, decode_reply, query_frame,
)
