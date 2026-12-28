# Copyright 2026 The Android Open Source Project
# SPDX-License-Identifier: Apache-2.0
"""Build a host class from unmodified production APF declarations."""

import re

# Mask Java literals and comments without changing the location of braces or newlines.
_NON_CODE = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
                       re.DOTALL)
_METHODS = (
    "createApfGenerator", "hasDataAccess", "useApfV6Generator", "useApfV61Generator",
    "emitPrologue", "generateArpFilter", "generateIPv4Filter", "generateIPv6Filter",
    "generateV4TcpUdpPortFilter", "getMinForPositiveValue", "getUint16", "getUint32",
    "getUint8", "uint8", "getBEInt32", "ipv4BroadcastAddress", "preloadData",
    "createMdns6PktFromIPv6NextHdrToUdpDport", "createMdns6PktFromEthDstToIPv6FlowLabel",
    "createMdns4PktFromEthDstToIPv4Tos", "estimateMdnsReplyFilterSize",
    "calcMdnsOffloadProgramSizeOverEstimate", "installNewProgram", "processRa",
    "getSolicitedNodeMcastAddressSuffix", "generateNonDadNaTransmit", "generateNsFilter",
    "generateUnicastIpv4PingOffload",
    "enableMldOffload", "createMldV1ReportMessage",
    "createMldPktFromEthSrcToIPv6Vtf", "createMldPktFromIPv6NextHdrToSrc",
    "generateMldV1ReportTransmit", "generateMldV2ReportTransmit", "generateMldFilter",
    "enableIgmpOffload", "enableIgmpReportsMonitor", "createIgmpPktFromEthSrcToIPv4Tos",
    "createIgmpPktFromIPv4IdToSrc", "createIgmpV3ReportPayload", "generateIgmpV3ReportTransmit",
    "generateIgmpV2ReportTransmit", "generateIgmpFilter",
)
_OPTIONAL_METHODS = ("canFilterMldV2Reports", "generateMldV2ReportFilter",
                     "addMldV2ReportFilterIfFits", "canOffloadMldV2GeneralQuery",
                     "generateMldV2GeneralQueryOffload", "replaceHopByHopPassIfFits",
                     "createMldV2ReportPayload", "putMldV2ReportPayload")
_IMPORTS = (
    "static android.net.apf.", "static android.system.OsConstants.",
    "static com.android.net.module.util.NetworkStackConstants.",
    "static com.android.net.module.util.CollectionUtils.concatArrays;",
    "android.annotation.NonNull;", "android.annotation.Nullable;", "android.annotation.ChecksSdkIntAtLeast;",
    "android.util.ArraySet;", "android.util.Log;", "android.stats.connectivity.NetworkQuirkEvent;",
    "android.net.apf.ApfCounterTracker.Counter;",
    "android.net.apf.BaseApfGenerator.IllegalInstructionException;",
    "com.android.internal.annotations.VisibleForTesting;",
    "com.android.modules.utils.build.SdkLevel;",
    "java.net.", "java.nio.", "java.util.",
)


def extract_filter(source, host):
    masked = _NON_CODE.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), source)
    starts = [
        r"^    (?:public|private) (?:static )?class (?:Ra|PacketSection|InvalidRaException)\b",
        r"^    private (?:record|static final class) HopByHopPass\b",
        r"^    (?:(?:public|private) )?(?:static )?[\w<>?\[\]]+ (?:"
        + "|".join((*_METHODS, *_OPTIONAL_METHODS)) + r")\(",
    ]
    blocks = []
    for match in re.finditer("|".join(starts), masked, re.MULTILINE):
        brace = masked.index("{", match.start())
        depth = 0
        for token in re.finditer(r"[{}]", masked[brace:]):
            depth += 1 if token[0] == "{" else -1
            if depth == 0:
                blocks.append(source[match.start():brace + token.end()])
                break
        else:
            raise ValueError(f"Unclosed APF declaration {match[0]}")
    for name in (*_METHODS, "Ra", "PacketSection", "InvalidRaException"):
        if not any(re.search(rf"\b{re.escape(name)}\b", b.split("{", 1)[0]) for b in blocks):
            raise ValueError(f"Production APF declaration not found: {name}")

    constants = [re.search(rf"^    private static final int {name} = [^;]+;",
                           masked, re.MULTILINE)[0]
                 for name in ("FRACTION_OF_LIFETIME_TO_FILTER", "MAX_RAS")]
    for name in ("IPV6_ALL_ROUTERS_ADDRESS", "MLD_V2_REPORT_PREFIX"):
        declaration = re.search(rf"^    private static final byte\[\] {name} =[^;]+;",
                                masked, re.MULTILINE)
        if declaration:
            constants.append(source[declaration.start():declaration.end()])
    for name in ("MLD_V2_GENERAL_QUERY_PREFIX", "MLD_V2_GENERAL_QUERY_LENGTH",
                 "MLD_V2_GENERAL_QUERY_FIXED_CHECKSUM_SUM", "IPV6_LINK_LOCAL_PREFIX"):
        declaration = re.search(rf"^    private static final (?:byte\[\]|int) {name} =[^;]+;",
                                masked, re.MULTILINE)
        if declaration:
            constants.append(source[declaration.start():declaration.end()])
    imports = [
        line for line in source.splitlines()
        if any(line.startswith(f"import {prefix}") for prefix in _IMPORTS)
    ]
    return ("package android.net.apf;\n" + "\n".join(imports) + "\n"
            + host.replace("/* PRODUCTION_DECLARATIONS */", "\n".join(constants) + "\n\n"
                           + "\n\n".join(blocks)))
