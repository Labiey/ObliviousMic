/* SPDX-License-Identifier: Apache-2.0
 * ObliviousMic C ABI v1. cdecl; little-endian IEEE float32 interleaved PCM.
 * No allocation crosses the ABI: the host owns all buffers, plugin owns handle.
 */
#ifndef OBMIC_NATIVE_V1_H
#define OBMIC_NATIVE_V1_H
#include <stdint.h>
#ifdef _WIN32
#define OBMIC_EXPORT __declspec(dllexport)
#else
#define OBMIC_EXPORT __attribute__((visibility("default")))
#endif
#ifdef __cplusplus
extern "C" {
#endif
typedef struct obmic_buffers_v1 {
    uint32_t struct_size;
    uint32_t abi_version;
    const float *input;
    uint64_t input_samples;
    float *output;
    uint64_t output_capacity;
    char *response;
    uint64_t response_capacity;
    uint64_t response_size;
    uint64_t output_samples;
} obmic_buffers_v1;
OBMIC_EXPORT uint32_t obmic_abi_version(void);
/* config is UTF-8 manifest JSON, counted bytes; return NULL on failure. */
OBMIC_EXPORT void *obmic_create(const char *config, uint64_t config_size);
/* request/response use wire-v1 JSON envelopes, PCM descriptors name sample offsets.
 * Return 0 on success, negative error code otherwise. No pointers may be retained.
 * response_size excludes NUL. output_samples bounds every output descriptor.
 */
OBMIC_EXPORT int32_t obmic_call(void *handle, const char *method,
    const char *request, uint64_t request_size, obmic_buffers_v1 *buffers);
OBMIC_EXPORT void obmic_destroy(void *handle);
#ifdef __cplusplus
}
#endif
#endif
