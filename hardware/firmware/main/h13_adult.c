/* Independent adult demo; never an H11 pairing or production capability. */
#include "h13_adult.h"

#include <inttypes.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "board_audio.h"
#include "demo_resource_gate.h"
#include "device_api.h"
#include "device_json.h"
#include "device_wifi.h"
#include "esp_heap_caps.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "voice_audio_buffer.h"
#include "voice_multipart.h"
#ifdef ZHIYA_H13_PRODUCT
#include "h11_online.h"
#include "product_device.h"
#include "mbedtls/sha256.h"
#endif

enum { CAPTURE_MS=6000, STATUS_MS=1000, AUTH_WINDOW_MS=8000,
       RECORD_MAX=320044, AUDIO_MAX=480044, SESSION_MAX_MS=86400000, MAX_TURNS=50, RETAIN_MS=120000 };
typedef enum { IDLE, CONFIGURING, ARMED, STARTING, RECORDING, STOPPING, CAPTURED,
    WAIT_ASR, CONFIRM, WAIT_ANSWER, AUDIO_READY, PLAY_STARTING, PLAYING, DONE, FAILED } state_t;
typedef enum { NONE, SETUP, RETRY, ABORT, RECORD, STOP, SEND, ACCEPT, PLAY, PAGE_ASK, PAGE_READ } action_t;
typedef enum { R_READY, R_READING, R_ASR, R_CONFIRM, R_ANSWER, R_AUDIO,
    R_FAILED, R_EXPIRED, R_CANCELLED, R_RESETTING, R_EXHAUSTED } remote_state_t;
typedef struct {
    remote_state_t state;
    uint64_t question, remaining, session_remaining, generation;
#ifdef ZHIYA_H13_PRODUCT
    char transcript[H13_TRANSCRIPT_BYTES+1]; /* confirmation or approved answer */
    bool has_answer;
#endif
} remote_t;

static const char origin[] = ZHIYA_H13_DEMO_ORIGIN;
extern const unsigned char ca_begin[] asm("_binary_h08_demo_ca_pem_start");
extern const unsigned char ca_end[] asm("_binary_h08_demo_ca_pem_end");

static portMUX_TYPE input_lock=portMUX_INITIALIZER_UNLOCKED;
static atomic_uint visible_state;
static atomic_bool cancel_requested;
static action_t intent;
static char offered_token[44];

static char bearer[44];
static state_t state;
static uint64_t session_until, status_until, next_poll, capture_until, retained_until;
static uint64_t ticket;
static unsigned question;
static uint64_t turn_id;
static bool audio_owned, record_issued, play_issued, initialized;
static voice_buffer_t recorded;
static uint8_t *play_wav;
static size_t play_bytes, play_samples;
#ifdef ZHIYA_H13_PRODUCT
typedef struct {
    uint64_t book, version, page, generation, revision;
    char digest[65];
} page_scope_t;
static page_scope_t offered_page, active_page;
static atomic_bool page_abort, page_error, page_completed;
static bool page_active;
static char confirm_text[H13_TRANSCRIPT_BYTES+1]; /* protected by input_lock */
static char answer_text[H13_TRANSCRIPT_BYTES+1]; /* same lock; one visible turn only */
static size_t play_offset, play_chunk;
#endif
static const char *const state_names[] = {
    "IDLE","CONFIGURING","ARMED","STARTING","RECORDING","STOPPING","CAPTURED","WAIT_ASR",
    "CONFIRM","WAIT_ANSWER","AUDIO_READY","PLAY_STARTING","PLAYING","DONE","FAILED",
};

static uint64_t now_ms(void) { return (uint64_t)esp_timer_get_time()/1000U; }
static uint64_t min64(uint64_t a,uint64_t b) { return a<b?a:b; }
static bool terminal(state_t s) { return s==IDLE || s==DONE || s==FAILED; }

static void set_state(state_t s)
{
    if (s!=state) {
        state=s;
        atomic_store(&visible_state,(unsigned)s);
        printf("[H13 adult] state=%s\n",state_names[s]);
    }
}

bool h13_adult_idle(void)
{
    taskENTER_CRITICAL(&input_lock);
    const state_t current=(state_t)atomic_load(&visible_state);
    const bool idle=(terminal(current)
#ifdef ZHIYA_H13_PRODUCT
        ||current==ARMED
#endif
        ) && intent==NONE &&
                    !atomic_load(&cancel_requested);
    taskEXIT_CRITICAL(&input_lock);
    return idle;
}

static bool valid_token(const char *token)
{
    if (!token || strlen(token)!=43 || !strchr("AEIMQUYcgkosw048",token[42])) { return false; }
    for (unsigned i=0;i<43;++i) {
        const unsigned char c=token[i];
        if (!((c>='A'&&c<='Z')||(c>='a'&&c<='z')||(c>='0'&&c<='9')||c=='_'||c=='-')) {
            return false;
        }
    }
    return true;
}

bool h13_adult_setup(const char *token)
{
    if (!valid_token(token)) { return false; }
    taskENTER_CRITICAL(&input_lock);
    const state_t current=(state_t)atomic_load(&visible_state);
    const bool ok=(terminal(current)
#ifdef ZHIYA_H13_PRODUCT
                  || current==ARMED
#endif
                  ) && intent==NONE && !atomic_load(&cancel_requested);
    if (ok) {
        memcpy(offered_token,token,sizeof(offered_token));
        intent=SETUP;
    }
    taskEXIT_CRITICAL(&input_lock);
    return ok;
}

