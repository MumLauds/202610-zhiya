#include <inttypes.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "board_boot.h"
#include "h08_diagnostics.h"
#ifdef ZHIYA_H13_ADULT_DEMO
#include "h13_adult.h"
#endif
#ifdef ZHIYA_H12_MOCK_MEDIA
#include "product_media.h"
#endif
#ifdef ZHIYA_H11_ONLINE
#include "h11_online.h"
#endif
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
#include "demo_resource_gate.h"
#endif
#ifdef ZHIYA_COMBINED_MODE
#include "demo_audio.h"
#include "demo_mock.h"
#else
#include "h02_test_ui.h"
#endif
#include "device_api.h"
#include "device_wifi.h"
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_task.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "mbedtls/platform_util.h"
#include "sdkconfig.h"

#ifdef ZHIYA_H08_HAVE_DEMO_CA
extern const unsigned char ca_begin[] asm("_binary_h08_demo_ca_pem_start");
extern const unsigned char ca_end[] asm("_binary_h08_demo_ca_pem_end");
#endif

typedef enum { SHELF, DETAIL, SESSION, CREATE, START } operation_t;
typedef struct {
    uint32_t id;
    operation_t kind;
    uint64_t expected_version;
    char url[501], scenario[49], body[192];
} job_t;
typedef struct {
    uint32_t id, stack;
    operation_t kind;
    uint64_t first, second, third;
    device_result_t result;
} reply_t;

static QueueHandle_t jobs, replies;
static atomic_uint canceled;
static uint32_t generation, active;

static bool request_canceled(void *context)
{
    return atomic_load(&canceled) == *(const uint32_t *)context;
}

