"""Exceptions raised by aiofindpop."""

from __future__ import annotations


class FindPopError(Exception):
    """Base exception for all aiofindpop errors."""


class FindPopConnectionError(FindPopError):
    """The device could not be reached, or the connection broke.

    This is the "device is offline / unplugged / on another network" case: a caller
    should retry later instead of reconfiguring the device.
    """


class FindPopProtocolError(FindPopError):
    """The device answered, but not with what the protocol specifies.

    Raised for non-200 replies, non-JSON bodies, a ``code`` other than 11, and for
    command bodies the firmware would reject (shorter than 3 bytes).
    """