bool h13_adult_command(const char *command)
{
    action_t action=NONE;
    if (!strcmp(command,"retry")) { action=RETRY; }
    else if (!strcmp(command,"abort")) { action=ABORT; }
    else if (!strcmp(command,"record")) { action=RECORD; }
    else if (!strcmp(command,"stop")) { action=STOP; }
    else if (!strcmp(command,"send")) { action=SEND; }
    else if (!strcmp(command,"confirm")) { action=ACCEPT; }
    else if (!strcmp(command,"play")) { action=PLAY; }
    taskENTER_CRITICAL(&input_lock);
    const state_t s=(state_t)atomic_load(&visible_state);
    const bool ok=intent==NONE && !atomic_load(&cancel_requested) &&
        ((action==RETRY && s==FAILED) || (action==ABORT && s>=STARTING && s<=PLAYING) || (action==RECORD && s==ARMED) || (action==STOP && s==RECORDING) ||
         (action==SEND && s==CAPTURED) || (action==ACCEPT && s==CONFIRM) ||
         (action==PLAY && s==AUDIO_READY));
    if (ok) { intent=action; }
    taskEXIT_CRITICAL(&input_lock);
    return ok;
}

void h13_adult_cancel(void) { atomic_store(&cancel_requested,true); }
void h13_adult_status(void)
{
    printf("[H13 adult] state=%s\n",state_names[atomic_load(&visible_state)]);
#ifdef ZHIYA_H13_PRODUCT
    const uint32_t caps[]={MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT, MALLOC_CAP_INTERNAL|MALLOC_CAP_DMA,
                           MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT};
    const char *const names[]={"internal", "dma", "psram"};
    for (size_t i=0;i<sizeof(caps)/sizeof(caps[0]);++i) {
        printf("[H13 product] heap %s free=%u largest=%u min=%u B\n",names[i],
               (unsigned)heap_caps_get_free_size(caps[i]),(unsigned)heap_caps_get_largest_free_block(caps[i]),
               (unsigned)heap_caps_get_minimum_free_size(caps[i]));
    }
#endif
}

#ifdef ZHIYA_H13_PRODUCT
bool h13_adult_begin_page(uint64_t book, uint64_t version, uint64_t page, uint64_t generation,
                          uint64_t revision, const char *text, bool read)
{
    unsigned char hash[32];
    if (!book || !version || !page || !text || !*text || strlen(text)>DEVICE_TEXT_MAX ||
        mbedtls_sha256((const unsigned char *)text,strlen(text),hash,0)!=0) { return false; }
    page_scope_t scope={.book=book,.version=version,.page=page,.generation=generation,.revision=revision};
    static const char hex[]="0123456789abcdef";
    for (size_t i=0;i<sizeof(hash);++i) {
        scope.digest[2*i]=hex[hash[i]>>4];
        scope.digest[2*i+1]=hex[hash[i]&15U];
    }
    taskENTER_CRITICAL(&input_lock);
    const state_t current=(state_t)atomic_load(&visible_state);
    const bool available=(current==ARMED||current==FAILED) && intent==NONE &&
                         !atomic_load(&cancel_requested);
    if (available) {
        offered_page=scope;
        atomic_store(&page_abort,false);
        atomic_store(&page_error,false);
        atomic_store(&page_completed,false);
        voice_buffer_erase(confirm_text,sizeof(confirm_text));
        voice_buffer_erase(answer_text,sizeof(answer_text));
        intent=read?PAGE_READ:PAGE_ASK;
    }
    taskEXIT_CRITICAL(&input_lock);
    return available;
}

h13_ui_state_t h13_adult_ui_state(void)
{
    switch ((state_t)atomic_load(&visible_state)) {
    case IDLE: return H13_UI_SETUP;
    case CONFIGURING:
    case STARTING: return H13_UI_STARTING;
    case RECORDING: return H13_UI_RECORDING;
    case STOPPING:
    case CAPTURED:
    case WAIT_ASR: return H13_UI_RECOGNIZING;
    case CONFIRM: return H13_UI_CONFIRM;
    case WAIT_ANSWER: return H13_UI_THINKING;
    case AUDIO_READY:
    case PLAY_STARTING:
    case PLAYING: return H13_UI_PLAYING;
    case FAILED: return H13_UI_FAILED;
    default: return atomic_load(&page_error)?H13_UI_FAILED:H13_UI_READY;
    }
}

bool h13_adult_confirm_text(char *out, size_t capacity)
{
    if (!out || !capacity) { return false; }
    taskENTER_CRITICAL(&input_lock);
    const bool ok=atomic_load(&visible_state)==CONFIRM && !atomic_load(&page_abort) &&
        !atomic_load(&cancel_requested) && confirm_text[0] && strlen(confirm_text)<capacity;
    if (ok) { memcpy(out,confirm_text,strlen(confirm_text)+1); }
    else { out[0]=0; }
    taskEXIT_CRITICAL(&input_lock);
    return ok;
}

bool h13_adult_result_text(char *question_out,size_t question_cap,char *answer_out,size_t answer_cap)
{
    if (!question_out||!question_cap||!answer_out||!answer_cap) { return false; }
    taskENTER_CRITICAL(&input_lock);
    const bool ok=!atomic_load(&page_abort)&&!atomic_load(&cancel_requested)&&answer_text[0]&&
        strlen(answer_text)<answer_cap&&strlen(confirm_text)<question_cap;
    if (ok) {
        memcpy(question_out,confirm_text,strlen(confirm_text)+1);
        memcpy(answer_out,answer_text,strlen(answer_text)+1);
    } else { question_out[0]=answer_out[0]=0; }
    taskEXIT_CRITICAL(&input_lock);
    return ok;
}