static void decode_reply(const job_t *job, char *body, reply_t *reply)
{
    const size_t size = reply->result.body_size;
    bool valid = false;
    if (job->kind == SHELF) {
        device_shelf_t *dto = heap_caps_malloc(sizeof(*dto), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (!dto) { reply->result.status = DEVICE_RESOURCE; return; }
        valid = device_decode_shelf(body, size, dto);
        if (valid) {
            reply->first = dto->count;
            reply->second = dto->count ? dto->books[0].version_id : 0;
            reply->third = dto->page;
        }
        free(dto);
    } else if (job->kind == DETAIL) {
        device_detail_t *dto = heap_caps_malloc(sizeof(*dto), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (!dto) { reply->result.status = DEVICE_RESOURCE; return; }
        valid = device_decode_detail(body, size, job->expected_version, dto);
        if (valid) {
            reply->first = dto->book.version_id;
            reply->second = dto->page_count;
            reply->third = 1;
        }
        free(dto);
    } else if (job->kind == SESSION || job->kind == CREATE) {
        device_session_t dto;
        valid = device_decode_session(body, size, &dto);
        if (valid) {
            reply->first = dto.session_id;
            reply->second = dto.revision;
            reply->third = dto.current_page;
        }
    } else {
        valid = true;  /* START response is only a protocol test in H08. */
    }
    if (!valid) {
        reply->result.cause = DEVICE_JSON;
        reply->result.status = job->kind == CREATE ? DEVICE_OUTCOME_UNKNOWN : DEVICE_JSON;
    }
}

static void network(void *ignored)
{
    (void)ignored;
    for (;;) {
        job_t job;
#ifdef ZHIYA_H11_ONLINE
        if (h11_online_owner_step()) {
            vTaskDelay(1);
            continue;
        }
#endif
#ifdef ZHIYA_H13_ADULT_DEMO
        if (h13_adult_owner_step()) {
            vTaskDelay(pdMS_TO_TICKS(20)+1);
            continue;
        }
#endif
#ifdef ZHIYA_H11_ONLINE
        if (xQueueReceive(jobs, &job, pdMS_TO_TICKS(20) + 1) != pdPASS) {
            continue;
        }
#elif defined(ZHIYA_H12_MOCK_MEDIA)
        /* H08 is the sole network owner. JSON diagnostics take priority at each
         * scheduling boundary; the H12 job has a bounded deadline. */
        if (xQueueReceive(jobs, &job, pdMS_TO_TICKS(20) + 1) != pdPASS) {
            product_media_owner_step();
            continue;
        }
#else
        xQueueReceive(jobs, &job, portMAX_DELAY);
#endif
#ifdef ZHIYA_COMBINED_MODE
        const bool secure = true;
#else
        const bool secure = strncmp(job.url, "https://", 8) == 0;
#endif
        device_request_t request = {
            .url = job.url, .mode = secure ? DEVICE_DEMO_HTTPS : DEVICE_DEMO_HTTP,
#ifdef ZHIYA_COMBINED_MODE
            .method = DEVICE_GET,
#else
            .method = job.body[0] ? DEVICE_POST : DEVICE_GET,
#endif
            .kind = DEVICE_JSON_RESPONSE,
            .body = job.body, .body_size = strlen(job.body),
            .mock_scenario = job.scenario[0] ? job.scenario : NULL, .timeout_ms = 8000,
        };
#ifdef ZHIYA_H08_HAVE_DEMO_CA
        if (secure) {
            request.demo_ca = ca_begin;
            request.demo_ca_size = (uintptr_t)ca_end - (uintptr_t)ca_begin;
        }
#endif
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
        if (!demo_resource_try(DEMO_RESOURCE_NETWORK)) {
            reply_t busy = {.id = job.id, .kind = job.kind,
                            .result = {.status = DEVICE_RESOURCE, .cause = DEVICE_RESOURCE},
                            .stack = uxTaskGetStackHighWaterMark(NULL)};
            puts("[H08] audio owns resources; release audio and retry");
            xQueueOverwrite(replies, &busy);
            continue;
        }
#endif
        char *body = heap_caps_malloc(DEVICE_BODY_MAX + 1, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        reply_t reply = {.id = job.id, .kind = job.kind, .result.status = DEVICE_RESOURCE};
        if (body) {
            reply.result = device_request(&request, body, DEVICE_BODY_MAX, request_canceled, &job.id);
            if (reply.result.status == DEVICE_OK && request_canceled(&job.id)) {
                reply.result.cause = DEVICE_CANCELED;
                reply.result.status = request.method == DEVICE_POST ? DEVICE_OUTCOME_UNKNOWN : DEVICE_CANCELED;
            }
            if (reply.result.status == DEVICE_OK) { decode_reply(&job, body, &reply); }
            mbedtls_platform_zeroize(body, DEVICE_BODY_MAX + 1);
            free(body);
        }
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
        demo_resource_release(DEMO_RESOURCE_NETWORK);
#endif
        reply.stack = uxTaskGetStackHighWaterMark(NULL);
        xQueueOverwrite(replies, &reply);
    }
}

static esp_err_t start_network(void)
{
    if (jobs) { return ESP_OK; }
    const esp_err_t err = device_wifi_init();
    if (err != ESP_OK) { return err; }
    jobs = xQueueCreate(1, sizeof(job_t));
    replies = xQueueCreate(1, sizeof(reply_t));
    /* H13 adds multipart preparation and upload on top of the TLS/HTTP call
     * chain. Real board traces at 5341c43 reproduced h08_http stack overflow
     * twice on SEND. Keep the extra internal stack exclusive to this build. */
#ifdef ZHIYA_H13_ADULT_DEMO
    const uint32_t network_stack_bytes = 24U * 1024U;
#else
    const uint32_t network_stack_bytes = 12U * 1024U;
#endif
    if (!jobs || !replies || xTaskCreate(network, "h08_http", network_stack_bytes, NULL, 4, NULL) != pdPASS) {
        if (jobs) { vQueueDelete(jobs); }
        if (replies) { vQueueDelete(replies); }
        jobs = replies = NULL;
        return ESP_ERR_NO_MEM;
    }
    ESP_LOGI("h08", "h08_http stack allocated=%u B", (unsigned)network_stack_bytes);
    ESP_LOGI("h08", "sys_evt stack: configured=%u B allocated=%u B",
             (unsigned)CONFIG_ESP_SYSTEM_EVENT_TASK_STACK_SIZE, (unsigned)ESP_TASKD_EVENT_STACK);
    return ESP_OK;
}

static bool safe_token(const char *s, size_t max)
{
    if (!s || !*s || strlen(s) > max) { return false; }
    for (; *s; ++s) {
        if (!((*s >= 'a' && *s <= 'z') || (*s >= 'A' && *s <= 'Z') ||
              (*s >= '0' && *s <= '9') || *s == '-' || *s == '_' || *s == '.')) { return false; }
    }
    return true;
}

#ifdef ZHIYA_PRODUCT_UI
#include "product_device.h"
#endif

static void poll_diagnostics(void)
{
    device_wifi_poll();
#ifdef ZHIYA_PRODUCT_UI
    const device_wifi_state_t wifi = device_wifi_info().state;
    const bool connecting = wifi == DEVICE_WIFI_CONNECTING || wifi == DEVICE_WIFI_DHCP ||
                            wifi == DEVICE_WIFI_BACKOFF;
    product_device_set_network(wifi == DEVICE_WIFI_IP ? PRODUCT_NET_ONLINE :
                               connecting ? PRODUCT_NET_CONNECTING : PRODUCT_NET_OFFLINE);
#endif
    reply_t reply;
    if (!replies || xQueueReceive(replies, &reply, 0) != pdPASS || reply.id != active) { return; }
    active = 0;
    device_result_t *r = &reply.result;
    if (r->status == DEVICE_OK && request_canceled(&reply.id)) {
        r->cause = DEVICE_CANCELED;
        r->status = reply.kind == CREATE || reply.kind == START ? DEVICE_OUTCOME_UNKNOWN : DEVICE_CANCELED;
    }
    printf("[H08] req=%" PRIu32 " status=%s cause=%s http=%u bytes=%u elapsed_ms=%" PRIu32
           " attempts=%u sdk=%d tls=%d cert_flags=0x%x request_id=%s code=%s stack_free=%" PRIu32 "\n",
           reply.id, device_status_name(r->status), device_status_name(r->cause), r->http_status,
           (unsigned)r->body_size, r->elapsed_ms, r->attempts, r->sdk_error, r->tls_error, (unsigned)r->tls_flags,
           safe_token(r->request_id, DEVICE_REQUEST_ID_MAX) ? r->request_id : "-",
           safe_token(r->error_code, 64) ? r->error_code : "-", reply.stack);
    if (r->has_retry_after) {
        printf("[H08] retry_after_seconds=%" PRIu32 "\n", r->retry_after_seconds);
    }
    if (r->status == DEVICE_OK && reply.kind != START) {
        const char *labels = reply.kind == SHELF ? "books,first_version,page" :
                             reply.kind == DETAIL ? "version,pages,first_page" : "session,revision,page";
        printf("[H08] dto %s=%" PRIu64 ",%" PRIu64 ",%" PRIu64 "\n",
               labels, reply.first, reply.second, reply.third);
    }
    board_4_3c_log_memory();
}

static bool read_line(char *line, size_t capacity)
{
    static bool after_cr;
    size_t size = 0;
    bool too_long = false;
    for (;;) {
        poll_diagnostics();
        unsigned char c;
        if (usb_serial_jtag_read_bytes(&c, 1, pdMS_TO_TICKS(30) + 1) != 1) { continue; }
        if (c == '\n' && after_cr) { after_cr = false; continue; }
        after_cr = c == '\r';
        if (c == '\r' || c == '\n') {
            line[size] = 0;
            return !too_long;
        }
        if (c == 3) { line[0] = 0; return false; }
        if (c == 8 || c == 127) { if (size) { line[--size] = 0; } continue; }
        if (c < 0x20) { continue; }
        if (size + 1 < capacity) { line[size++] = (char)c; }
        else { too_long = true; }
    }
}

static void join(void)
{
#if defined(ZHIYA_COMBINED_MODE) && !defined(ZHIYA_H08_HAVE_DEMO_CA)
    puts("[DEMO Mock] network unavailable without an embedded test CA");
    return;
#endif
    char ssid[33] = "", password[64] = "";
    fputs("SSID (hidden): ", stdout);
    if (read_line(ssid, sizeof(ssid))) {
        fputs("\nPassword (hidden, blank for open AP): ", stdout);
        if (read_line(password, sizeof(password))) {
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
            /* Reserve only after input, not while waiting for the user.
             * Cover synchronous driver/owner allocation on every explicit join. */
            if (!demo_resource_try(DEMO_RESOURCE_NETWORK)) {
                puts("[H08] resources busy; release audio or finish request, then retry join");
            } else {
#endif
                esp_err_t err = start_network();
                if (err == ESP_OK) { err = device_wifi_join(ssid, password); }
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
                demo_resource_release(DEMO_RESOURCE_NETWORK);
#endif
                printf("\n[H08] join=%s\n", esp_err_to_name(err));
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
            }
#endif
        }
    }
    mbedtls_platform_zeroize(ssid, sizeof(ssid));
    mbedtls_platform_zeroize(password, sizeof(password));
}

static bool number(const char *text, uint64_t minimum, uint64_t *out)
{
    if (!text || !*text) { return false; }
    uint64_t value = 0;
    for (const char *p = text; *p; ++p) {
        if (*p < '0' || *p > '9' || value > (DEVICE_MAX_ID - (*p - '0')) / 10) { return false; }
        value = value * 10 + (unsigned)(*p - '0');
    }
    *out = value;
    return value >= minimum;
}

static bool submit(operation_t kind, const char *base, const char *id_arg, const char *rev_arg,
                   const char *key, const char *scenario)
{
    if (active) { puts("[H08] request busy"); return true; }
#ifdef ZHIYA_COMBINED_MODE
    if ((kind != SHELF && kind != DETAIL) || !demo_mock_origin_allowed(base) ||
        (scenario && strcmp(scenario, "H08_SLOW") != 0)) {
        puts("[DEMO Mock] use a private IPv4 HTTPS origin and shelf/detail");
        return true;
    }
#endif
    if (!jobs) { puts("[H08] use join first"); return true; }
    const char *authority = base && strncmp(base, "http://", 7) == 0 ? base + 7 :
                            base && strncmp(base, "https://", 8) == 0 ? base + 8 : NULL;
    if (!authority || !*authority || strpbrk(authority, "/?#@") ||
        (scenario && !safe_token(scenario, 48))) { return false; }
    job_t job = {.kind = kind};
    uint64_t id = 0, rev = 0;
    if (kind != SHELF && !number(id_arg, 1, &id)) { return false; }
    if (kind == START && !number(rev_arg, 0, &rev)) { return false; }
    if ((kind == CREATE || kind == START) && !safe_token(key, 48)) { return false; }
    int length;
    switch (kind) {
    case SHELF:
        length = snprintf(job.url, sizeof(job.url), "%s/api/v1/storybooks?page=1&pageSize=20", base);
        break;
    case DETAIL:
        job.expected_version = id;
        length = snprintf(job.url, sizeof(job.url), "%s/api/v1/story-versions/%" PRIu64, base, id);
        break;
    case SESSION:
        length = snprintf(job.url, sizeof(job.url), "%s/api/v1/reading-sessions/%" PRIu64, base, id);
        break;
    case CREATE:
        length = snprintf(job.url, sizeof(job.url), "%s/api/v1/reading-sessions", base);
        snprintf(job.body, sizeof(job.body),
                 "{\"childProfileId\":1,\"storyVersionId\":%" PRIu64
                 ",\"mode\":\"PARENT_CHILD\",\"clientRequestId\":\"%s\"}", id, key);
        break;
    default:
        length = snprintf(job.url, sizeof(job.url), "%s/api/v1/reading-sessions/%" PRIu64 "/events", base, id);
        snprintf(job.body, sizeof(job.body),
                 "{\"eventType\":\"STARTED\",\"pageNumber\":1,\"expectedRevision\":%" PRIu64
                 ",\"clientEventId\":\"%s\"}", rev, key);
        break;
    }
    if (length < 0 || (size_t)length >= sizeof(job.url)) { return false; }
    if (scenario) { strcpy(job.scenario, scenario); }
    if (++generation == 0) { ++generation; }
    atomic_store(&canceled, 0);
    job.id = generation;
    if (xQueueSend(jobs, &job, 0) != pdPASS) { return false; }
    active = generation;
    printf("[H08] queued=%" PRIu32 "\n", active);
    board_4_3c_log_memory();
    return true;
}

static void command(char *line)
{
    char *save = NULL, *argv[7] = {0};
    unsigned argc = 0;
    for (char *word = strtok_r(line, " ", &save); word; word = strtok_r(NULL, " ", &save)) {
        if (argc == sizeof(argv) / sizeof(argv[0])) { puts("[H08] too many arguments"); return; }
        argv[argc++] = word;
    }
    if (!argc) { return; }
    const char *cmd = argv[0];
#ifdef ZHIYA_H13_ADULT_DEMO
    /* The adult demo owns the existing H08 task; forbid other audio and HTTP
     * commands in this build. Token entry is hidden and immediately erased. */
    if (argc==2 && !strcmp(cmd,"h13")) {
        if (!strcmp(argv[1],"setup")) {
            if (!jobs || !device_wifi_clock_ready() || !h13_adult_idle()) {
                puts("[H13 adult] join, wait for clock and finish previous turn first");
                return;
            }
            char token[44]={0};
#ifdef ZHIYA_H13_PRODUCT
            fputs("[H13 adult] session token (hidden): ",stdout);
#else
            fputs("[H13 adult] one-turn token (hidden): ",stdout);
#endif
            const bool ok=read_line(token,sizeof(token)) && h13_adult_setup(token);
            mbedtls_platform_zeroize(token,sizeof(token));
            puts(ok?"[H13 adult] setup queued":"[H13 adult] setup rejected");
        } else if (!strcmp(argv[1],"status")) {
            h13_adult_status();
#ifdef ZHIYA_H13_PRODUCT
        } else if (!strcmp(argv[1],"transcript")) {
            /* Explicit adult-only local fallback; never log automatically. */
            char transcript[H13_TRANSCRIPT_BYTES+1]={0};
            if (h13_adult_confirm_text(transcript,sizeof(transcript))) {
                printf("[H13 product] adult question: %s\n",transcript);
            } else {
                puts("[H13 product] no question awaiting confirmation");
            }
            mbedtls_platform_zeroize(transcript,sizeof(transcript));
#endif
        } else if (!strcmp(argv[1],"cancel")) {
            if (jobs) { h13_adult_cancel(); }
        } else {
            puts(h13_adult_command(argv[1])?"[H13 adult] queued":"[H13 adult] command unavailable");
        }
        return;
    }
    if (argc==1&&!strcmp(cmd,"join")&&!h13_adult_idle()) {
        puts("[H13 adult] cancel the active turn before joining");
        return;
    }
    if (argc==1&&(!strcmp(cmd,"cancel")||!strcmp(cmd,"leave"))) {
        if (jobs) { h13_adult_cancel(); }
    }
#ifndef ZHIYA_H13_PRODUCT
    if (argc!=1 || (strcmp(cmd,"join")&&strcmp(cmd,"status")&&strcmp(cmd,"cancel")&&strcmp(cmd,"leave"))) {
        puts("[H13 adult] join | status | leave | h13 setup | h13 record | h13 stop | h13 send | h13 confirm | h13 play | h13 abort | h13 retry | h13 cancel | h13 status");
        return;
    }
#endif
#endif
#ifdef ZHIYA_H11_ONLINE
    if (argc == 1 && strcmp(cmd, "pair") == 0) {
        char public_pair[H11_PUBLIC_CAPACITY];
        if (h11_online_public_pair(public_pair)) {
            printf("[H11] public_pair=%s\n", public_pair);
        } else {
            puts("[H11] pair unavailable");
        }
        mbedtls_platform_zeroize(public_pair, sizeof(public_pair));
        return;
    }
    if (argc == 2 && strcmp(cmd, "claim") == 0) {
        puts(h11_online_claim(argv[1]) ? "[H11] claim queued" : "[H11] claim unavailable");
        return;
    }
    if (argc == 1 && strcmp(cmd, "h11stack") == 0) {
        const TaskHandle_t task = xTaskGetHandle("h11_coord");
        if (task) {
            printf("[H11] coordinator stack low water=%u B\n", (unsigned)uxTaskGetStackHighWaterMark(task));
        }
        const h11_online_timing_t timing = h11_online_timing();
        printf("[H11] assignment_started_ms=%" PRIu64 " visible_until_ms=%" PRIu64
               " lvgl_detached_ms=%" PRIu64 " now_ms=%" PRIu64 " assignment_ticket=%" PRIu64 "\n",
               timing.started_ms, timing.until_ms, timing.detached_ms,
               (uint64_t)esp_timer_get_time() / 1000, timing.assignment_ticket);
        return;
    }
    if (h11_online_selected() && (strcmp(cmd, "shelf") == 0 || strcmp(cmd, "detail") == 0 ||
        (argc == 2 && strcmp(cmd, "audio") == 0 && strcmp(argv[1], "release") && strcmp(argv[1], "status")))) {
        puts("[H11] return to the local reader first");
        return;
    }
#endif
#ifdef ZHIYA_H12_MOCK_MEDIA
    if (argc == 2 && strcmp(cmd, "media") == 0) {
        if (!board_4_3c_lock(pdMS_TO_TICKS(100) + 1)) {
            puts("[H12 Mock] UI busy; retry command");
            return;
        }
        if (strcmp(argv[1], "off") == 0) {
            product_media_disable();
            puts("[H12 Mock] off; local pictures resume on next navigation");
        } else if (!jobs) {
            puts("[H12 Mock] use join first");
        } else {
            const bool ok = product_media_enable(argv[1], ca_begin,
                                                 (uintptr_t)ca_end - (uintptr_t)ca_begin);
            puts(ok ? "[H12 Mock] enabled; enter or turn a reading page" :
                      "[H12 Mock] rejected (private HTTPS origin, pinned CA, or allocation)");
        }
        board_4_3c_unlock();
        return;
    }
#endif
    if (argc == 1 && strcmp(cmd, "join") == 0) { join(); return; }
    if (argc == 1 && (strcmp(cmd, "leave") == 0 || strcmp(cmd, "cancel") == 0)) {
        atomic_store(&canceled, active);
#ifdef ZHIYA_H12_MOCK_MEDIA
        if (board_4_3c_lock(pdMS_TO_TICKS(100) + 1)) {
            if (strcmp(cmd, "leave") == 0) {
                product_media_disable();
            } else {
                product_media_clear();
            }
            board_4_3c_unlock();
        } else {
            puts("[H12 Mock] UI busy; retry media off to cancel");
        }
#endif
        if (strcmp(cmd, "leave") == 0) { printf("[H08] leave=%s\n", esp_err_to_name(device_wifi_stop())); }
        else { printf("[H08] cancel=%" PRIu32 "\n", active); }
        return;
    }
    if (argc == 1 && strcmp(cmd, "status") == 0) {
        const device_wifi_info_t state = device_wifi_info();
        const struct in_addr ip = {.s_addr = state.ip};
        char address[INET_ADDRSTRLEN] = "-";
        inet_ntop(AF_INET, &ip, address, sizeof(address));
        printf("[H08] wifi=%s ip=%s RSSI=%d retries=%u reason=%u error=%s clock=%s\n",
               device_wifi_state_name(state.state), address, state.rssi, state.retries, state.reason,
               esp_err_to_name(state.error), device_wifi_clock_ready() ? "SYNCED" : "UNSYNCED");
        // Sample from the diagnostic owner, outside the system event callback.
        const TaskHandle_t sys_evt = xTaskGetHandle("sys_evt");
        if (sys_evt) {
            printf("[H08] sys_evt_stack_low_water=%u B\n", (unsigned)uxTaskGetStackHighWaterMark(sys_evt));
        } else {
            puts("[H08] sys_evt_stack_low_water=unavailable");
        }
        board_4_3c_log_memory();
        return;
    }
    if (argc >= 2 && argc <= 3 && strcmp(cmd, "shelf") == 0 && submit(SHELF, argv[1], NULL, NULL, NULL, argv[2])) { return; }
    if (argc >= 3 && argc <= 4 && strcmp(cmd, "detail") == 0 && submit(DETAIL, argv[1], argv[2], NULL, NULL, argv[3])) { return; }
#ifdef ZHIYA_COMBINED_MODE
    if (argc == 2 && strcmp(cmd, "audio") == 0) { demo_audio_command(argv[1]); return; }
    puts("[DEMO] join | status | cancel | leave | audio COMMAND");
#ifdef ZHIYA_H11_ONLINE
    puts("pair | claim CODE | h11stack");
#endif
    puts("shelf HTTPS_ORIGIN [H08_SLOW] | detail HTTPS_ORIGIN VERSION [H08_SLOW]");
#ifdef ZHIYA_H12_MOCK_MEDIA
    puts("media HTTPS_ORIGIN | media off (Mock reading pictures)");
#endif
#else
    if (argc >= 3 && argc <= 4 && strcmp(cmd, "session") == 0 && submit(SESSION, argv[1], argv[2], NULL, NULL, argv[3])) { return; }
    if (argc >= 4 && argc <= 5 && strcmp(cmd, "create") == 0 && submit(CREATE, argv[1], argv[2], NULL, argv[3], argv[4])) { return; }
    if (argc >= 5 && argc <= 6 && strcmp(cmd, "start") == 0 && submit(START, argv[1], argv[2], argv[3], argv[4], argv[5])) { return; }
    puts("[H08 DEMO] join | status | cancel | leave");
    puts("shelf ORIGIN [FAULT] | detail ORIGIN VERSION [FAULT] | session ORIGIN ID [FAULT]");
    puts("create ORIGIN VERSION KEY [FAULT] | start ORIGIN ID REVISION KEY [FAULT]");
#endif
}

void h08_diagnostics_run(void)
{
    usb_serial_jtag_driver_config_t serial = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    esp_err_t err = usb_serial_jtag_driver_install(&serial);
    if (err != ESP_OK) {
        ESP_LOGE("h08", "Serial initialization failed: %s", esp_err_to_name(err));
        return;
    }
    usb_serial_jtag_vfs_use_driver();
    setvbuf(stdout, NULL, _IONBF, 0);
    esp_log_level_set("wifi", ESP_LOG_WARN);
#ifdef ZHIYA_COMBINED_MODE
    puts("[DEMO] Offline reader ready. Serial input is hidden. Type help for diagnostics.");
#else
    err = start_network();
    if (err != ESP_OK) {
        ESP_LOGE("h08", "Diagnostic initialization failed: %s", esp_err_to_name(err));
        usb_serial_jtag_vfs_use_nonblocking();
        usb_serial_jtag_driver_uninstall();
        return;
    }
    puts("[H08 DEMO] Ready. Serial input is hidden. Type help for commands.");
#endif
    char line[550];
    while (true) {
        if (read_line(line, sizeof(line))) { command(line); }
        mbedtls_platform_zeroize(line, sizeof(line));
    }
}

#ifndef ZHIYA_COMBINED_MODE
void app_main(void)
{
    if (zhiya_board_boot(h02_test_ui_create) == ESP_OK) {
        h08_diagnostics_run();
    }
}
#endif
