/* SPDX-License-Identifier: Apache-2.0
 * Minimal native DSP example. Contract/schema validation occurs in the host.
 * It echoes the single audio bundle envelope; production plugins should use
 * their language's JSON parser for richer controls/metadata/port topologies.
 */
#include "../../../src/obliviousmic/sdk/native_v1.h"
#include <stdlib.h>
#include <string.h>
#include <math.h>

typedef struct { char *manifest; float gain; } gain_instance;
OBMIC_EXPORT uint32_t obmic_abi_version(void) { return 1; }
OBMIC_EXPORT void *obmic_create(const char *manifest, uint64_t size) {
    if (!manifest || !size || size > 1048576) return NULL;
    gain_instance *h = (gain_instance *)calloc(1, sizeof(*h));
    if (!h) return NULL;
    h->manifest = (char *)malloc((size_t)size + 1);
    if (!h->manifest) { free(h); return NULL; }
    memcpy(h->manifest, manifest, (size_t)size); h->manifest[size] = 0;
    h->gain = 1; return h;
}
static int32_t reply(obmic_buffers_v1 *b, const char *json, size_t size) {
    if (size > b->response_capacity) return -2;
    memcpy(b->response, json, size); b->response_size = size; return 0;
}
OBMIC_EXPORT int32_t obmic_call(void *handle, const char *method,
    const char *request, uint64_t size, obmic_buffers_v1 *b) {
    if (!handle || !b || b->abi_version != 1 || b->struct_size != sizeof(*b)) return -1;
    gain_instance *h = (gain_instance *)handle;
    b->response_size = b->output_samples = 0;
    if (!strcmp(method, "describe")) return reply(b, h->manifest, strlen(h->manifest));
    if (!strcmp(method, "prepare") || !strcmp(method, "update_parameters")) {
        /* Requests are bounded UTF-8 JSON, not NUL terminated by contract. */
        char *text = (char *)malloc((size_t)size + 1);
        if (!text) return -3;
        memcpy(text, request, (size_t)size); text[size] = 0;
        char *gain = strstr(text, "\"gain\":");
        if (gain) h->gain = strtof(gain + 7, NULL);
        free(text);
        if (!isfinite(h->gain) || h->gain < 0 || h->gain > 2) return -4;
    }
    if (!strcmp(method, "process")) {
        if (size < 2 || request[0] != '[' || request[size-1] != ']' ||
            b->input_samples > b->output_capacity) return -2;
        for (uint64_t i = 0; i < b->input_samples; ++i) b->output[i] = b->input[i] * h->gain;
        b->output_samples = b->input_samples;
        return reply(b, request + 1, (size_t)size - 2);
    }
    if (!strcmp(method, "report_latency")) {
        const char *latency = "{\"$\":\"Latency\",\"seconds\":{\"$\":\"fraction\",\"n\":0,\"d\":1},\"mode\":\"fixed\",\"content_delay_seconds\":{\"$\":\"fraction\",\"n\":0,\"d\":1}}";
        return reply(b, latency, strlen(latency));
    }
    if (!strcmp(method, "flush")) {
        const char *flush = "{\"$\":\"FlushResult\",\"outputs\":{\"$\":\"bundle\",\"ports\":{}},\"drained\":true}";
        return reply(b, flush, strlen(flush));
    }
    if (!strcmp(method, "start") || !strcmp(method, "prepare") ||
        !strcmp(method, "update_parameters") || !strcmp(method, "reset") || !strcmp(method, "stop"))
        return reply(b, "null", 4);
    return -5;
}
OBMIC_EXPORT void obmic_destroy(void *handle) {
    gain_instance *h = (gain_instance *)handle;
    if (h) { free(h->manifest); free(h); }
}
