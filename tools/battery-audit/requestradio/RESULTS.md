# Removing repeated network work on Android 17 QPR2

The clearest benefit was finishing a sync once when a reconnect raced its
service callback. The replay completed the same 128 KiB payload with 32 KiB
less transferred. The timing fixtures describe a particular ordering and
amount of work. They give no estimate of how often it happens on a phone.

| Component | Upstream | Previous fork | Candidate |
| --- | --- | --- | --- |
| [SyncManager](../syncreduce/README.md) | 008444ab4b0b | 7ef7671f9597 | This tree |
| [DHCPv4](https://github.com/eyalr/platform_packages_modules_NetworkStack/tree/3461cef04852c760db81cf373c3a6996a401c97c/tools/battery-audit/refreshreduce) | 86761b27ac46 | 61e79586ceb1 | 3461cef04852 |
| [IKE](https://github.com/eyalr/platform_packages_modules_IPsec/tree/11f6a094a9fc07b8e98b402d9a0b8359282aec42/tools/battery-audit/keepalivereduce) | 931e45a1d714 | 3c039a98639c | 11f6a094a9fc |

## Sync replay

The adapter begins at 1 s. On both baselines the reconnect cancels it and the
reposted job starts at 2 s or 20 s. The candidate continues the first transfer.
The table gives mean candidate minus baseline per occurrence. Both baselines
have identical event schedules for these rows. The [model](README.md) uses
5 s of cellular residence and 200 ms of Wi-Fi residence here.

| Reposted job | Background | Radio activations | Active time (ms) | Energy (mJ) |
| --- | --- | ---: | ---: | ---: |
| 2 s | Cellular idle | +0.033 | −458 | −134.02 |
| 2 s | Cellular mixed | +0.027 | −137 | −38.48 |
| 2 s | Wi-Fi | −0.399 | −167 | −18.68 |
| 20 s | Cellular idle | −0.307 | −2,320 | −726.78 |
| 20 s | Cellular mixed | +0.025 | −666 | −197.37 |
| 20 s | Wi-Fi | −0.420 | −171 | −19.24 |

With no background activity, the delayed case goes from two radio activations
to one on both transports. A transfer that overlaps two background bursts can
keep the radio active between them. Avoiding the transfer then increases the
number of separate activations while reducing the time active. Real constraint
and timeout stops, intentional rescheduling and cancellation remain effective.

## Lease refresh and keepalives

* During an in-progress Wi-Fi refresh, all three versions issue seven requests.
  Retiring the old renewal and rebind timers reduces alarm deliveries from
  eight to six, with no radio energy change. Ordinary finite expiry still works.
* When a roam replaces a finite lease with an infinite one, both baselines issue
  four requests and eventually drop the valid lease. The candidate issues one
  and keeps it. It avoids four old alarm deliveries and 1.455 modeled Wi-Fi
  activations on average at 200 ms. The difference in connectivity excludes
  this case from energy comparisons.
* The IKE software replacement race reduces loopback UDP packets from five to
  four against the previous fork on both alarm backends and against upstream
  on the system backend. Three alarms still fire. Upstream's application path
  misses required sends and is excluded from that energy comparison.
  A stale callback at the instant of replacement costs no incremental modeled
  energy. At 2 ms delay the savings are 0.26 mJ on idle cellular, 0.08 mJ on
  mixed cellular and 0.11 mJ on Wi-Fi. A 500 ms stress delay increases those
  savings to 63.36, 18.42 and 13.81 mJ. All nine other cases on each backend
  preserve the prior fork's behavior.

## Regression checks

The 33 cases use 120 paired placements per eligible capture, with DHCPv4 on
Wi-Fi only. The 20 cellular and 21 Wi-Fi captures give 155,160 placements
before repeating the analysis for different tails. Placements on the same
capture are correlated. They carry no workload frequency weighting.

Across all four tail choices, each row below counts matched comparisons of
one scenario and tail, excluding the isolated runs. Each group is cellular
idle, cellular mixed or Wi-Fi. The individual capture rows show sensitivity
that group means can hide.

| Baseline | Comparison | Lower energy | Equal | Higher energy |
| --- | --- | ---: | ---: | ---: |
| Upstream | Group mean | 84 | 248 | 0 |
| Previous fork | Group mean | 72 | 296 | 0 |
| Upstream | Individual capture mean | 990 | 3,572 | 34 |
| Previous fork | Individual capture mean | 834 | 4,230 | 24 |

The largest individual capture mean increase versus the previous fork was
1.18 mJ for delayed sync on UE10 mixed at 10 s. Mean radio activation count
increased in 40 of 368 matched groups against the fork. Full device tests
are needed to check how often the races occur, whether the phone wakes from
suspend, and what energy is actually saved.
