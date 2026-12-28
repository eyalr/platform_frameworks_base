/*
 * Copyright 2026 The Android Open Source Project
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>

#define accept_packet apfv4__accept_packet
#include "v4/apf_interpreter.h"
#undef accept_packet

// These headers declare firmware hooks with a void* context. The AOSP test
// allocator declares the same ABI with a struct pointer. This adapter calls only
// the interpreter entry points, so hide the unused declarations here.
#define apf_allocate_buffer unused_allocate_buffer
#define apf_transmit_buffer unused_transmit_buffer
#define apf_run apfv6__apf_run
#define apf_version apfv6__apf_version
#include "v6/apf_interpreter.h"
#undef apf_run
#undef apf_version

#define apf_run apfv61__apf_run
#define apf_version apfv61__apf_version
#include "v6.1/apf_interpreter.h"
#undef apf_run
#undef apf_version

#undef apf_allocate_buffer
#undef apf_transmit_buffer
#define apf_allocate_buffer aosp_test_allocate_buffer
#define apf_transmit_buffer aosp_test_transmit_buffer
#include "next/test_buf_allocator.h"
#undef apf_allocate_buffer
#undef apf_transmit_buffer

enum replay_fault {
    FAULT_NONE = 0,
    FAULT_ALLOCATE = 1,
    FAULT_TRANSMIT = 2,
};

uint8_t *apf_allocate_buffer(void *ctx, uint32_t size) {
    if (ctx && *(const uint32_t *)ctx == FAULT_ALLOCATE) return NULL;
    return aosp_test_allocate_buffer(NULL, size);
}

int apf_transmit_buffer(void *ctx, uint8_t *ptr, uint32_t len, uint8_t dscp) {
    if (len && ctx && *(const uint32_t *)ctx == FAULT_TRANSMIT) return -1;
    return aosp_test_transmit_buffer(NULL, ptr, len, dscp);
}

static uint32_t instructions;

void apf_trace_hook(uint32_t pc, const uint32_t *regs, const uint8_t *program,
                    uint32_t program_len, const uint8_t *packet, uint32_t packet_len,
                    const uint32_t *memory, uint32_t memory_len) {
    (void)regs;
    (void)program;
    (void)packet;
    (void)packet_len;
    (void)memory;
    (void)memory_len;
    // v6 can trace its implicit program-exit label. It has no opcode.
    if (pc < program_len) ++instructions;
}

void replay_clear_replies(void) {
    while (head) {
        packet_buffer *reply = head;
        head = reply->next;
        free(reply);
    }
    tail = NULL;
}

int replay_packet(uint32_t version, uint32_t *ram, uint32_t program_len,
                  uint32_t ram_len, const uint8_t *packet, uint32_t packet_len,
                  uint32_t age_ticks, uint32_t fault, uint32_t *instruction_count) {
    replay_clear_replies();
    instructions = 0;
    int verdict = -1;
    // The interpreter passes caller context through to the firmware hooks. Keep the fault
    // scoped to this invocation so the next replay starts with normal allocation and transmit.
    void *ctx = fault == FAULT_NONE ? NULL : &fault;
    if (version == APF_VERSION) {
        verdict = apfv4__accept_packet((uint8_t *)ram, program_len, ram_len,
                                       packet, packet_len, age_ticks >> 14);
    } else if (version == apfv6__apf_version()) {
        verdict = apfv6__apf_run(ctx, ram, program_len, ram_len, packet, packet_len, age_ticks);
    } else if (version == apfv61__apf_version()) {
        verdict = apfv61__apf_run(ctx, ram, program_len, ram_len, packet, packet_len, age_ticks);
    }
    *instruction_count = instructions;
    return verdict;
}

const uint8_t *replay_reply(uint32_t index, uint32_t *len) {
    for (packet_buffer *reply = head; reply; reply = reply->next) {
        // The AOSP test allocator also records the release of buffers never sent.
        if (reply->len == 0) continue;
        if (index-- == 0) {
            *len = reply->len;
            return reply->data;
        }
    }
    return NULL;
}