bool h13_adult_page_completed(void)
{
    return atomic_load(&page_completed)&&!atomic_load(&page_abort)&&!atomic_load(&cancel_requested);
}

void h13_adult_leave_page(void)
{
    taskENTER_CRITICAL(&input_lock);
    atomic_store(&page_abort,true);
    atomic_store(&page_completed,false);
    atomic_store(&page_error,false);
    voice_buffer_erase(confirm_text,sizeof(confirm_text));
    voice_buffer_erase(answer_text,sizeof(answer_text));
    if (intent==PAGE_ASK||intent==PAGE_READ) {
        intent=NONE;
        offered_page=(page_scope_t){0};
    }
    taskEXIT_CRITICAL(&input_lock);
}

static bool current_page(void)
{
    return !atomic_load(&page_abort) && (!active_page.generation ||
           h11_online_page_current(active_page.generation,active_page.revision,
                                   active_page.book,active_page.version,active_page.page));
}
#endif

static action_t take_intent(void)
{
    taskENTER_CRITICAL(&input_lock);
    const action_t action=intent;
    intent=NONE;
    if (action==SETUP) {
        memcpy(bearer,offered_token,sizeof(bearer));
        voice_buffer_erase(offered_token,sizeof(offered_token));
        turn_id=session_until=status_until=0;
#ifdef ZHIYA_H13_PRODUCT
        voice_buffer_erase(confirm_text,sizeof(confirm_text));
        voice_buffer_erase(answer_text,sizeof(answer_text));
        atomic_store(&page_completed,false);
        atomic_store(&page_error,false);
#endif
        state=CONFIGURING;
        atomic_store(&visible_state,(unsigned)state);
    }
#ifdef ZHIYA_H13_PRODUCT
    if (action==PAGE_ASK||action==PAGE_READ) {
        active_page=offered_page;
        offered_page=(page_scope_t){0};
        page_active=true;
        state=CONFIGURING;
        atomic_store(&visible_state,(unsigned)state);
    }
#endif
    taskEXIT_CRITICAL(&input_lock);
    return action;
}

static bool canceled(void *ignored)
{
    (void)ignored;
#ifdef ZHIYA_H13_PRODUCT
    if (page_active && !current_page()) { return true; }
#endif
    return atomic_load(&cancel_requested) || !device_wifi_clock_ready() ||
        (session_until && now_ms()>=session_until);
}

static void *allocate(void *context,size_t size)
{
    (void)context;
    return heap_caps_malloc(size,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
}

static void release(void *context,void *data) { (void)context; free(data); }

static void clear_record(void)
{
    if (recorded.state==VOICE_BUFFER_BORROWED || recorded.state==VOICE_BUFFER_CANCELLED) {
        voice_buffer_cancel(&recorded,ticket);
        voice_buffer_end(&recorded,ticket);
    } else if (recorded.state!=VOICE_BUFFER_EMPTY) {
        voice_buffer_cancel(&recorded,ticket);
    }
    retained_until=0;
}

static bool release_audio(void)
{
    if (!audio_owned) { return true; }
    const board_audio_status_t a=board_audio_status();
    if (a.state==BOARD_AUDIO_RECORDING || a.state==BOARD_AUDIO_PLAYING) {
        board_audio_cancel();
    }
    const esp_err_t result=board_audio_release();
    audio_owned=false;
    demo_resource_release(DEMO_RESOURCE_AUDIO);
    record_issued=play_issued=false;
    return result==ESP_OK;
}

static void clear_play(void)
{
    if (play_wav) {
        voice_buffer_erase(play_wav,play_bytes);
        free(play_wav);
    }
    play_wav=NULL;
    play_bytes=play_samples=0;
#ifdef ZHIYA_H13_PRODUCT
    play_offset=play_chunk=0;
#endif
}

static bool open_audio(void)
{
    if (audio_owned || !demo_resource_try(DEMO_RESOURCE_AUDIO)) { return false; }
    if (board_audio_init()!=ESP_OK) {
        demo_resource_release(DEMO_RESOURCE_AUDIO);
        return false;
    }
    audio_owned=true;
    return true;
}

static bool build_request(device_request_t *r,char url[160],const char *path,device_method_t method)
{
    if (!valid_token(bearer) || !device_wifi_clock_ready() || audio_owned) { return false; }
    const int n=snprintf(url,160,"%s/h13-demo/%s",origin,path);
    if (n<=0 || n>=160) { return false; }
    unsigned timeout=3000;
#ifdef ZHIYA_H13_PRODUCT
    /* Keep online polls short; allow the local six-second WAV to upload within
     * the existing eight-second fresh authorization window. */
    if (page_active&&!active_page.generation&&method==DEVICE_POST&&!strcmp(path,"recording")) { timeout=7000; }
#endif
    uint64_t end=now_ms()+timeout;
    if (session_until) { end=min64(end,session_until); }
    if (strcmp(path,"status") && strcmp(path,"cancel")) {
        if (!status_until) { return false; }
        end=min64(end,status_until);
    }
    if (end<=now_ms()) { return false; }
    *r=(device_request_t){.url=url,.mode=DEVICE_ISOLATED_HTTPS,.method=method,
        .adult_demo_contract=true,.bearer=bearer,.demo_ca=ca_begin,
        .demo_ca_size=(uintptr_t)ca_end-(uintptr_t)ca_begin,
        .timeout_ms=timeout,.deadline_ms=(int64_t)end};
    return true;
}

static bool upload_read(void *context,void *dest,size_t capacity,size_t *written)
{
    return voice_multipart_read(context,dest,capacity,written)==VOICE_MULTIPART_DATA;
}

static bool json_call(const char *path,device_method_t method,const char *body,
                      voice_multipart_t *multipart,const char *boundary, bool ignore_cancel,
                      char *response,size_t capacity,device_result_t *result)
{
    char url[160];
    device_request_t req;
    if (!build_request(&req,url,path,method) || !demo_resource_try(DEMO_RESOURCE_NETWORK)) { return false; }
    char key[32];
    if (multipart) {
        snprintf(key,sizeof(key),"adult-turn-%" PRIu64,turn_id);
        req.body_size=voice_multipart_content_length(multipart);
        req.multipart_boundary=boundary;
        req.idempotency_key=key;
        req.upload_read=upload_read;
        req.upload_context=multipart;
    } else if (body) {
        req.body=body;
        req.body_size=strlen(body);
    }
    *result=device_request(&req,response,capacity,ignore_cancel?NULL:canceled,NULL);
    demo_resource_release(DEMO_RESOURCE_NETWORK);
    return result->status==DEVICE_OK && result->contract_complete;
}

static bool decode_status(const char *json,size_t size,remote_t *out)
{
    static const char *const names[]={"READY","READING","ASR_RUNNING","CONFIRM",
        "ANSWER_RUNNING","AUDIO_READY","FAILED","EXPIRED","CANCELLED","RESETTING","EXHAUSTED"};
    cJSON *root=device_json_parse(json,size);
    const cJSON *data=cJSON_GetObjectItemCaseSensitive(root,"data");
    const char *request_id=cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(root,"requestId"));
    const char *name=cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(data,"state"));
    uint64_t code=0,remaining=0,session_remaining=0,generation=0;
