# Host APF compilation

For the one-hour multicast query and prefix lifetime replays, see
[quiet.md](../quiet.md). For the earlier RA and multicast report comparisons, see
[available-space.md](../available-space.md). The commands below reproduce the original
capacity study. All comparisons use [the same compilation helper](replay_compiler.py).

Run with Python 3.10+, JDK 21 and the three Android NetworkStack source trees, including upstream unit tests. This step runs offline.

```sh
python3 -B build-replay.py --output /tmp/apf-fixtures /path/to/upstream /path/to/prior /path/to/work
```

The harness compiles the Java APF generators, counter tracker and APF packet constants directly. It extracts the RA parser, bytecode emission, admission and active Ethernet, ARP, IPv4 and IPv6 prelude verbatim from each `ApfFilter.java`. The host supplies link addresses, policy flags, a fixed clock and the program installation sink. The three compilers load in isolated classloaders in one JVM, so Java's unspecified `Set.of` iteration order is shared for bytecode comparisons. Independent EtherType comparisons may be ordered differently in a separate JVM run.

The profile models an Android 17 dual-stack Wi-Fi station with multicast filtering enabled, MAC `02:00:00:00:00:42`, IPv4 `192.0.2.42/24` and IPv6 `fe80::42`. ARP offload is enabled on v6 and v6.1. The fixture has no other optional offload, keepalive or standby rules. It seeds ten RAs in newest-first order. Two come from upstream's `getProgramForRaSizeEstimation` test. Eight synthetic RAs vary PIO, MTU, RIO and RDNSS options. Packet probes cover duplicates, changed flags, router lifetime withdrawal, lifetime acceptance and filter expiry.

`manifest.tsv` records physical APF RAM, the installable program size clamp, executable budget after counter reserve and clamp, emitted bytecode length and admitted RA count. The reported full-program overestimate uses conservative branch widths and can exceed the executable budget even when the emitted program fits. `packets.tsv` provides the raw Ethernet cases, filter ages and expected verdicts where all ten filters fit. `short-corpus.tsv` holds separate 1,536-byte RAM runs with one and two learned RAs, checking the upstream two-router boundary and byte equality wherever admission is equal.

Add `--budget-sweep` to the command to also check 203 executable budgets from 650 to 3,804 bytes on 4 KiB of physical RAM. The sweep checks that admission stays nondecreasing as budget rises, that work preserves baseline coverage, and that equal admissions produce the same bytecode. The additional sweep bytecode is temporary.
