#define HOST_TRANSPORT
#include "esp_host.h"
#include "transport.c"

struct esp_tls { size_t read_at; };
typedef enum { DNS_HOLD, DNS_OK, DNS_ERROR } dns_mode_t;
typedef enum { IO_OK, IO_TLS_FAIL, IO_HANDSHAKE_WAIT, IO_LINK_LOST } io_mode_t;

static int64_t clock_ms, cancel_at;
static unsigned dns_calls, tls_opens, plain_opens, socket_closes, writes, reads;
static int64_t read_delay;
static size_t piece;
static bool link_up, have_clock;
static dns_mode_t dns_mode;
static io_mode_t io_mode;
static const char *expected_host;
static const unsigned char *expected_ca;
static const char *expected_auth;
static const char *expected_content;
static const char *expected_key;
static char wire[512];
static char body[DEVICE_BODY_MAX + 1];

int64_t esp_timer_get_time(void) { return clock_ms * 1000; }
bool device_wifi_online(void) { return link_up; }
bool device_wifi_clock_ready(void) { return link_up && have_clock; }

static void dns_reply(uint32_t id, int error)
{
    const dns_answer_t reply = {.id = id, .address = "192.168.2.5", .error = error};
    xQueueOverwrite(dns_answers, &reply);
    atomic_store(&dns_busy, false);
}

static void host_wait(TickType_t ticks)
{
    assert(ticks != portMAX_DELAY);
    clock_ms += ticks;
    if (dns_requests && dns_mode != DNS_HOLD) {
        dns_query_t query;
        if (xQueueReceive(dns_requests, &query, 0) == pdPASS) {
            ++dns_calls;
            dns_reply(query.id, dns_mode == DNS_ERROR ? 1 : 0);
        }
    }
}

int xTaskCreate(void (*function)(void *), const char *name, unsigned stack, void *arg, int priority, void *task)
{
    assert(function == resolver && strcmp(name, "device_dns") == 0 && stack == 4096 && !arg && priority == 3 && !task);
    return pdPASS;
}
int getaddrinfo(const char *host, const char *service, const struct addrinfo *hints, struct addrinfo **result)
{
    (void)host;
    (void)service;
    (void)hints;
    (void)result;
    assert(!"host DNS worker is simulated by host_wait");
    return -1;
}
void freeaddrinfo(struct addrinfo *value) { (void)value; }
uint32_t ntohl(uint32_t value) { return value; }
int inet_pton(int family, const char *input, void *out)
{
    unsigned octets[4];
    char extra;
    assert(family == AF_INET);
    if (sscanf(input, "%u.%u.%u.%u%c", &octets[0], &octets[1], &octets[2], &octets[3], &extra) != 4) { return 0; }
    for (size_t i = 0; i < 4; ++i) { if (octets[i] > 255) { return 0; } }
    ((struct in_addr *)out)->s_addr = octets[0] << 24 | octets[1] << 16 | octets[2] << 8 | octets[3];
    return 1;
}
const char *inet_ntop(int family, const void *address, char *buffer, size_t size)
{
    (void)family;
    (void)address;
    (void)buffer;
    (void)size;
    return NULL;
}
int fcntl(int fd, int cmd, ...) { assert(fd == 4 && cmd == F_SETFL); return 0; }