#ifdef ZHIYA_H13_PRODUCT
    const bool is_confirm=name&&!strcmp(name,"CONFIRM");
    const char *transcript=cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(data,"transcript"));
    const cJSON *answer_item=cJSON_GetObjectItemCaseSensitive(data,"answerText");
    const char *answer=cJSON_GetStringValue(answer_item);
    const bool answer_state=name&&(!strcmp(name,"ANSWER_RUNNING")||!strcmp(name,"AUDIO_READY")||!strcmp(name,"FAILED"));
    const bool has_answer=answer_item!=NULL;
    const int expected_fields=5+(is_confirm?1:0)+(has_answer?1:0);
#else
    const int expected_fields=5;
#endif
    bool ok=cJSON_IsObject(root)&&cJSON_GetArraySize(root)==2&&request_id&&*request_id&&
        strlen(request_id)<=DEVICE_REQUEST_ID_MAX&&cJSON_IsObject(data)&&cJSON_GetArraySize(data)==expected_fields&&name&&
        device_json_integer(data,"questionCode",0,2,&code)&&
        device_json_integer(data,"remainingMs",0,SESSION_MAX_MS,&remaining)&&
        device_json_integer(data,"sessionRemainingMs",1,SESSION_MAX_MS,&session_remaining)&&
        device_json_integer(data,"turnId",1,MAX_TURNS,&generation)&&remaining<=session_remaining;
    #ifdef ZHIYA_H13_PRODUCT
    ok=ok&&(!is_confirm||(transcript&&*transcript&&strlen(transcript)<=H13_TRANSCRIPT_BYTES))&&
        (!has_answer||(answer_state&&answer&&*answer&&strlen(answer)<=H13_TRANSCRIPT_BYTES));
    #endif
    if (ok) {
        ok=false;
        for (unsigned i=0;i<sizeof(names)/sizeof(*names);++i) {
            if (!strcmp(name,names[i])) {
                const bool has_question=i==R_CONFIRM||i==R_ANSWER||i==R_AUDIO;
                ok=(has_question?code>=1:code==0) && remaining>0;
                if (ok) {
                    *out=(remote_t){.state=(remote_state_t)i,.question=code,.remaining=remaining,
                        .session_remaining=session_remaining,.generation=generation};
#ifdef ZHIYA_H13_PRODUCT
                    if (is_confirm) { memcpy(out->transcript,transcript,strlen(transcript)+1); }
                    else if (has_answer) { memcpy(out->transcript,answer,strlen(answer)+1); out->has_answer=true; }
#endif
                }
                break;
            }
        }
    }
    cJSON_Delete(root);
    return ok;
}

static bool accept_remote(const remote_t *out,uint64_t started,bool new_generation)
{
    if (!new_generation && turn_id!=out->generation) { return false; }
    turn_id=out->generation;
    const uint64_t remote_end=started+out->session_remaining;
    session_until=session_until?min64(session_until,remote_end):remote_end;
    status_until=min64(min64(session_until,started+out->remaining),started+AUTH_WINDOW_MS);
    next_poll=now_ms()+STATUS_MS;
    return now_ms()<status_until;
}

