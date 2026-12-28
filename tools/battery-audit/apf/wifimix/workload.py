# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Generate matched Ethernet arrivals and independent AP-awake intervals."""

from dataclasses import dataclass
from random import Random

HOUR_MS = 3_600_000


@dataclass(frozen=True)
class Profile:
    name: str
    load: str
    version: int = 6000
    ram: int = 2048
    routers: int = 1
    mode: str = "ordinary"
    minimum: int = 180


PROFILES = (
    Profile("quiet", "quiet"),
    Profile("no-querier", "quiet", mode="no-querier"),
    Profile("mixed", "mixed"),
    Profile("busy", "busy"),
    Profile("mixed-querier", "mixed", mode="mixed-querier"),
    Profile("capacity", "mixed", routers=10),
    Profile("short-pio", "mixed", mode="short-pio"),
    Profile("short-pio-minimum-off", "mixed", mode="short-pio", minimum=0),
    Profile("full-mld", "mixed", ram=4096),
    Profile("full-mld-v61", "mixed", version=6100, ram=4096),
    Profile("legacy-v4", "mixed", version=4),
)

# Passing traffic independent of firmware feature selection. Directed ND and ARP can
# additionally require host delivery on v4. LAN peers share an AP and arrive in bursts.
PEER_TRAFFIC = (
    "control-arp-to-host", "control-arp-other-host", "control-mdns-ipv4",
    "control-mdns-ipv6", "control-ipv4-multicast", "control-ipv6-multicast",
    "control-ipv6-neighbor-solicitation", "v2-report",
)
UNICAST = ("control-ipv4-unicast", "control-ipv6-unicast")
# Per hour counts. Background awake intervals model locally initiated work. Peer
# unicast bursts model inbound traffic whose start does not require an awake host.
LOAD = {
    "quiet": (8, 6, 16, (350, 2200), (1, 3)),
    "mixed": (38, 65, 100, (500, 7500), (2, 6)),
    "busy": (130, 180, 250, (900, 42000), (3, 10)),
}


def build_timing(profile, seed):
    timing = Random(seed)
    # Router and querier clocks are independent of the host's scheduled application traffic.
    router_clock = Random(seed + 10_001)
    querier_clock = Random(seed + 10_002)
    windows = []
    frames = []

    def add(timestamp, packet):
        if 0 <= timestamp < HOUR_MS:
            frames.append((timestamp, packet))

    local, remote, chatter, active_range, burst_range = LOAD[profile.load]
    for _ in range(local):
        start = timing.randrange(1000, HOUR_MS - active_range[-1])
        stop = start + timing.randint(*active_range)
        windows.append((start, stop))
        for _ in range(timing.randint(*burst_range)):
            add(timing.randint(start + 40, stop - 1), timing.choice(UNICAST))

    for _ in range(remote):
        start = timing.randrange(1000, HOUR_MS)
        for _ in range(timing.randint(*burst_range)):
            add(start + timing.randrange(0, 800), timing.choice(UNICAST))

    for _ in range(chatter):
        start = timing.randrange(1000, HOUR_MS)
        for _ in range(timing.randint(*burst_range)):
            add(start + timing.randrange(0, 430), timing.choice(PEER_TRAFFIC))

    # Occasional externally visible events verify DHCP and EAPOL still reach the AP.
    for packet in ("control-dhcp-for-host", "control-eapol"):
        add(timing.randrange(1000, HOUR_MS), packet)

    spacing = 30_000 if profile.mode == "short-pio" else 200_000
    jitter = 2500 if profile.mode == "short-pio" else 25_000
    for router in range(1, profile.routers + 1):
        phase = router_clock.randrange(1000, spacing)
        for target in range(phase, HOUR_MS, spacing):
            add(target + router_clock.randint(-jitter, jitter), f"ra-{router}")

    phase = querier_clock.randrange(1000, 125_000)
    query_times = range(phase, HOUR_MS, 125_000)
    if profile.mode != "no-querier":
        for at in query_times:
            add(at, "v2-general")
    if profile.mode == "mixed-querier":
        add(query_times[9] + 600, "v1-general")
    return sorted(frames), sorted(windows)
