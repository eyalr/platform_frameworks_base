# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Minimal Android framework types and wire constants used by the host compiler."""

NETWORK_CONSTANTS = """
int ETHER_ADDR_LEN = 6, ETHER_SRC_ADDR_OFFSET = 6, ETHER_DST_ADDR_OFFSET = 0;
int ETHER_HEADER_LEN = 14, ETHER_TYPE_WAKE_ON_LAN = 0x0842;
byte[] ETHER_BROADCAST = {-1,-1,-1,-1,-1,-1};
int ICMP_HEADER_LEN = 8, ICMPV6_ECHO_REQUEST_TYPE = 128, ICMPV6_NA_HEADER_LEN = 24;
int ICMPV6_ND_OPTION_SLLA = 1, ICMPV6_ND_OPTION_TLLA = 2, ICMPV6_ND_OPTION_TLLA_LEN = 8;
int ICMPV6_ROUTER_SOLICITATION = 133, ICMPV6_ROUTER_ADVERTISEMENT = 134;
int ICMPV6_NEIGHBOR_SOLICITATION = 135, ICMPV6_NEIGHBOR_ADVERTISEMENT = 136;
int IPV4_ADDR_LEN = 4, IPV4_HEADER_MIN_LEN = 20, IPV4_FLAG_DF = 0x4000;
int IPV4_IGMP_GROUP_RECORD_SIZE = 8, IPV4_IGMP_MIN_SIZE = 8, IPV4_PROTOCOL_IGMP = 2;
int IPV4_IGMP_TYPE_V1_REPORT = 0x12, IPV4_IGMP_TYPE_V2_JOIN_REPORT = 0x16;
int IPV4_IGMP_TYPE_V2_LEAVE_REPORT = 0x17, IPV4_IGMP_TYPE_V3_REPORT = 0x22;
int IPV4_OPTION_LEN_ROUTER_ALERT = 4, IPV4_OPTION_TYPE_ROUTER_ALERT = 0x94;
int IPV6_ADDR_LEN = 16;
java.net.InetAddress IPV4_ADDR_ALL_HOST_MULTICAST = android.net.InetAddresses.parseNumericAddress("224.0.0.1");
java.net.InetAddress IPV6_ADDR_ALL_NODES_MULTICAST = android.net.InetAddresses.parseNumericAddress("ff02::1");
java.net.InetAddress IPV6_ADDR_NODE_LOCAL_ALL_NODES_MULTICAST = android.net.InetAddresses.parseNumericAddress("ff01::1");
java.net.InetAddress IPV6_ADDR_ANY = android.net.InetAddresses.parseNumericAddress("::");
"""