static bool refresh(remote_t *out)
{
    const uint64_t started=now_ms();
#ifdef ZHIYA_H13_PRODUCT
    const size_t capacity=1024;
    char *json=allocate(NULL,capacity+1);
    if (!json) { return false; }
#else
    char storage[513]={0};
    char *json=storage;
    const size_t capacity=sizeof(storage)-1;
#endif
    device_result_t result={0};
    const bool ok=json_call("status",DEVICE_GET,NULL,NULL,NULL,false,json,capacity,&result)&&
        result.http_status==200&&decode_status(json,result.body_size,out);
    voice_buffer_erase(json,capacity+1);
#ifdef ZHIYA_H13_PRODUCT
    release(NULL,json);
#endif
    if (!ok) {
        printf("[H13 adult] status failed transport=%d http=%u\n",(int)result.status,(unsigned)result.http_status);
#ifdef ZHIYA_H13_PRODUCT
        /* A definite server rejection is distinct from a transient disconnect.
         * Keep the credential on all ambiguous/transport failures. */
        if (result.contract_complete&&(result.http_status==401||result.http_status==403)) {
            voice_buffer_erase(bearer,sizeof(bearer));
            session_until=turn_id=0;
        }
#endif
        return false;
    }
    const bool accepted=accept_remote(out,started,state==CONFIGURING);
#ifdef ZHIYA_H13_PRODUCT
    if (accepted&&page_active&&out->has_answer&&current_page()&&
        (state==WAIT_ANSWER||state==AUDIO_READY||state==PLAY_STARTING||state==PLAYING)) {
        taskENTER_CRITICAL(&input_lock);
        if (!atomic_load(&page_abort)&&!atomic_load(&cancel_requested)) {
            memcpy(answer_text,out->transcript,sizeof(answer_text));
        }
        taskEXIT_CRITICAL(&input_lock);
    }
#endif
    return accepted;
}

static bool remote_cancel(bool end_session)
{
    char json[513]={0},body[48];
    device_result_t result={0};
    remote_t remote={0};
    const uint64_t started=now_ms(),previous=turn_id;
    bool ok=false;
    if (valid_token(bearer) && previous && device_wifi_clock_ready() && (!session_until||started<session_until)) {
        snprintf(body,sizeof(body),end_session?"{\"turnId\":%" PRIu64 ",\"endSession\":true}":"{\"turnId\":%" PRIu64 "}",previous);
        ok=json_call("cancel",DEVICE_POST,body,NULL,NULL,true,json,sizeof(json)-1,&result)&&
            result.http_status==200&&decode_status(json,result.body_size,&remote)&&
            (end_session?remote.state==R_CANCELLED:
             remote.state==R_READY&&remote.generation==previous+1&&accept_remote(&remote,started,true));
        if (!ok) {
            if (result.http_status==200 && remote.state==R_EXHAUSTED && remote.generation==previous) {
                puts("[H13 adult] session attempt limit reached; restart service deliberately");
            } else {
                printf("[H13 adult] turn reset not ready transport=%d http=%u; h13 retry\n",(int)result.status,(unsigned)result.http_status);
            }
        }
    }
    voice_buffer_erase(json,sizeof(json));
    return ok;
}

static void finish(state_t final,bool notify)
{
    const bool released=release_audio();
    clear_record();
    clear_play();
    const bool explicit_cancel=atomic_load(&cancel_requested);
    const bool ready=notify && remote_cancel(explicit_cancel);
    if (explicit_cancel) {
        voice_buffer_erase(bearer,sizeof(bearer));
        session_until=turn_id=0;
    }
    if (!ready||explicit_cancel) { status_until=next_poll=0; }
#ifdef ZHIYA_H13_PRODUCT
    const bool keep_result=page_active&&current_page()&&!explicit_cancel;
    /* Only the active page may keep its answer, never a previous generation. */
    if (page_active) {
        atomic_store(&page_error,final==FAILED&&keep_result);
        atomic_store(&page_completed,final==DONE&&keep_result);
        page_active=false;
        active_page=(page_scope_t){0};
    }
#endif
    capture_until=0;
    question=0;
    taskENTER_CRITICAL(&input_lock);
    intent=NONE;
    voice_buffer_erase(offered_token,sizeof(offered_token));
#ifdef ZHIYA_H13_PRODUCT
    if (!keep_result||atomic_load(&page_abort)||!answer_text[0]) {
        voice_buffer_erase(confirm_text,sizeof(confirm_text));
        voice_buffer_erase(answer_text,sizeof(answer_text));
    }
    if (explicit_cancel||!valid_token(bearer)||(session_until&&now_ms()>=session_until)) {
        voice_buffer_erase(bearer,sizeof(bearer));
        session_until=turn_id=0;
    }
#endif
    atomic_store(&cancel_requested,false);
    const state_t next=
#ifdef ZHIYA_H13_PRODUCT
        !valid_token(bearer)?IDLE:
#endif
        released&&ready&&!explicit_cancel?ARMED:FAILED;
    const bool changed=state!=next;
    state=next;
    atomic_store(&visible_state,(unsigned)next);
    taskEXIT_CRITICAL(&input_lock);
    if (final==DONE||final==FAILED) { printf("[H13 adult] turn=%s\n",state_names[final]); }
    if (changed) { printf("[H13 adult] state=%s\n",state_names[next]); }
}

static bool freeze_recording(void)
{
    uint8_t *wav=allocate(NULL,RECORD_MAX);
    size_t bytes=0,samples=0;
    const uint8_t *pcm=NULL;
    bool ok=wav && board_audio_copy_recorded_wav(wav,RECORD_MAX,&bytes)==ESP_OK &&
        voice_wav_validate(wav,bytes,VOICE_PRE_MAX_RECORD_SAMPLES,&pcm,&samples) &&
        ticket<UINT64_MAX && voice_buffer_begin(&recorded,++ticket,VOICE_BUFFER_RECORDING) &&
        voice_buffer_freeze_recording(&recorded,ticket,pcm,bytes-44,samples);
    if (wav) {
        voice_buffer_erase(wav,RECORD_MAX);
        free(wav);
    }
    const bool released=release_audio();
    ok=ok&&released&&!canceled(NULL)&&now_ms()<status_until&&voice_buffer_publish(&recorded,ticket);
    if (!ok) { clear_record(); }
    return ok;
}