esp_err_t esp_crt_bundle_attach(void *context) { (void)context; return ESP_OK; }
esp_tls_t *esp_tls_init(void) { return calloc(1, sizeof(esp_tls_t)); }
int esp_tls_conn_new_async(const char *address, int length, int port, const esp_tls_cfg_t *config, esp_tls_t *tls)
{
    assert(tls && !config->is_plain_tcp && config->non_block && config->addr_family == AF_INET);
    assert(config->timeout_ms > 0 && config->timeout_ms <= CONNECT_MAX_MS);
    assert(length == (int)strlen(address) && strcmp(address, "192.168.2.5") == 0 && port == 443);
    assert(strcmp(config->common_name, expected_host) == 0);
    assert(config->cacert_buf == expected_ca);
    assert(config->crt_bundle_attach == (expected_ca ? NULL : esp_crt_bundle_attach));
    ++tls_opens;
    if (io_mode == IO_TLS_FAIL) { return -1; }
    if (io_mode == IO_HANDSHAKE_WAIT) { return 0; }
    return 1;
}
int esp_tls_conn_new_sync(const char *address, int length, int port, const esp_tls_cfg_t *config, esp_tls_t *tls)
{
    assert(tls && length > 0 && address && port == 80 && config->is_plain_tcp && !config->non_block);
    ++plain_opens;
    return 1;
}
esp_err_t esp_tls_get_conn_state(esp_tls_t *tls, esp_tls_conn_state_t *state)
{
    assert(tls);
    *state = ESP_TLS_HANDSHAKE;
    return ESP_OK;
}
esp_err_t esp_tls_get_conn_sockfd(esp_tls_t *tls, int *fd) { assert(tls); *fd = 4; return ESP_OK; }
esp_err_t esp_tls_get_error_handle(esp_tls_t *tls, esp_tls_error_handle_t *handle) { *handle = tls; return ESP_OK; }
esp_err_t esp_tls_get_and_clear_last_error(esp_tls_error_handle_t handle, int *code, int *flags)
{
    assert(handle);
    *code = -9984;
    *flags = 8;
    return ESP_ERR_MBEDTLS_SSL_HANDSHAKE_FAILED;
}
int esp_tls_conn_destroy(esp_tls_t *tls) { ++socket_closes; free(tls); return 0; }
ssize_t esp_tls_conn_write(esp_tls_t *tls, const void *bytes, size_t size)
{
    assert(tls && bytes && size);
    if (!writes && expected_auth) {
        char request[512];
        assert(size < sizeof(request));
        memcpy(request, bytes, size);
        request[size] = 0;
        assert(strstr(request, expected_auth) && !strstr(request, "Cookie:"));
        if (expected_content) { assert(strstr(request, expected_content)); }
        if (expected_key) { assert(strstr(request, expected_key)); }
    }
    ++writes;
    return (ssize_t)size;
}
ssize_t esp_tls_conn_read(esp_tls_t *tls, void *buffer, size_t capacity)
{
    ++reads;
    clock_ms += read_delay;
    if (io_mode == IO_LINK_LOST) { link_up = false; }
    size_t size = strlen(wire) - tls->read_at;
    if (size > piece) { size = piece; }
    if (size > capacity) { size = capacity; }
    memcpy(buffer, wire + tls->read_at, size);
    tls->read_at += size;
    return (ssize_t)size;
}

static bool canceled(void *context)
{
    (void)context;
    return cancel_at >= 0 && clock_ms >= cancel_at;
}

static void response(unsigned code, const char *json)
{
    const int size = snprintf(wire, sizeof(wire),
        "HTTP/1.1 %u Response\r\nContent-Type: application/json\r\nContent-Length: %u\r\n\r\n%s",
        code, (unsigned)strlen(json), json);
    assert(size > 0 && (size_t)size < sizeof(wire));
}

static void reset(void)
{
    clock_ms = 0;
    cancel_at = -1;
    dns_calls = tls_opens = plain_opens = socket_closes = writes = reads = 0;
    read_delay = 0;
    piece = sizeof(wire);
    link_up = have_clock = true;
    dns_mode = DNS_OK;
    io_mode = IO_OK;
    expected_host = "mock.test";
    expected_ca = NULL;
    expected_auth = NULL;
    expected_content = NULL;
    expected_key = NULL;
    response(200, "{\"data\":{},\"requestId\":\"transport\"}");
}

static device_result_t perform(const device_request_t *request)
{
    return device_request(request, body, DEVICE_BODY_MAX, canceled, NULL);
}