SHIMS = {
    "android.annotation.NonNull": "public @interface NonNull {}",
    "android.annotation.Nullable": "public @interface Nullable {}",
    "android.annotation.Hide": "public @interface Hide {}",
    "android.annotation.ChecksSdkIntAtLeast":
        "public @interface ChecksSdkIntAtLeast { int api(); }",
    "androidx.annotation.NonNull": "public @interface NonNull {}",
    "com.android.internal.annotations.VisibleForTesting":
        "public @interface VisibleForTesting { enum Visibility { PACKAGE } Visibility visibility() default Visibility.PACKAGE; }",
    "com.android.modules.utils.build.SdkLevel": """
        public final class SdkLevel {
            public static boolean isAtLeastV() { return true; }
            public static boolean isAtLeastB() { return true; }
        }""",
    "android.util.ArrayMap": "public class ArrayMap<K,V> extends java.util.LinkedHashMap<K,V> {}",
    "android.util.ArraySet": "public class ArraySet<T> extends java.util.LinkedHashSet<T> {}",
    "android.util.Pair": """
        public class Pair<F,S> {
            public final F first;
            public final S second;
            public Pair(F first, S second) { this.first = first; this.second = second; }
        }""",
    "android.util.SparseArray": """
        public class SparseArray<E> {
            private final java.util.Map<Integer,E> map = new java.util.TreeMap<>();
            public E get(int key) { return map.get(key); }
            public void put(int key, E value) { map.put(key, value); }
            public int size() { return map.size(); }
            public E valueAt(int index) { return new java.util.ArrayList<>(map.values()).get(index); }
        }""",
    "android.util.Log": """
        public final class Log {
            public static void i(String tag, String msg) {}
            public static void e(String tag, String msg) { System.err.println(tag + ": " + msg); }
            public static void e(String tag, String msg, Throwable error) {
                System.err.println(tag + ": " + msg + ": " + error);
            }
            public static void wtf(String tag, String msg) { e(tag, msg); }
            public static void wtf(String tag, String msg, Throwable error) {
                throw new IllegalStateException(msg, error);
            }
        }""",
    "android.net.InetAddresses": """
        public final class InetAddresses {
            public static java.net.InetAddress parseNumericAddress(String address) {
                if (!address.matches("[0-9a-fA-F:.]+")) throw new IllegalArgumentException(address);
                try { return java.net.InetAddress.getByName(address); }
                catch (java.net.UnknownHostException e) { throw new IllegalArgumentException(e); }
            }
        }""",
    "android.stats.connectivity.NetworkQuirkEvent": """
        public enum NetworkQuirkEvent {
            QE_APF_OVER_SIZE_FAILURE, QE_APF_GENERATE_FILTER_EXCEPTION
        }""",
    "android.net.MacAddress": """
        public final class MacAddress {
            private final byte[] bytes;
            public MacAddress(byte[] bytes) { this.bytes = bytes.clone(); }
            public byte[] toByteArray() { return bytes.clone(); }
        }""",
    "com.android.net.module.util.NetworkStackUtils": """
        public final class NetworkStackUtils {
            public static android.net.MacAddress ipv4MulticastToEthernetMulticast(
                    java.net.Inet4Address address) {
                byte[] ipv4 = address.getAddress();
                return new android.net.MacAddress(new byte[] {1, 0, 0x5e,
                        (byte) (ipv4[1] & 0x7f), ipv4[2], ipv4[3]});
            }
            public static android.net.MacAddress ipv6MulticastToEthernetMulticast(
                    java.net.Inet6Address address) {
                byte[] ipv6 = address.getAddress();
                return new android.net.MacAddress(new byte[] {0x33, 0x33,
                        ipv6[12], ipv6[13], ipv6[14], ipv6[15]});
            }
            public static java.net.Inet6Address ipv6AddressToSolicitedNodeMulticast(
                    java.net.Inet6Address address) {
                byte[] group = android.net.InetAddresses.parseNumericAddress("ff02::1:ff00:0")
                        .getAddress();
                System.arraycopy(address.getAddress(), 13, group, 13, 3);
                try {
                    return java.net.Inet6Address.getByAddress(null, group, 0);
                } catch (java.net.UnknownHostException impossible) {
                    throw new AssertionError(impossible);
                }
            }
        }""",
    "android.system.OsConstants": """
        public interface OsConstants {
            int AF_PACKET = 17, ETH_P_ALL = 3, ETH_P_ARP = 0x0806, ETH_P_IP = 0x0800,
                    ETH_P_IPV6 = 0x86dd, ICMP6_ECHO_REPLY = 129, ICMP_ECHO = 8,
                    ICMP_ECHOREPLY = 0, IFA_F_TENTATIVE = 64, IPPROTO_ICMP = 1,
                    IPPROTO_ICMPV6 = 58, IPPROTO_TCP = 6, IPPROTO_UDP = 17,
                    SOCK_NONBLOCK = 2048, SOCK_RAW = 3;
        }""",
    "com.android.net.module.util.NetworkStackConstants":
        "public interface NetworkStackConstants {" + NETWORK_CONSTANTS + "}",
    "com.android.net.module.util.HexDump": """
        public final class HexDump {
            public static String toHexString(byte[] bytes) {
                return toHexString(bytes, 0, bytes.length, false);
            }
            public static String toHexString(byte[] bytes, int begin, int length, boolean lower) {
                java.util.HexFormat format = java.util.HexFormat.of();
                return (lower ? format : format.withUpperCase())
                        .formatHex(bytes, begin, begin + length);
            }
        }""",
    "com.android.net.module.util.CollectionUtils": """
        public final class CollectionUtils {
            public static byte[] concatArrays(byte[]... arrays) {
                java.io.ByteArrayOutputStream output = new java.io.ByteArrayOutputStream();
                for (byte[] array : arrays) output.writeBytes(array);
                return output.toByteArray();
            }
        }""",
}


def write_shims(directory):
    paths = []
    for qualified_name, body in SHIMS.items():
        package, _, name = qualified_name.rpartition(".")
        path = directory.joinpath(*package.split("."), f"{name}.java")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"package {package};\n{body}\n", encoding="utf-8")
        paths.append(path)
    return paths