/* The cursor contains nearly 1 KiB of metadata. Allocate it and the response
 * outside the network stack so TLS nesting does not inherit their frame. */
typedef struct {
    voice_multipart_t body;
    char json[513];
} upload_workspace_t;

static bool send_recording(void)
{
    static const char hex[]="0123456789abcdef";
    uint8_t random[16];
    esp_fill_random(random,sizeof(random));
    char boundary[33];
    for (unsigned i=0;i<sizeof(random);++i) {
        boundary[2*i]=hex[random[i]>>4];
        boundary[2*i+1]=hex[random[i]&15U];
    }
    boundary[32]=0;
    voice_buffer_erase(random,sizeof(random));
    upload_workspace_t *work=allocate(NULL,sizeof(*work));
    if (!work) {
        puts("[H13 adult] upload workspace allocation failed");
        clear_record();
        return false;
    }
    memset(work,0,sizeof(*work));
    char revision[24];
    snprintf(revision,sizeof(revision),"%" PRIu64,turn_id);
    char page_number[24]="1";
#ifdef ZHIYA_H13_PRODUCT
    if (page_active) { snprintf(page_number,sizeof(page_number),"%" PRIu64,active_page.page); }
#endif
    const voice_multipart_fields_t fields={"1",page_number,revision};
    printf("[H13 adult] upload prepare stack_low_water=%u B\n",(unsigned)uxTaskGetStackHighWaterMark(NULL));
    const bool prepared=voice_buffer_borrow(&recorded,ticket,VOICE_BUFFER_RECORDING) &&
        voice_multipart_init(&work->body,&recorded,ticket,boundary,fields);
    device_result_t result={0};
    bool accepted=false;
    if (prepared) {
        printf("[H13 adult] upload start bytes=%u stack_low_water=%u B\n",
               (unsigned)voice_multipart_content_length(&work->body),(unsigned)uxTaskGetStackHighWaterMark(NULL));
        accepted=json_call("recording",DEVICE_POST,NULL,&work->body,boundary,false,work->json,sizeof(work->json)-1,&result);
        printf("[H13 adult] upload end transport=%d cause=%d http=%u sent=%u elapsed_ms=%u sdk=%d tls=%d stack_low_water=%u B\n",
               (int)result.status,(int)result.cause,(unsigned)result.http_status,(unsigned)result.sent,
               (unsigned)result.elapsed_ms,result.sdk_error,result.tls_error,(unsigned)uxTaskGetStackHighWaterMark(NULL));
    } else {
        puts("[H13 adult] upload prepare failed");
    }
    voice_buffer_erase(work,sizeof(*work));
    release(NULL,work);
    clear_record();
    /* A lost POST is never retried. Poll the same numbered turn instead. */
    return prepared&&(accepted||result.sent);
}

typedef struct { uint8_t *data; size_t size,used; } download_t;
static device_status_t audio_headers(unsigned code,const char *mime,uint64_t length,void *context)
{
    download_t *d=context;
    if (code!=200 || strcmp(mime,"audio/wav") || length<46 || length>AUDIO_MAX || d->data) {
        return DEVICE_HTTP_PROTOCOL;
    }
    d->size=(size_t)length;
    d->data=allocate(NULL,d->size);
    return d->data?DEVICE_OK:DEVICE_RESOURCE;
}

static bool audio_bytes(const void *bytes,size_t size,void *context)
{
    download_t *d=context;
    if (!d->data||!size||size>d->size-d->used) { return false; }
    memcpy(d->data+d->used,bytes,size);
    d->used+=size;
    return true;
}

static bool download_audio(void)
{
    char url[160];
    device_request_t r;
    if (!build_request(&r,url,"audio",DEVICE_GET)||!demo_resource_try(DEMO_RESOURCE_NETWORK)) { return false; }
    r.deadline_ms=(int64_t)min64((uint64_t)r.deadline_ms,status_until);
    download_t d={0};
    r.kind=DEVICE_STREAM_RESPONSE;
    r.stream=audio_bytes;
    r.stream_headers=audio_headers;
    r.stream_limit=AUDIO_MAX;
    r.stream_context=&d;
    const device_result_t result=device_request(&r,NULL,0,canceled,NULL);
    demo_resource_release(DEMO_RESOURCE_NETWORK);
    const uint8_t *pcm=NULL;
    size_t samples=0;
    const uint64_t now=now_ms();
    const bool ok=result.status==DEVICE_OK&&d.data&&d.used==d.size&&
        voice_wav_validate(d.data,d.size,BOARD_AUDIO_MAX_SAMPLES,&pcm,&samples)&&
#ifdef ZHIYA_H13_PRODUCT
        (page_active || now+(samples+15U)/16U+700<status_until)&&!canceled(NULL);
#else
        now+(samples+15U)/16U+700<status_until&&!canceled(NULL);
#endif
    if (!ok) {
        if (d.data) { voice_buffer_erase(d.data,d.size); free(d.data); }
        return false;
    }
    play_wav=d.data;
    play_bytes=d.size;
    play_samples=samples;
    return true;
}

