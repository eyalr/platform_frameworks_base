# Overlapping Android SNTP requests over UDP

The replay runs GNSS's production UTC-injection entry point and the timedetector polling engine against the same `NtpTrustedTime` singleton. A localhost server receives the GNSS request first. It holds the response until the timedetector has observed the empty cache and reached the shared refresh lock. Each request and reply is a 48-byte UDP payload.

| First exchange | Android 17 QPR2 requests / replies | Previous fork | Candidate |
| --- | ---: | ---: | ---: |
| Valid reply | 2 / 2 | 2 / 2 | 1 / 1 |
| Unsynchronized server reply | 2 / 2 | 2 / 2 | 2 / 2 |
| No reply, socket timeout | 2 / 1 | 2 / 1 | 2 / 1 |

The candidate's successful GNSS injection and timedetector suggestion use the same time sample. When the first request fails, GNSS keeps its normal retry delay and timedetector obtains and suggests a sample from the second exchange. The host checks each call's outcome as well as the datagram counts.

## Reproduce

Use Python 3 and JDK 21. The wire sources come from Android 17 QPR2 at `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`. The runner checks the Git blob IDs of `SntpClient.java`, `Duration64.java` and `Timestamp64.java` before compiling their intact source. The first argument can be a checkout or a directory with those files at their repository paths.

```sh
python3 replay_udp.py /path/to/qpr2-wire-sources /path/to/upstream /path/to/previous /path/to/candidate \
  --fixtures /path/to/candidate/tools/battery-audit/ntp --rounds 10
```

The replay compiles each tree's `NtpTrustedTime` implementation and GNSS helper. It reuses the companion NTP replay to extract the timedetector engine and replace Android services at the host boundary. The socket server uses `127.0.0.1` and an ephemeral port. Host network and clock substitutions provide loopback routing and monotonic time. These counts describe real localhost datagrams, with no device, modem, production NTP server, or power measurements.
