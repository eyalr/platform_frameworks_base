package com.android.net.module.util.dhcp6;

import android.net.MacAddress;
import java.net.Inet6Address;
import java.net.InetAddress;
import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.HexFormat;

public final class WireReplay {
    private static final HexFormat HEX = HexFormat.of();
    private static final byte[] CLIENT = HEX.parseHex("00030001020000000001");
    private static final byte[] SERVER = HEX.parseHex("00030001020000000002");
    private static final int TRANSACTION = 0x123456;
    private static final int ELAPSED = 0x00a5;
    private static int trackerInforms;
    private static int trackerReplies;

    private static void require(boolean check, String message) {
        if (!check) {
            throw new AssertionError(message);
        }
    }

    private static byte[] bytes(ByteBuffer packet) {
        byte[] output = new byte[packet.remaining()];
        packet.duplicate().get(output);
        return output;
    }

    private static Dhcp6Packet decode(byte[] packet) {
        try {
            return Dhcp6Packet.decode(packet, packet.length);
        } catch (Dhcp6Packet.ParseException e) {
            throw new AssertionError("Production decoder rejected an encoded packet", e);
        }
    }

    static MacAddress clientMac() {
        return MacAddress.fromBytes(HEX.parseHex("020000000001"));
    }

    static Dhcp6AddrRegInformPacket decodeTrackerInform(ByteBuffer packet, Inet6Address source) {
        byte[] payload = bytes(packet);
        require(payload.length == 52, "One IA Address plus client and elapsed options");
        ByteBuffer wire = ByteBuffer.wrap(payload);
        int header = wire.getInt();
        require(header >>> 24 == 36, "ADDR-REG-INFORM type");
        require(wire.getShort() == 1 && wire.getShort() == 10, "Client DUID option");
        byte[] duid = new byte[10];
        wire.get(duid);
        require(Arrays.equals(duid, CLIENT), "Client DUID bytes");
        require(wire.getShort() == 8 && wire.getShort() == 2, "Elapsed time option");
        int elapsed = Short.toUnsignedInt(wire.getShort());
        require(wire.getShort() == 5 && wire.getShort() == 24, "IA Address option");
        byte[] ipv6 = new byte[16];
        wire.get(ipv6);
        require(Arrays.equals(ipv6, source.getAddress()), "IA Address and packet source match");
        long preferred = Integer.toUnsignedLong(wire.getInt());
        long valid = Integer.toUnsignedLong(wire.getInt());
        require(preferred <= valid && !wire.hasRemaining(), "One well-formed IA Address");

        Dhcp6AddrRegInformPacket inform = (Dhcp6AddrRegInformPacket) decode(payload);
        require(inform.getTransactionId() == (header & 0x00ffffff)
                && Arrays.equals(inform.getClientDuid(), CLIENT)
                && inform.mElapsedTime == elapsed
                && inform.mIaAddress.equals(source)
                && Integer.toUnsignedLong((int) inform.mPreferred) == preferred
                && Integer.toUnsignedLong((int) inform.mValid) == valid,
                "Decoded inform matches the raw payload");
        trackerInforms++;
        return inform;
    }

    static Dhcp6AddrRegReplyPacket replyTo(Dhcp6AddrRegInformPacket inform) {
        Dhcp6AddrRegReplyPacket reply = new Dhcp6AddrRegReplyPacket(inform.getTransactionId(),
                inform.getClientDuid(), SERVER, inform.mIaAddress, inform.mPreferred, inform.mValid);
        Dhcp6AddrRegReplyPacket decoded = (Dhcp6AddrRegReplyPacket) decode(bytes(reply.buildPacket()));
        require(Arrays.equals(decoded.getClientDuid(), inform.getClientDuid())
                && Arrays.equals(decoded.getServerDuid(), SERVER)
                && decoded.getTransactionId() == inform.getTransactionId()
                && decoded.mIaAddress.equals(inform.mIaAddress)
                && decoded.mPreferred == inform.mPreferred && decoded.mValid == inform.mValid,
                "Reply retains transaction, addresses, identifiers and lifetimes");
        trackerReplies++;
        return decoded;
    }

    static void printTrackerCounts() {
        System.out.printf("Wire-checked tracker transmissions=%d, encoded/decoded replies=%d%n",
                trackerInforms, trackerReplies);
    }

    public static void main(String[] arguments) throws Exception {
        require(Arrays.equals(Dhcp6Packet.createClientDuid(clientMac()), CLIENT),
                "Production Ethernet DUID-LL generation");
        Inet6Address address = (Inet6Address) InetAddress.getByName("2001:db8::1");
        Dhcp6AddrRegInformPacket inform = new Dhcp6AddrRegInformPacket(
                TRANSACTION, ELAPSED, CLIENT, address, 58, 119);
        byte[] informBytes = bytes(inform.buildPacket());
        String iaAddress = "0005001820010db80000000000000000000000010000003a00000077";
        require(HEX.formatHex(informBytes).equals(
                "241234560001000a000300010200000000010008000200a5" + iaAddress), "Golden inform bytes");
        Dhcp6AddrRegInformPacket decoded = decodeTrackerInform(ByteBuffer.wrap(informBytes), address);
        require(decoded.getTransactionId() == TRANSACTION && decoded.mElapsedTime == ELAPSED
                && decoded.mPreferred == 58 && decoded.mValid == 119, "Golden decoded fields");
        Dhcp6AddrRegReplyPacket reply = replyTo(decoded);
        byte[] replyBytes = bytes(reply.buildPacket());
        require(HEX.formatHex(replyBytes).equals(
                "251234560001000a000300010200000000010002000a00030001020000000002" + iaAddress),
                "Golden reply bytes");

        Dhcp6AddrRegInformPacket boundary = new Dhcp6AddrRegInformPacket(
                0xffffff, 0xffff, CLIENT, address, 0, 0xffffffffL);
        byte[] boundaryBytes = bytes(boundary.buildPacket());
        require(HEX.formatHex(boundaryBytes).equals(
                "24ffffff0001000a0003000102000000000100080002ffff"
                + "0005001820010db800000000000000000000000100000000ffffffff"),
                "Golden 24-bit ID, 16-bit elapsed, and unsigned lifetime boundary");
        try {
            Dhcp6Packet.decode(informBytes, informBytes.length - 1);
            throw new AssertionError("Decoder accepted a truncated IA Address option");
        } catch (Dhcp6Packet.ParseException expected) {
            // The final byte of the valid lifetime was truncated in this fixture.
        }
        System.out.printf("PASS: production inform=%d B, reply=%d B, unsigned wire boundary, "
                + "truncated option rejected%n", informBytes.length, replyBytes.length);
    }
}