static bool update_remote(void)
{
    remote_t remote;
    if (!refresh(&remote)) { return false; }
    if (remote.state==R_CONFIRM && state==WAIT_ASR) {
        question=(unsigned)remote.question;
#ifdef ZHIYA_H13_PRODUCT
        if (page_active) {
            taskENTER_CRITICAL(&input_lock);
            if (!atomic_load(&page_abort)) {
                memcpy(confirm_text,remote.transcript,sizeof(confirm_text));
            }
            taskEXIT_CRITICAL(&input_lock);
            puts("[H13 product] Adult question ready for touch confirmation");
        }
        else
#endif
        { printf("[H13 adult] recognized fixed question=%u; 1=WHAT_HAPPENED 2=WHO; type h13 confirm\n",question); }
        set_state(CONFIRM);
        return true;
    }
    if (remote.state==R_AUDIO && state==WAIT_ANSWER && remote.question==question) {
        set_state(AUDIO_READY);
        return true;
    }
    return (state==WAIT_ASR&&(remote.state==R_READING||remote.state==R_ASR)) ||
        (state==CONFIRM&&remote.state==R_CONFIRM&&remote.question==question) ||
        (state==WAIT_ANSWER&&remote.state==R_ANSWER&&remote.question==question) ||
        (state==AUDIO_READY&&remote.state==R_AUDIO&&remote.question==question);
}

#ifdef ZHIYA_H13_PRODUCT
static bool prepare_page(bool read)
{
    remote_t remote;
    if (!current_page() || !refresh(&remote) ||
        (remote.state!=R_READY && !remote_cancel(false))) { return false; }
    char body[256],json[513]={0};
    const int length=snprintf(body,sizeof(body),
        "{\"bookId\":%" PRIu64 ",\"versionId\":%" PRIu64 ",\"pageNumber\":%" PRIu64
        ",\"turnId\":%" PRIu64 ",\"source\":\"%s\",\"textDigest\":\"%s\",\"kind\":\"%s\"}",
        active_page.book,active_page.version,active_page.page,turn_id,
        active_page.generation?"online":"local",active_page.digest,read?"read":"ask");
    if (length<1 || (size_t)length>=sizeof(body) || canceled(NULL)) { return false; }
    device_result_t result={0};
    const uint64_t started=now_ms();
    const bool accepted=json_call("page",DEVICE_POST,body,NULL,NULL,false,json,sizeof(json)-1,&result);
    const bool bound=accepted&&result.http_status==(read?202U:200U)&&decode_status(json,result.body_size,&remote)&&
        (read?(remote.state==R_ANSWER||remote.state==R_AUDIO):remote.state==R_READY)&&
        accept_remote(&remote,started,false);
    voice_buffer_erase(json,sizeof(json));
    /* Readout may already have dispatched when transport is lost. Only poll it. */
    if (read && (bound || (!accepted && result.sent && !result.http_status))) {
        question=1;
        next_poll=now_ms();
        set_state(WAIT_ANSWER);
        return true;
    }
    return !read&&bound;
}
#endif

