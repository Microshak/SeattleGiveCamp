"""Listing-site drivers, one module each (PRD 47).

Only five sites have a driver in this build: Idealist, VolunteerMatch,
Benevity, GeekWire and Handshake.  Every other listing platform is a tile with
no driver, which the runner reports as a human step — not a silent failure and
not a fake success.
"""

from __future__ import annotations

from typing import Optional

from sgc.channels.base import Driver
from sgc.channels.benevity import BenevityDriver
from sgc.channels.geekwire import GeekWireDriver
from sgc.channels.handshake import HandshakeDriver
from sgc.channels.idealist import IdealistDriver
from sgc.channels.volunteermatch import VolunteerMatchDriver

#: Keyed by ``channels.platform``.  Tests replace an entry with a fake driver.
DRIVERS: dict[str, Driver] = {
    driver.platform: driver
    for driver in (
        IdealistDriver(),
        VolunteerMatchDriver(),
        BenevityDriver(),
        GeekWireDriver(),
        HandshakeDriver(),
    )
}


def driver_for(platform: str) -> Optional[Driver]:
    """The driver for one platform, or ``None`` for a site done by hand."""
    return DRIVERS.get(platform)
