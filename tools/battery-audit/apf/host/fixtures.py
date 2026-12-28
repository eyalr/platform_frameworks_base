# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Deterministic Ethernet RAs for host and native interpreter replay."""

import ipaddress
import re
import struct


def ipv6(address):
    return ipaddress.IPv6Address(address).packed


def icmp_checksum(packet):
    # Fixtures use Ethernet and an IPv6 header with no extensions.
    source_and_dest = packet[22:54]
    payload = bytes(packet[54:56]) + b"\0\0" + bytes(packet[58:])
    pseudo_header = source_and_dest + struct.pack("!I3xB", len(payload), 58)
    data = pseudo_header + payload
    if len(data) % 2:
        data += b"\0"
    total = sum(word for (word,) in struct.iter_unpack("!H", data))
    while total >> 16:
        total = (total & 0xffff) + (total >> 16)
    packet[56:58] = struct.pack("!H", ~total & 0xffff)
    return bytes(packet)


def router_advertisement(router):
    mac = bytes((2, 0, 0, 0, 0, router))
    sla = bytes((1, 1)) + mac
    mtu = struct.pack("!BBHI", 5, 1, 0, 1500)
    pio = (struct.pack("!BBBBIII", 3, 4, 64, 0xc0, 3600, 1800, 0)
           + ipv6(f"2001:db8:{router:x}::"))
    rio = struct.pack("!BBBBI", 24, 2, 64, 0, 2400) + ipv6(f"2001:db8:{router:x}:1::")[:8]
    rdnss = struct.pack("!BBHI", 25, 3, 0, 900) + ipv6(f"2001:db8::{router:x}")
    options = (sla + pio, sla + mtu + pio, sla + pio + rio, sla + pio + rdnss)[router % 4]
    body = struct.pack("!BBHBBHII", 134, 0, 0, 64, 0, 1800, 0, 0) + options
    packet = (bytes.fromhex("333300000001") + mac + bytes.fromhex("86dd")
              + struct.pack("!IHBB", 6 << 28, len(body), 58, 255)
              + ipv6(f"fe80::{router:x}") + ipv6("ff02::1") + body)
    return icmp_checksum(bytearray(packet))


def upstream_examples(source_root):
    test = source_root / "tests/unit/src/android/net/apf/ApfFilterTest.kt"
    body = test.read_text(encoding="utf-8").split("private fun getProgramForRaSizeEstimation(", 1)[1]
    result = []
    # RA2 is learned most recently by the upstream regression test.
    for number in (2, 1):
        literal = re.search(rf'val ra{number} = """\s*([\da-fA-F\s]+)"""', body)[1]
        result.append(bytes.fromhex("".join(literal.split())))
    return result


def upstream_test_packet(source_root, test_name, variable):
    test = source_root / "tests/unit/src/android/net/apf/ApfFilterTest.kt"
    body = test.read_text(encoding="utf-8").split(f"fun {test_name}()", 1)[1]
    body = body.split("\n    fun ", 1)[0]
    packet = re.search(rf'(?:val|var) {variable} = """\s*([\da-fA-F\s]+)"""', body)[1]
    return bytes.fromhex("".join(packet.split()))


def write_packets(output, upstream):
    packet_dir = output / "packets"
    packet_dir.mkdir(parents=True, exist_ok=True)
    rows = ["packet\tclass\tage_seconds\texpected_roomy\tpacket_file"]

    def write(name, category, age, verdict, packet):
        path = packet_dir / f"{name}.bin"
        path.write_bytes(packet)
        rows.append(f"{name}\t{category}\t{age}\t{verdict}\t{path.relative_to(output)}")
        return path

    routers = upstream_examples(upstream) + [router_advertisement(i) for i in range(3, 11)]
    learned = []
    for number, packet in enumerate(routers, 1):
        learned.append(write(f"duplicate-ra-{number:02}", "duplicate_ra", 1, "DROP", packet))
        changed = bytearray(packet)
        changed[59] ^= 0x80  # Change the Managed Address Configuration flag.
        write(f"changed-ra-{number:02}", "changed_ra", 1, "PASS", icmp_checksum(changed))
        write(f"expired-ra-{number:02}", "expired_ra", 601, "PASS", packet)

    for description, lifetime, verdict in (
        ("withdrawn", 0, "PASS"),
        ("ignored-below-floor", 59, "DROP"),
        ("minimum-accepted", 60, "PASS"),
        ("decreased", 599, "PASS"),
        ("one-third", 600, "DROP"),
        ("increased", 1801, "PASS"),
    ):
        variant = bytearray(routers[2])
        variant[60:62] = struct.pack("!H", lifetime)
        write(f"lifetime-{description}-03", "duplicate_ra" if verdict == "DROP" else "changed_ra",
              1, verdict, icmp_checksum(variant))
    # RA 03 carries source MAC, PIO and RDNSS options in that order.
    pio_offset = 70 + 8
    rdnss_offset = pio_offset + 32
    changed_prefix = bytearray(routers[2])
    changed_prefix[pio_offset + 16 + 5] ^= 1
    write("changed-prefix-03", "changed_ra", 1, "PASS", icmp_checksum(changed_prefix))
    changed_rdnss = bytearray(routers[2])
    changed_rdnss[rdnss_offset + 8 + 15] ^= 1
    write("changed-rdnss-03", "changed_ra", 1, "PASS", icmp_checksum(changed_rdnss))
    # RA 03 has a 900-second RDNSS lifetime and a 150-second filter lifetime.
    write("expiry-at-boundary-03", "duplicate_ra", 150, "DROP", routers[2])
    write("expiry-past-boundary-03", "expired_ra", 151, "PASS", routers[2])
    (output / "packets.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return learned
