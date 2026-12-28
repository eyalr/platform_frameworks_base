# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Construct ordinary Ethernet frames and their expected APF results."""

import ipaddress
import struct
from dataclasses import dataclass

OUR_MAC = bytes.fromhex("020000000042")
PEER_MAC = bytes.fromhex("020000000099")
BROADCAST = b"\xff" * 6
OUR_IP = ipaddress.IPv4Address("192.0.2.42").packed
PEER_IP = ipaddress.IPv4Address("192.0.2.99").packed
PEER_IP6 = ipaddress.IPv6Address("fe80::99").packed
ARP = struct.pack("!HHBB", 1, 0x0800, 6, 4)


@dataclass(frozen=True)
class Control:
    name: str
    frame: bytes
    counter: str
    replies: tuple[bytes, ...] = ()


def checksum(data):
    padded = data + b"\0" * (len(data) % 2)
    total = sum(word for (word,) in struct.iter_unpack("!H", padded))
    while total > 0xffff:
        total = (total >> 16) + (total & 0xffff)
    return ~total & 0xffff


def ethernet(destination, ethertype, data, source=PEER_MAC):
    return (destination + source + struct.pack("!H", ethertype) + data).ljust(60, b"\0")


def udp(source, destination, body):
    return struct.pack("!HHHH", source, destination, 8 + len(body), 0) + body


def ipv4_udp(dest_mac, dest_addr, source_port, dest_port, body):
    destination = ipaddress.IPv4Address(dest_addr).packed
    payload = udp(source_port, dest_port, body)
    header = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(payload), 7, 0,
                         64, 17, 0, PEER_IP, destination)
    header = header[:10] + struct.pack("!H", checksum(header)) + header[12:]
    return ethernet(dest_mac, 0x0800, header + payload)


def ipv6(dest_mac, dest_addr, proto, payload, checksum_offset, hop_limit=64):
    destination = ipaddress.IPv6Address(dest_addr).packed
    pseudo_header = PEER_IP6 + destination + struct.pack("!I3xB", len(payload), proto)
    check = checksum(pseudo_header + payload) or 0xffff
    payload = payload[:checksum_offset] + struct.pack("!H", check) + payload[checksum_offset + 2:]
    header = struct.pack("!IHBB16s16s", 6 << 28, len(payload), proto, hop_limit,
                         PEER_IP6, destination)
    return ethernet(dest_mac, 0x86dd, header + payload)


def dhcp_offer(client_mac):
    # BOOTREPLY with an IPv4 offer, client hardware address, cookie and DHCP options.
    bootp = struct.pack("!BBBBIHH", 2, 1, 6, 0, 42, 0, 0x8000)
    bootp += bytes(4) + OUR_IP + PEER_IP + bytes(4)
    bootp += client_mac.ljust(16, b"\0") + bytes(192)
    options = bytes.fromhex("63825363 350102 3604") + PEER_IP
    options += bytes.fromhex("330400000e10 0104ffffff00 ff")
    return ipv4_udp(BROADCAST, "255.255.255.255", 67, 68, bootp + options)


def controls(version):
    request = ARP + struct.pack("!H", 1) + PEER_MAC + PEER_IP + bytes(6)
    reply = ARP + struct.pack("!H", 2) + OUR_MAC + OUR_IP + PEER_MAC + PEER_IP
    if version == 4:
        arp_counter, replies = "PASSED_ARP_REQUEST", ()
    else:
        arp_counter = "DROPPED_ARP_REQUEST_REPLIED"
        replies = (ethernet(PEER_MAC, 0x0806, reply, OUR_MAC),)
    yield Control("control-arp-to-host", ethernet(BROADCAST, 0x0806, request + OUR_IP),
                  arp_counter, replies)
    yield Control("control-arp-other-host", ethernet(BROADCAST, 0x0806, request + PEER_IP),
                  "DROPPED_ARP_OTHER_HOST")
    yield Control("control-dhcp-for-host", dhcp_offer(OUR_MAC), "PASSED_DHCP")
    yield Control("control-dhcp-for-other-host", dhcp_offer(PEER_MAC),
                  "DROPPED_IPV4_BROADCAST_ADDR")
    yield Control("control-ipv4-unicast", ipv4_udp(OUR_MAC, "192.0.2.42", 4242, 4243, b"test"),
                  "PASSED_IPV4_UNICAST")
    yield Control("control-ipv4-multicast",
                  ipv4_udp(bytes.fromhex("01005e00007b"), "224.0.0.123", 4242, 4243, b"test"),
                  "DROPPED_IPV4_MULTICAST")
    yield Control("control-ipv6-unicast",
                  ipv6(OUR_MAC, "fe80::42", 17, udp(4242, 4243, b"test"), 6),
                  "PASSED_IPV6_UNICAST_NON_ICMP")
    yield Control("control-ipv6-multicast",
                  ipv6(bytes.fromhex("333300000123"), "ff02::123", 17, udp(4242, 4243, b"test"), 6),
                  "DROPPED_IPV6_NON_ICMP_MULTICAST")
    yield Control("control-ipv6-router-solicitation",
                  ipv6(bytes.fromhex("333300000002"), "ff02::2", 58, b"\x85" + bytes(7), 2, 255),
                  "DROPPED_IPV6_ROUTER_SOLICITATION")
    ns_mac = bytes.fromhex("3333ff000042")
    neighbor_solicitation = bytes.fromhex("87000000 00000000") + (
        ipaddress.IPv6Address("fe80::42").packed + bytes.fromhex("0101") + PEER_MAC
    )
    yield Control("control-ipv6-neighbor-solicitation",
                  ipv6(ns_mac, "ff02::1:ff00:42", 58, neighbor_solicitation, 2, 255),
                  "PASSED_IPV6_ICMP")
    query = bytes.fromhex("000000000001000000000000") + b"\x05_http\x04_tcp\x05local\0"
    query += struct.pack("!HH", 12, 1)  # PTR, IN
    yield Control("control-mdns-ipv4",
                  ipv4_udp(bytes.fromhex("01005e0000fb"), "224.0.0.251", 5353, 5353, query),
                  "DROPPED_IPV4_MULTICAST")
    yield Control("control-mdns-ipv6",
                  ipv6(bytes.fromhex("3333000000fb"), "ff02::fb", 17, udp(5353, 5353, query), 6),
                  "DROPPED_IPV6_NON_ICMP_MULTICAST")
    yield Control("control-eapol",
                  ethernet(OUR_MAC, 0x888e, bytes.fromhex("02000005 0100000501")),
                  "PASSED_NON_IP_UNICAST")
