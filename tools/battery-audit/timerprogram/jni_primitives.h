#pragma once

#include <cstdint>

// Linux JNI ABI for primitive-only native methods. The environment and Java
// references are opaque because these functions never dereference either.
struct JNIEnv;
using jobject = void*;
using jclass = jobject;
using jboolean = std::uint8_t;
using jint = std::int32_t;
using jlong = std::int64_t;