static void timeout_and_resolve(void)
{
    reset();
    device_request_t request = {.url = "https://mock.test/", .mode = DEVICE_DEMO_HTTPS, .timeout_ms = 50};
    dns_mode = DNS_HOLD;
    device_result_t result = perform(&request);
    assert(result.status == DEVICE_TIMEOUT && result.elapsed_ms >= 50 && result.elapsed_ms < 62 && !tls_opens);
    dns_query_t late;
    assert(xQueueReceive(dns_requests, &late, 0) == pdPASS);
    dns_reply(late.id, 0);

    cancel_at = clock_ms + 15;
    request.timeout_ms = 200;
    result = perform(&request);
    assert(result.status == DEVICE_CANCELED && !tls_opens && result.elapsed_ms < 30);
    assert(xQueueReceive(dns_requests, &late, 0) == pdPASS);
    dns_reply(late.id, 1);

    cancel_at = -1;
    dns_mode = DNS_OK;
    result = perform(&request);
    assert(result.status == DEVICE_OK && dns_calls == 1 && tls_opens == 1 && socket_closes == 1);
    request.timeout_ms = 10;
    result = perform(&request);
    assert(result.status == DEVICE_TIMEOUT && result.elapsed_ms == 10 && dns_calls == 2 && tls_opens == 1);
    puts("PASS DNS timeout and cancel are bounded, old success and error cannot become the next result");
}

static void tls_and_deadline(void)
{
    reset();
    const unsigned char fake_ca[] = "test certificate pointer";
    device_request_t request = {.url = "https://mock.test/", .mode = DEVICE_DEMO_HTTPS, .timeout_ms = 800,
                                .demo_ca = fake_ca, .demo_ca_size = sizeof(fake_ca)};
    expected_ca = fake_ca;
    io_mode = IO_TLS_FAIL;
    device_result_t result = perform(&request);
    assert(result.status == DEVICE_TLS && result.tls_flags == 8 && result.tls_error == -9984);
    assert(tls_opens == 1 && socket_closes == 1 && !writes && !plain_opens && result.attempts == 1);

    request.demo_ca = NULL;
    request.demo_ca_size = 0;
    expected_ca = NULL;
    io_mode = IO_HANDSHAKE_WAIT;
    request.timeout_ms = 60;
    result = perform(&request);
    assert(result.status == DEVICE_TIMEOUT && socket_closes == 2 && !writes && !plain_opens);
    io_mode = IO_OK;
    piece = 1;
    read_delay = 5;
    result = perform(&request);
    assert(result.status == DEVICE_TIMEOUT && result.elapsed_ms >= 60 && result.elapsed_ms < 65);
    assert(reads > 1 && socket_closes == 3 && result.attempts == 1 && !plain_opens);

    have_clock = false;
    result = perform(&request);
    assert(result.status == DEVICE_CLOCK && socket_closes == 3);
    request.mode = DEVICE_FORMAL_HTTPS;
    result = perform(&request);
    assert(result.status == DEVICE_NOT_AUTHORIZED && socket_closes == 3);
    puts("PASS TLS failure, trust, hostname, clock and authorization gates, trickle deadline and no fallback");
}

static void disconnect_reconnect_and_retries(void)
{
    reset();
    device_request_t request = {.url = "http://192.168.2.5/", .mode = DEVICE_DEMO_HTTP, .method = DEVICE_POST,
                                .body = "{}", .body_size = 2, .timeout_ms = 1500};
    io_mode = IO_LINK_LOST;
    device_result_t result = perform(&request);
    assert(result.status == DEVICE_OUTCOME_UNKNOWN && result.cause == DEVICE_OFFLINE && result.attempts == 1);
    assert(result.sent && plain_opens == 1 && socket_closes == 1 && writes == 2);
    result = perform(&request);
    assert(result.status == DEVICE_OFFLINE && !result.sent && plain_opens == 1);

    link_up = true;
    io_mode = IO_OK;
    request.method = DEVICE_GET;
    result = perform(&request);
    assert(result.status == DEVICE_OK && plain_opens == 2 && socket_closes == 2);
    cancel_at = clock_ms + 10;
    read_delay = 10;
    result = perform(&request);
    assert(result.status == DEVICE_CANCELED && result.body_size == 0 && socket_closes == 3);

    cancel_at = -1;
    read_delay = 0;
    response(503, "{\"error\":{\"code\":\"DEPENDENCY_UNAVAILABLE\",\"message\":\"down\",\"retryable\":true},\"requestId\":\"r\"}");
    result = perform(&request);
    assert(result.status == DEVICE_UNAVAILABLE && result.attempts == 2 && plain_opens == 5 && socket_closes == 5);
    request.method = DEVICE_POST;
    result = perform(&request);
    assert(result.status == DEVICE_OUTCOME_UNKNOWN && result.cause == DEVICE_UNAVAILABLE && result.attempts == 1);
    assert(plain_opens == 6 && socket_closes == 6);
    puts("PASS disconnect preserves write ambiguity, recovered link serves new reads, late cancel discards data, reads retry once");
}

