#include "voice_wire.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define ENV(data) "{\"data\":" data ",\"requestId\":\"fixture\"}"
#define AUDIO "/api/v1/devices/me/media/audio-0123456789abcdefghijklmnopqrstuv"
static void *alloc(void *ctx,size_t n) { (void)ctx; return malloc(n); }
static void release(void *ctx,void *p) { (void)ctx; free(p); }
static bool decode(voice_wire_reply_t *out, voice_wire_kind_t kind,bool receipt,unsigned status,const char *s)
{ return voice_wire_decode(out,kind,receipt,status,s,strlen(s)); }
typedef struct { size_t bytes; unsigned checks, stop_after; bool fail; } pump_t;
static bool live(void *ctx)
{
    pump_t *p = ctx;
    ++p->checks;
    return !p->stop_after || p->checks < p->stop_after;
}
static bool sink(void *ctx, const void *bytes, size_t n)
{
    pump_t *p = ctx;
    assert(bytes && n && n <= 512);
    if (p->fail) return false;
    p->bytes += n;
    return true;
}
int main(void)
{
    voice_wire_plan_t p;
    voice_wire_reply_t reply;
    assert(voice_wire_ask(&p,1,0,"one",V_WHO));
    assert(p.method==DEVICE_POST && !p.key[0] && p.bytes==strlen(p.json));
    assert(!strcmp(p.json,"{\"pageNumber\":1,\"expectedRevision\":0,\"clientEventId\":\"one\",\"inputText\":\"故事里有谁？\"}"));
    assert(!voice_wire_ask(&p,1,0,"a\r\n",V_WHO) && !p.bytes);
    assert(!voice_wire_ask(&p,1,0,"one",V_NO_QUESTION));
    assert(!voice_wire_ask(&p,DEVICE_MAX_ID+1,0,"one",V_WHO));
    assert(voice_wire_tts(&p,1,2,3,"speech1") && !strcmp(p.key,"speech1"));
    const unsigned char ca[]="fixture";
    char url[192];
    device_request_t request;
    assert(voice_wire_request(&p,"https://192.168.2.5","fixture",ca,sizeof(ca),1000,999,
                              url,sizeof(url),NULL,NULL,NULL,&request));
    assert(request.mode==DEVICE_ISOLATED_VOICE_HTTPS && request.body==p.json &&
           !strcmp(request.idempotency_key,"speech1") && !request.upload &&
           !strcmp(url,"https://192.168.2.5/api/v1/devices/me/voice/syntheses"));
    assert(!strcmp(p.json,"{\"readingSessionId\":1,\"pageNumber\":2,\"revision\":3}"));
    assert(voice_wire_receipt(&p,VW_ASK,"one") && p.method==DEVICE_GET && !p.bytes);
    assert(!strcmp(p.path,"/api/v1/devices/me/paid-operations/ask"));
    assert(!voice_wire_receipt(&p,VW_AUDIO,"one") && !p.path[0]);
    assert(voice_wire_audio(&p,AUDIO) && !p.bytes && !p.key[0]);
    assert(!voice_wire_audio(&p,"https://example.test" AUDIO));
    assert(!voice_wire_audio(&p,AUDIO "?x=1"));
    assert(!voice_wire_audio(&p,"/api/v1/devices/me/media/image-0123456789abcdefghijklmnopqrstuv"));
    puts("PASS fixed paths, strict fields, original keys, no arbitrary text or URL");
    assert(voice_wire_ask(&p,1,0,"one",V_WHO));
    size_t expected=p.bytes;
    pump_t pump={0};
    assert(voice_wire_send_body(&p,live,sink,&pump) && pump.bytes==expected && !p.bytes);
    assert(!voice_wire_send_body(&p,live,sink,&pump)); /* no replay */
    assert(voice_wire_ask(&p,1,0,"one",V_WHO));
    pump=(pump_t){.stop_after=2};
    assert(!voice_wire_send_body(&p,live,sink,&pump) && !pump.bytes && !p.bytes);
    assert(voice_wire_tts(&p,1,2,3,"speech1"));
    pump=(pump_t){.fail=true};
    assert(!voice_wire_send_body(&p,live,sink,&pump) && !p.bytes);
    puts("PASS one-shot body pump and cancellation before sink");
    voice_buffer_t slot;
    static unsigned char pcm[16000];
    voice_buffer_init(&slot,NULL,alloc,release);
    assert(voice_buffer_begin(&slot,1,VOICE_BUFFER_RECORDING));
    assert(voice_buffer_freeze_recording(&slot,1,pcm,sizeof(pcm),8000));
    assert(voice_buffer_publish(&slot,1)&&voice_buffer_borrow(&slot,1,VOICE_BUFFER_RECORDING));
    assert(voice_wire_asr(&p,1,2,3,"rec1","WireTest",&slot,1));
    assert(!strcmp(p.mime,"multipart/form-data; boundary=WireTest"));
    assert(voice_wire_request(&p,"https://192.168.2.5","fixture",ca,sizeof(ca),1000,999,
                              url,sizeof(url),NULL,NULL,NULL,&request));
    assert(request.upload==voice_wire_upload && request.upload_context==&p && !request.body &&
           !strcmp(request.multipart_boundary,"WireTest") && request.body_size==p.bytes);
    assert(p.bytes>16044 && p.bytes<400*1024 && !strcmp(p.key,"rec1"));
    pump=(pump_t){0};
    assert(request.upload(request.upload_context,live,sink,&pump) && pump.bytes==request.body_size);
    assert(!strcmp(request.idempotency_key,"rec1") && !strcmp(request.multipart_boundary,"WireTest"));
    assert(!request.upload(request.upload_context,live,sink,&pump) && pump.bytes==request.body_size);
    assert(voice_wire_asr(&p,1,2,3,"rec1","WireTest",&slot,1));
    unsigned char chunk[32];size_t written;
    assert(voice_multipart_read(&p.multipart,chunk,sizeof(chunk),&written)==VOICE_MULTIPART_DATA);
    pump=(pump_t){0};
    assert(!voice_wire_send_body(&p,live,sink,&pump) && !pump.bytes); /* partial cursor cannot replay */
    assert(voice_wire_asr(&p,1,2,3,"rec1","WireTest",&slot,1));
    expected=p.bytes;
    assert(voice_wire_send_body(&p,live,sink,&pump) && pump.bytes==expected && !p.bytes);
    assert(voice_wire_asr(&p,1,2,3,"rec1","WireTest",&slot,1));
    pump=(pump_t){.stop_after=4};
    assert(!voice_wire_send_body(&p,live,sink,&pump) && pump.bytes && pump.bytes<expected && !p.bytes);
    assert(voice_wire_asr(&p,1,2,3,"rec1","WireTest",&slot,1));
    assert(voice_buffer_cancel(&slot,1));
    assert(voice_multipart_read(&p.multipart,chunk,sizeof(chunk),&written)==VOICE_MULTIPART_STOPPED);
    assert(voice_buffer_end(&slot,1));
    assert(!voice_wire_asr(&p,1,2,3,"rec1","WireTest",&slot,1));
    puts("PASS multipart plan and canceled lease");
    assert(decode(&reply,VW_ASR,false,200,ENV("{\"text\":\"故事里有谁？\",\"status\":\"RECOGNIZED\",\"reliable\":false}")));
    assert(reply.question==V_WHO && !reply.reliable);
    assert(!decode(&reply,VW_ASR,false,201,ENV("{\"text\":\"x\",\"status\":\"RECOGNIZED\",\"reliable\":true}")));
    assert(!reply.text[0]);
    assert(!decode(&reply,VW_ASR,false,200,ENV("{\"text\":\"x\",\"status\":\"RECOGNIZED\",\"reliable\":1}")));
    assert(!decode(&reply,VW_ASR,false,200,ENV("{\"text\":\"x\",\"text\":\"y\",\"status\":\"RECOGNIZED\",\"reliable\":false}")));
    assert(decode(&reply,VW_ASK,false,201,ENV("{\"interactionEventId\":7,\"revision\":2,\"status\":\"FALLBACK\",\"outputText\":\"fixture\"}")));
    assert(reply.answer==VW_FALLBACK && reply.event==7 && reply.revision==2);
    assert(!decode(&reply,VW_ASK,false,201,ENV("{\"interactionEventId\":9007199254740992,\"revision\":2,\"status\":\"GENERATED\",\"outputText\":\"x\"}")));
    assert(!decode(&reply,VW_ASK,false,201,ENV("{\"interactionEventId\":7,\"revision\":2.0,\"status\":\"GENERATED\",\"outputText\":\"x\"}")));
    assert(!decode(&reply,VW_ASK,false,201,ENV("{\"interactionEventId\":7,\"revision\":2,\"status\":\"GENERATED\",\"outputText\":\"x\",\"extra\":0}")));
    puts("PASS strict ASR/ASK success DTOs, exact integers, fallback remains fallback");
    assert(decode(&reply,VW_TTS,false,201,ENV("{\"audioUrl\":\"" AUDIO "\",\"expiresAt\":\"2024-02-29T00:00:00.123456Z\"}")));
    assert(reply.expires_utc_ms==UINT64_C(1709164800123));
    assert(!decode(&reply,VW_TTS,false,201,ENV("{\"audioUrl\":\"" AUDIO "\",\"expiresAt\":\"2023-02-29T00:00:00Z\"}")));
    assert(!decode(&reply,VW_TTS,false,201,ENV("{\"audioUrl\":\"https://example.test" AUDIO "\",\"expiresAt\":\"2024-02-29T00:00:00Z\"}")));
    assert(decode(&reply,VW_TTS,true,200,ENV("{\"state\":\"SUCCEEDED\",\"result\":null}")) && reply.receipt==VW_NO_RESULT);
    assert(decode(&reply,VW_ASK,true,200,ENV("{\"state\":\"SUCCEEDED\",\"result\":{\"interactionEventId\":7,\"revision\":2,\"status\":\"FALLBACK\",\"outputText\":\"fixture\"}}")));
    assert(reply.receipt==VW_RESULT && reply.answer==VW_FALLBACK);
    assert(decode(&reply,VW_ASR,true,200,ENV("{\"state\":\"FAILED\",\"error\":{\"code\":\"DEPENDENCY_UNAVAILABLE\",\"message\":\"fixture\"}}")) && reply.receipt==VW_FAILED);
    assert(!decode(&reply,VW_ASK,true,504,ENV("{\"state\":\"SUCCEEDED\",\"result\":null}")));
    assert(!decode(&reply,VW_ASK,true,200,ENV("{\"state\":\"UNKNOWN\",\"result\":null}")));
    puts("PASS UTC, relative audio path, read-only receipts, null and unknown distinction");
    return 0;
}