bool h13_adult_owner_step(void)
{
    if (!initialized) {
        voice_buffer_init(&recorded,NULL,allocate,release);
        initialized=true;
    }
    if (atomic_load(&cancel_requested)) {
        finish(FAILED,true);
        return true;
    }
    if (!terminal(state)
#ifdef ZHIYA_H13_PRODUCT
        &&state!=ARMED
#endif
        && canceled(NULL)) {
        finish(FAILED,true);
        return true;
    }
    const action_t action=take_intent();
#ifdef ZHIYA_H13_PRODUCT
    if (state==ARMED&&session_until&&now_ms()>=session_until) { finish(FAILED,false); return true; }
#endif
    if (action==SETUP) {
        remote_t remote;
        if (state!=CONFIGURING||!refresh(&remote)||remote.state!=R_READY) { finish(FAILED,false); }
        else { set_state(ARMED); }
        return true;
    }
    if (action==RETRY && state==FAILED) {
        if (!valid_token(bearer)) { puts("[H13 adult] session token required; h13 setup"); return true; }
        set_state(CONFIGURING);
        remote_t remote;
        if (!refresh(&remote) || (remote.state!=R_READY && !remote_cancel(false))) { finish(FAILED,false); }
        else { set_state(ARMED); }
        return true;
    }
#ifdef ZHIYA_H13_PRODUCT
    if (action==PAGE_READ||action==PAGE_ASK) {
        const bool read=action==PAGE_READ;
        if (!prepare_page(read)) { finish(FAILED,true); }
        else if (!read) {
            const uint64_t now=now_ms();
            if (status_until<=now+1200 || !open_audio()) { finish(FAILED,true); }
            else {
                /* Keep online microphone reservations short so polling can resume. */
                capture_until=min64(status_until-700,now+(active_page.generation?2200:CAPTURE_MS));
                record_issued=false;
                set_state(STARTING);
            }
        }
        return true;
    }
#endif
    if (terminal(state)) { return true; }
    if (action==ABORT) { finish(FAILED,true); return true; }
    if (action==RECORD && state==ARMED) {
#ifdef ZHIYA_H13_PRODUCT
        puts("[H13 product] Select the page and start recording on the touchscreen");
        return true;
#else
        remote_t remote;
        if (!refresh(&remote)||remote.state!=R_READY||!open_audio()) { finish(FAILED,true); }
        else {
            const uint64_t now=now_ms();
            if (status_until<=now+1200) { finish(FAILED,true); }
            else {
                capture_until=min64(status_until-700,now+CAPTURE_MS);
                record_issued=false;
                set_state(STARTING);
            }
        }
        return true;
#endif
    }
    if (state==STARTING || state==RECORDING || state==STOPPING) {
        const board_audio_status_t a=board_audio_status();
        const uint64_t now=now_ms();
        if (a.state==BOARD_AUDIO_ERROR || now>=status_until) { finish(FAILED,true); return true; }
        if (state==STARTING) {
            if (now>=capture_until) { finish(FAILED,true); }
            else if (!record_issued&&a.state==BOARD_AUDIO_IDLE&&!a.pending) {
                if (board_audio_record()!=ESP_OK) { finish(FAILED,true); }
                else { record_issued=true; }
            } else if (record_issued&&a.state==BOARD_AUDIO_RECORDING) { set_state(RECORDING); }
        } else if (state==RECORDING&&(action==STOP||now>=capture_until)) {
            if (a.state==BOARD_AUDIO_RECORDING&&board_audio_stop()==ESP_OK) { set_state(STOPPING); }
            else if (a.state==BOARD_AUDIO_RECORDED) { set_state(STOPPING); }
            else { finish(FAILED,true); }
        } else if (state==STOPPING&&!a.pending&&a.state!=BOARD_AUDIO_RECORDING) {
            if (a.state!=BOARD_AUDIO_RECORDED||!freeze_recording()) { finish(FAILED,true); }
            else { retained_until=min64(session_until,now_ms()+RETAIN_MS); set_state(CAPTURED); }
        }
        return true;
    }
    if (state==CAPTURED) {
        if (now_ms()>=retained_until) { finish(FAILED,true); return true; }
        if (action==SEND
#ifdef ZHIYA_H13_PRODUCT
            ||page_active
#endif
            ) {
            remote_t remote;
            if (!refresh(&remote)||remote.state!=R_READY||!send_recording()) { finish(FAILED,true); }
            else { next_poll=now_ms(); set_state(WAIT_ASR); }
        } else if (now_ms()>=next_poll) {
            remote_t remote;
            if (!refresh(&remote)||remote.state!=R_READY) { finish(FAILED,true); }
        }
        return true;
    }
    if (state==CONFIRM&&action==ACCEPT) {
        remote_t remote;
        if (!refresh(&remote)||remote.state!=R_CONFIRM||remote.question!=question) {
            finish(FAILED,true); return true;
        }
        char body[64],json[513]={0};
        snprintf(body,sizeof(body),"{\"questionCode\":%u,\"turnId\":%" PRIu64 "}",question,turn_id);
        device_result_t result={0};
        const bool accepted=json_call("confirm",DEVICE_POST,body,NULL,NULL,false,json,sizeof(json)-1,&result);
        voice_buffer_erase(json,sizeof(json));
        if (!accepted&&!result.sent) { finish(FAILED,true); }
        else { next_poll=now_ms(); set_state(WAIT_ANSWER); }
        return true;
    }
    if (state==AUDIO_READY&&(action==PLAY
#ifdef ZHIYA_H13_PRODUCT
        ||page_active
#endif
        )) {
        remote_t remote;
        if (!refresh(&remote)||remote.state!=R_AUDIO||remote.question!=question||
            (!play_wav&&!download_audio())||!open_audio()) { finish(FAILED,true); }
        else { play_issued=false; set_state(PLAY_STARTING); }
        return true;
    }
    if (state==PLAY_STARTING||state==PLAYING) {
        const board_audio_status_t a=board_audio_status();
        const uint64_t now=now_ms();
        if (now>=status_until||a.state==BOARD_AUDIO_ERROR) { finish(FAILED,true); }
        else if (state==PLAY_STARTING&&!play_issued&&a.state==BOARD_AUDIO_IDLE&&!a.pending) {
#ifdef ZHIYA_H13_PRODUCT
            if (page_active) {
                const unsigned volume=product_device_status().volume;
                if (a.volume!=volume) {
                    if (board_audio_set_volume(volume)!=ESP_OK) { finish(FAILED,true); }
                    return true; /* wait for the audio owner to apply the setting */
                }
                play_chunk=(size_t)min64(play_samples-play_offset,active_page.generation?32000:64000);
                const int16_t *pcm=(const int16_t *)(play_wav+44)+play_offset;
                if (now+(play_chunk+15U)/16U+300>=status_until || canceled(NULL) ||
                    board_audio_play_pcm(pcm,play_chunk)!=ESP_OK) { finish(FAILED,true); }
                else { play_issued=true; set_state(PLAYING); }
                return true;
            }
#endif
            if (now+(play_samples+15U)/16U+300>=status_until ||
                board_audio_play_wav(play_wav,play_bytes)!=ESP_OK) { finish(FAILED,true); }
            else { play_issued=true; set_state(PLAYING); }
        } else if (state==PLAYING&&!a.pending&&a.state!=BOARD_AUDIO_PLAYING) {
#ifdef ZHIYA_H13_PRODUCT
            if (page_active && a.error==ESP_OK && (play_offset+=play_chunk)<play_samples) {
                if (release_audio()) { set_state(AUDIO_READY); }
                else { finish(FAILED,true); }
                return true;
            }
#endif
            finish(a.error==ESP_OK?DONE:FAILED,true);
        }
        return true;
    }
    if ((state==WAIT_ASR||state==CONFIRM||state==WAIT_ANSWER||state==AUDIO_READY)&&now_ms()>=next_poll) {
        if (!update_remote()) { finish(FAILED,true); }
    }
    return true;
}