static unsigned stream_header_calls, stream_body_calls;

static device_status_t accept_image(unsigned status, const char *mime, uint64_t length, void *context)
{
    (void)context;
    assert(status == 200 && strcmp(mime, "image/jpeg") == 0 && length == 3);
    assert(!stream_body_calls);
    ++stream_header_calls;
    return DEVICE_OK;
}

static bool accept_bytes(const void *bytes, size_t size, void *context)
{
    (void)context;
    assert(bytes && size && stream_header_calls == 1);
    ++stream_body_calls;
    return true;
}

static void streamed_response(void)
{
    reset();
    stream_header_calls = stream_body_calls = 0;
    strcpy(wire, "HTTP/1.1 200 OK\r\nContent-Type: IMAGE/JPEG\r\nContent-Length: 3\r\n\r\nabc");
    device_request_t request = {
        .url = "https://192.168.2.5/image", .mode = DEVICE_DEMO_HTTPS,
        .method = DEVICE_GET, .kind = DEVICE_STREAM_RESPONSE, .timeout_ms = 1500,
        .stream = accept_bytes, .stream_headers = accept_image, .stream_limit = 65536,
    };
    expected_host = "192.168.2.5";
    device_result_t result = device_request(&request, NULL, 0, canceled, NULL);
    assert(result.status == DEVICE_OK && result.attempts == 1 && result.body_size == 3);
    assert(stream_header_calls == 1 && stream_body_calls == 1 && socket_closes == 1);
    stream_header_calls = stream_body_calls = 0;
    piece = 1;
    read_delay = 5;
    cancel_at = clock_ms + 10;
    result = device_request(&request, NULL, 0, canceled, NULL);
    assert(result.status == DEVICE_CANCELED && result.attempts == 1 && socket_closes == 2);
    assert(!stream_header_calls && !stream_body_calls);

    /* First read includes headers and one byte, then cancel before feeding the
     * remaining two bytes. Neither stream callback may run again after return. */
    stream_header_calls = stream_body_calls = 0;
    piece = (size_t)(strstr(wire, "\r\n\r\n") - wire) + 5;
    read_delay = 5;
    cancel_at = clock_ms + 10;
    result = device_request(&request, NULL, 0, canceled, NULL);
    assert(result.status == DEVICE_CANCELED && result.attempts == 1 && socket_closes == 3);
    assert(stream_header_calls == 1 && stream_body_calls == 1 && result.body_size == 1);

    stream_header_calls = stream_body_calls = 0;
    piece = sizeof(wire);
    read_delay = 0;
    cancel_at = -1;
    result = device_request(&request, NULL, 0, canceled, NULL);
    assert(result.status == DEVICE_OK && result.body_size == 3 && result.attempts == 1);
    assert(stream_header_calls == 1 && stream_body_calls == 1 && socket_closes == 4);
    request.kind = DEVICE_JSON_RESPONSE;
    result = perform(&request);
    assert(result.status == DEVICE_INVALID && socket_closes == 4);
    puts("PASS streamed request owns callback lifecycle, cancellation and zero retries");
}

