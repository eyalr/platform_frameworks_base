#include <cstdlib>
#include "jni_primitives.h"
#include <sys/resource.h>
#include <time.h>

namespace {
jlong nanos(const struct timespec& ts) {
    return jlong(ts.tv_sec) * 1'000'000'000 + ts.tv_nsec;
}
jlong nanos(const struct timeval& tv) {
    return jlong(tv.tv_sec) * 1'000'000'000 + jlong(tv.tv_usec) * 1000;
}
}

extern "C" jlong Java_TimerProgramming_bootMillis(JNIEnv*, jclass) {
    struct timespec ts;
    if (clock_gettime(CLOCK_BOOTTIME, &ts) != 0) std::abort();
    return nanos(ts) / 1'000'000;
}

extern "C" jlong Java_TimerProgramming_cpuTime(JNIEnv*, jclass, jint clock) {
    if (clock == 0) {
        struct timespec ts;
        if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts) != 0) std::abort();
        return nanos(ts);
    }
    struct rusage usage;
    if (getrusage(RUSAGE_THREAD, &usage) != 0) std::abort();
    return nanos(clock == 1 ? usage.ru_utime : usage.ru_stime);
}
