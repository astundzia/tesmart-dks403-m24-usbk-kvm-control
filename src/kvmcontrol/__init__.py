"""Python API for the TESmart DKS403-M24-USBK controller."""

# The implementation lives in one file so it can also be copied to a control
# computer and run on its own. Package users can import these names directly.
from .standalone import (
    CONTROL_CHOICES, DESCRIPTIONS, HEADER, ON_OFF, OUTPUTS, PCS, QUERY_OPCODES,
    AmbiguousKVM, Controller, DeliveryUncertain, PortInfo, __version__,
    auto_candidates, control_frame, decode_reply, list_ports, main, query_frame,
    reply_payload, reply_timeout, send_frame, serial_session, watch,
)

__all__ = [
    "CONTROL_CHOICES", "DESCRIPTIONS", "HEADER", "ON_OFF", "OUTPUTS", "PCS",
    "QUERY_OPCODES", "AmbiguousKVM", "Controller", "DeliveryUncertain",
    "PortInfo", "__version__", "auto_candidates", "control_frame",
    "decode_reply", "list_ports", "main", "query_frame", "reply_payload",
    "reply_timeout", "send_frame", "serial_session", "watch",
]