static void isolated_contract(void)
{
    reset();
    const unsigned char pem[] = "fixture CA";
    const char synthetic_bearer[] = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";
    device_request_t request = {
        .url = "https://192.168.2.5/api/v1/devices/me/assignment",
        .mode = DEVICE_ISOLATED_HTTPS, .method = DEVICE_GET, .kind = DEVICE_JSON_RESPONSE,
        .bearer = synthetic_bearer, .demo_ca = pem, .demo_ca_size = sizeof(pem),
        .timeout_ms = 3000, .deadline_ms = 2999,
    };
    expected_host = "192.168.2.5";
    expected_ca = pem;
    expected_auth = "Authorization: Bearer AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA\r\n";
    /* Backend bearer/error bodies are handed to H11's endpoint-specific parser. */
    strcpy(wire, "HTTP/1.1 429 Too Many Requests\r\nContent-Type: application/json\r\n"
                 "Cache-Control: private, no-store\r\nRetry-After: 429496729600\r\n"
                 "Content-Length: 2\r\n\r\n{}");
    device_result_t result = perform(&request);
    assert(result.contract_complete && result.http_status == 429 && result.has_retry_after &&
           result.retry_after_seconds == UINT32_MAX && result.attempts == 1);
    strcpy(wire, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}");
    assert(!perform(&request).contract_complete);
    strcpy(wire, "HTTP/1.1 302 Redirect\r\nContent-Type: application/json\r\n"
                 "Cache-Control: private, no-store\r\nContent-Length: 2\r\n\r\n{}");
    assert(!perform(&request).contract_complete);
    strcpy(wire, "HTTP/1.1 429 Failed\r\nContent-Type: application/json\r\n"
                 "Cache-Control: private, no-store\r\nRetry-After: 4.5\r\nContent-Length: 2\r\n\r\n{}");
    assert(!perform(&request).contract_complete);
    request.url = "https://192.168.2.5/api/v1/devices/me/assignment?unexpected=1";
    assert(perform(&request).status == DEVICE_INVALID);
    request.url = "http://192.168.2.5/api/v1/devices/me/assignment";
    assert(perform(&request).status == DEVICE_INVALID);
    request.url = "https://203.0.113.1/api/v1/devices/me/assignment";
    assert(perform(&request).status == DEVICE_INVALID);
    request.url = "https://192.168.2.5/api/v1/devices/pairings/claim";
    request.method = DEVICE_POST;
    request.body = "{}";
    request.body_size = 2;
    assert(perform(&request).status == DEVICE_INVALID);
    request.bearer = NULL;
    clock_ms = 1;
    request.deadline_ms = clock_ms;
    result = perform(&request);
    assert(result.status == DEVICE_TIMEOUT && !result.contract_complete && plain_opens == 0);
    request = (device_request_t){
        .url = "https://192.168.2.5/api/v1/devices/me/media/visit_1",
        .mode = DEVICE_ISOLATED_HTTPS, .method = DEVICE_GET, .kind = DEVICE_STREAM_RESPONSE,
        .bearer = synthetic_bearer, .demo_ca = pem, .demo_ca_size = sizeof(pem),
        .stream = accept_bytes, .stream_headers = accept_image, .stream_limit = 65536,
        .timeout_ms = 3000, .deadline_ms = 2999,
    };
    stream_header_calls = stream_body_calls = 0;
    strcpy(wire, "HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\n"
                 "Cache-Control: private, no-store\r\nContent-Length: 3\r\n\r\nabc");
    assert(perform(&request).status == DEVICE_HTTP_PROTOCOL && !stream_header_calls && !stream_body_calls);
    strcpy(wire, "HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\n"
                 "Cache-Control: private, no-store\r\nX-Content-Type-Options: nosniff\r\n"
                 "Content-Length: 3\r\n\r\nabc");
    assert(perform(&request).status == DEVICE_OK && stream_body_calls == 1);
    request.url = "https://192.168.2.5/api/v1/devices/me/media/https%3a";
    assert(perform(&request).status == DEVICE_INVALID);
    request.url = "https://192.168.2.5/api/v1/devices/me/media/visit_1";
    request.stream_limit = 65537;
    assert(perform(&request).status == DEVICE_INVALID);
    puts("PASS H11 isolated allowlist, TLS, bearer scope, HTTP headers and deadline");
}

