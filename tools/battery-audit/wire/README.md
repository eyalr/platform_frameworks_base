# DHCPv6 address-registration wire check

The host test compiles the unmodified Android 17 QPR2 `Dhcp6Packet`, its message subclasses,
and their option serializers. It checks 18 Connectivity source blobs against
[the manifest](connectivity-blobs.txt). The Android stand-ins cover annotations, logging, and
platform network value types. The DHCPv6 bytes come from the production encoder.

Use Python 3 and JDK 21. Supply a Connectivity checkout at `android17-qpr2-release` with the
listed blobs. The source snapshot used for this run came from the
[AOSP Connectivity mirror](https://github.com/msft-mirror-aosp/platform.packages.modules.Connectivity/tree/android17-qpr2-release).

```sh
python3 tools/battery-audit/wire/replay.py /path/to/packages/modules/Connectivity
python3 tools/battery-audit/wire/replay.py /path/to/packages/modules/Connectivity --radio /path/to/radio
```

The optional `radio` directory contains the `upstream`, `previous`, `timeout`, and `net`
source trees described in the [tracker replay](../addrreg/README.md). The wire runner adapts a
temporary copy of that harness. Each transmission is checked directly as bytes and decoded
before the original tracker assertions inspect it. Synthetic server replies also go through
the production encoder and decoder before delivery to the tracker.

| Check | Observed |
| --- | --- |
| Inform golden packet | 52 bytes, with transaction ID, client DUID, elapsed time, IPv6 address and lifetimes |
| Reply golden packet | 60 bytes, with echoed transaction ID, both DUIDs, IPv6 address and lifetimes |
| Maximum transaction ID, elapsed time and valid lifetime | Correct unsigned bytes at their encoded widths |
| Truncated IA Address option | Production decoder rejected it |
| Four-arm tracker replay | 250,871 informs and 182,600 replies checked in memory |
| Initial and retry traces | All 1,024 paired warm/cold traces matched |

The unsigned maximum test checks the raw payload. The exercised finite lifetime fixtures also
round-trip through the decoder. The test covers DHCPv6 payloads. IPv6 and UDP headers, sockets,
server interoperability, and device energy are outside the fixture.

[Recorded output summary](results.txt). The intervening tracker output matched the full [tracker results](../addrreg/results.txt) byte for byte.