static bool upload_fixture(void *context, void *dest, size_t capacity, size_t *written)
{
    size_t *remaining = context;
    assert(capacity && capacity <= 1024 && *remaining >= capacity);
    memset(dest, 7, capacity);
    *written = capacity;
    *remaining -= capacity;
    return true;
}

static bool upload_abort(void *context, void *dest, size_t capacity, size_t *written)
{
    (void)context; (void)dest; (void)capacity;
    *written = 0;
    return false;
}

static device_status_t accept_audio(unsigned status, const char *mime, uint64_t length, void *context)
{
    (void)context;
    assert(status == 200 && strcmp(mime, "audio/wav") == 0 && length == 3);
    ++stream_header_calls;
    return DEVICE_OK;
}

static void isolated_voice(void)
{
    reset();
    const unsigned char pem[] = "fixture CA";
    const char bearer[] = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";
    size_t remaining = 3500;
    device_request_t request = {
        .url = "https://192.168.2.5/api/v1/devices/me/voice/transcriptions",
        .mode = DEVICE_ISOLATED_HTTPS, .method = DEVICE_POST,
        .voice_contract = true, .bearer = bearer, .demo_ca = pem, .demo_ca_size = sizeof(pem),
        .timeout_ms = 3000, .deadline_ms = 2999,
        .body_size = 3500, .idempotency_key = "original-01",
        .multipart_boundary = "ZhiyaBoundary", .upload_read = upload_fixture,
        .upload_context = &remaining,
    };
    expected_host = "192.168.2.5";
    expected_ca = pem;
    expected_auth = "Authorization: Bearer AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA\r\n";
    expected_content = "Content-Type: multipart/form-data; boundary=ZhiyaBoundary\r\nContent-Length: 3500\r\n";
    expected_key = "Idempotency-Key: original-01\r\n";
    strcpy(wire, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                 "Cache-Control: private, no-store\r\nContent-Length: 2\r\n\r\n{}");
    assert(perform(&request).status == DEVICE_OK && remaining == 0 && writes == 5);
    request.voice_contract = false;
    assert(perform(&request).status == DEVICE_INVALID);
    request.voice_contract = true;
    request.idempotency_key = "bad\r\nCookie";
    assert(perform(&request).status == DEVICE_INVALID);
    request.idempotency_key = "original-01";
    request.multipart_boundary = "bad boundary";
    assert(perform(&request).status == DEVICE_INVALID);
    request.multipart_boundary = "ZhiyaBoundary";
    request.body_size = 400U * 1024U + 1;
    assert(perform(&request).status == DEVICE_INVALID);
    request.body_size = 3500;
    request.upload_read = upload_abort;
    device_result_t aborted = perform(&request);
    assert(aborted.status == DEVICE_OUTCOME_UNKNOWN && aborted.cause == DEVICE_CANCELED && aborted.attempts == 1);

    request = (device_request_t){
        .url = "https://192.168.2.5/api/v1/devices/me/media/audio-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        .mode = DEVICE_ISOLATED_HTTPS, .method = DEVICE_GET, .kind = DEVICE_STREAM_RESPONSE,
        .voice_contract = true, .bearer = bearer, .demo_ca = pem, .demo_ca_size = sizeof(pem),
        .stream = accept_bytes, .stream_headers = accept_audio, .stream_limit = 480044,
        .timeout_ms = 3000, .deadline_ms = 2999,
    };
    stream_header_calls = stream_body_calls = 0;
    strcpy(wire, "HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\n"
                 "Cache-Control: private, no-store\r\nX-Content-Type-Options: nosniff\r\n"
                 "Content-Length: 3\r\n\r\nabc");
    assert(perform(&request).status == DEVICE_HTTP_PROTOCOL && !stream_header_calls && !stream_body_calls);
    strcpy(wire, "HTTP/1.1 200 OK\r\nContent-Type: audio/wav\r\n"
                 "Cache-Control: private, no-store\r\nX-Content-Type-Options: nosniff\r\n"
                 "Content-Length: 3\r\n\r\nabc");
    assert(perform(&request).status == DEVICE_OK && stream_header_calls == 1 && stream_body_calls == 1);
    request.stream_limit++;
    assert(perform(&request).status == DEVICE_INVALID);
    request.stream_limit=480044;
    request.adult_demo_contract=true;
    request.voice_contract=false;
    assert(perform(&request).status == DEVICE_INVALID);
    request.url="https://192.168.2.5/h13-demo/audio";
    stream_header_calls=stream_body_calls=0;
    assert(perform(&request).status==DEVICE_OK && stream_body_calls==1);
    request.voice_contract=true;
    assert(perform(&request).status==DEVICE_INVALID);
    request.voice_contract=false;
    request.adult_demo_contract=false;
    assert(perform(&request).status==DEVICE_INVALID);
    request=(device_request_t){
        .url="https://192.168.2.5/h13-demo/status",
        .mode=DEVICE_ISOLATED_HTTPS,.adult_demo_contract=true,.bearer=bearer,
        .demo_ca=pem,.demo_ca_size=sizeof(pem),.timeout_ms=3000,.deadline_ms=2999,
    };
    strcpy(wire,"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                "Cache-Control: private, no-store\r\nContent-Length: 2\r\n\r\n{}");
    assert(perform(&request).status==DEVICE_OK);
    request.url="https://192.168.2.5/h13-demo/status?x=1";
    assert(perform(&request).status==DEVICE_INVALID);
    request.url="https://192.168.2.5/h13-demo/confirm";
    request.method=DEVICE_POST;
    request.body="{\"questionCode\":1}";
    request.body_size=strlen(request.body);
    assert(perform(&request).status==DEVICE_OK);
    request.url="https://192.168.2.5/h13-demo/page";
#ifdef ZHIYA_H13_PRODUCT
    assert(perform(&request).status==DEVICE_OK);
    request.url="https://192.168.2.5:8444/h13-demo/page";
    assert(perform(&request).status==DEVICE_INVALID);
    request.url="https://192.168.2.6/h13-demo/page";
    assert(perform(&request).status==DEVICE_INVALID);
#else
    assert(perform(&request).status==DEVICE_INVALID);
#endif
    request.url="https://192.168.2.5/api/v1/devices/me/questions";
    assert(perform(&request).status==DEVICE_INVALID);
    request=(device_request_t){
        .url="https://192.168.2.5/h13-demo/recording",
        .mode=DEVICE_ISOLATED_HTTPS,.method=DEVICE_POST,.adult_demo_contract=true,
        .bearer=bearer,.demo_ca=pem,.demo_ca_size=sizeof(pem),
        .timeout_ms=7000,.deadline_ms=6999,.body_size=3500,
        .idempotency_key="original-01",.multipart_boundary="ZhiyaBoundary",
        .upload_read=upload_fixture,.upload_context=&remaining,
    };
    device_url_t parsed;
    assert(device_url(request.url,request.mode,&parsed));
#ifdef ZHIYA_H13_PRODUCT
    assert(contract_allowed(&request,&parsed));
    request.timeout_ms=7001;
    assert(!contract_allowed(&request,&parsed));
    request.timeout_ms=7000;
    assert(device_url("https://192.168.2.6/h13-demo/recording",request.mode,&parsed));
    assert(!contract_allowed(&request,&parsed));
#else
    assert(!contract_allowed(&request,&parsed));
#endif
    request.timeout_ms=7000;
    assert(device_url("https://192.168.2.5/h13-demo/status",request.mode,&parsed));
    assert(!contract_allowed(&request,&parsed));
    puts("PASS isolated voice multipart, original key, cancel ambiguity, WAV and adult namespace separation");
}

int main(void)
{
    timeout_and_resolve();
    tls_and_deadline();
    disconnect_reconnect_and_retries();
    streamed_response();
    isolated_contract();
    isolated_voice();
    vQueueDelete(dns_requests);
    vQueueDelete(dns_answers);
    return 0;
}
