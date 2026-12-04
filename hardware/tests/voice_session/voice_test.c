#include "voice_session.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static voice_session_t s;
static uint64_t serial,t;
static voice_scope_t scope;
static void snap(uint64_t now) {
    scope.serial=++serial; scope.until_ms=now+8000;
    assert(voice_snapshot(&s,now,scope));
}
static void ready(unsigned caps) {
    voice_init(&s); serial=0; t=0;
    scope=(voice_scope_t){.generation=1,.session=2,.book=3,.version=4,.page=1,.visit=1,.revision=3,.caps=caps};
    snap(0); voice_actions(&s);
}
static void ack(void) {
    if(s.cleanup_ticket) assert(voice_cleanup_done(&s,s.cleanup_ticket));
    voice_actions(&s);
}
static void recorded(void) {
    assert(voice_press(&s,10,2010,&t)); assert(voice_audio_ready(&s,20,t));
    voice_release(&s,1020); assert(voice_actions(&s)&V_STOP_CAPTURE);
    assert(voice_recorded(&s,1040,t,16000));
    assert(!voice_paid(&s,1040,V_ASR,V_NO_QUESTION,"asr",2000,&t));
    snap(1050);
}
static void disabled(void) {
    ready(0); assert(s.state==V_DISABLED);
    assert(!voice_press(&s,1,1000,&t));
    assert(!voice_paid(&s,1,V_ASK,V_WHO,"a",1000,&t));
    ready(V_ASR); assert(!voice_paid(&s,1,V_ASK,V_WHO,"a",1000,&t));
}
static void early_release(void) {
    ready(V_CAPS); assert(voice_press(&s,1,1500,&t)); uint64_t old=t;
    voice_release(&s,2); assert(s.cleanup_ticket==old);
    assert(!voice_audio_ready(&s,3,old)); snap(4);
    assert(!voice_press(&s,5,2000,&t)); assert(!voice_cleanup_done(&s,old+1)); ack();
    assert(voice_press(&s,6,2000,&t)); assert(t!=old);
    assert(!voice_audio_ready(&s,7,old)); assert(voice_audio_ready(&s,8,t));
    voice_cancel(&s,9); assert(!voice_recorded(&s,10,t,8000));
}
static void record_limits(void) {
    ready(V_ASR); assert(!voice_press(&s,10,509,&t));
    assert(voice_press(&s,10,1000,&t)); assert(voice_audio_ready(&s,10,t));
    voice_release(&s,509); assert(!voice_recorded(&s,510,t,7984)); ack(); snap(511);
    assert(voice_press(&s,512,1012,&t)); assert(voice_audio_ready(&s,512,t));
    voice_tick(&s,1012); assert(s.state==V_STOPPING && (voice_actions(&s)&V_STOP_CAPTURE));
    assert(voice_recorded(&s,1013,t,8000));
    ready(V_ASR); assert(voice_press(&s,1,1001,&t)); assert(voice_audio_ready(&s,1,t));
    voice_release(&s,501); assert(!voice_recorded(&s,502,t,8001));
}
static void asr_confirm(void) {
    ready(V_CAPS); recorded(); assert(voice_paid(&s,1051,V_ASR,V_NO_QUESTION,"asr",3000,&t));
    assert(voice_asr_result(&s,1100,t,false,V_WHO)); snap(1101);
    assert(!voice_paid(&s,1102,V_ASK,V_WHO,"ask",2000,&t));
    voice_cancel(&s,1103); snap(1104); ack();
    assert(voice_paid(&s,1105,V_ASK,V_WHO,"ask",2000,&t));
    ready(V_CAPS); recorded(); assert(voice_paid(&s,1051,V_ASR,V_NO_QUESTION,"asr",3000,&t));
    assert(voice_asr_result(&s,1100,t,false,V_WHO)); snap(1101);
    assert(voice_select_fixed(&s,1102,V_WHAT_HAPPENED) && !s.reliable);
    assert(!voice_paid(&s,1102,V_ASK,V_WHO,"ask",2000,&t));
    assert(voice_paid(&s,1102,V_ASK,V_WHAT_HAPPENED,"ask",2000,&t));
    ready(V_CAPS); recorded(); assert(voice_paid(&s,1051,V_ASR,V_NO_QUESTION,"asr",3000,&t));
    assert(voice_asr_result(&s,1100,t,true,V_WHO));
    assert(!voice_paid(&s,1101,V_ASK,V_WHO,"ask",2000,&t)); snap(1102);
    assert(!voice_paid(&s,1103,V_ASK,V_WHAT_HAPPENED,"ask",2000,&t));
    assert(voice_paid(&s,1104,V_ASK,V_WHO,"ask",2000,&t));
}
static void answer(void) {
    ready(V_CAPS); assert(voice_paid(&s,1,V_ASK,V_WHO,"ask",2000,&t));
    assert(voice_ask_result(&s,2,t,22,4,true)); assert(s.state==V_WAIT_ANSWER);
    assert(!voice_answer_verified(&s,3,22)); scope.revision=4; snap(4);
    assert(voice_answer_verified(&s,5,22)); assert(s.state==V_ANSWER);
    assert(voice_paid(&s,6,V_TTS,V_NO_QUESTION,"tts",1000,&t));
    ready(V_CAPS); assert(voice_paid(&s,1,V_ASK,V_WHO,"ask",2000,&t));
    assert(voice_ask_result(&s,2,t,22,4,false)); scope.revision=4; snap(3);
    assert(!voice_answer_verified(&s,4,22)); assert(!s.answer_event);
    ready(V_CAPS); assert(voice_paid(&s,1,V_ASK,V_WHO,"ask",2000,&t));
    assert(voice_ask_result(&s,2,t,22,4,true)); scope.revision=4; scope.visit=2; snap(3);
    assert(!voice_answer_verified(&s,4,22));
}
static void tts(void) {
    ready(V_TTS); assert(voice_paid(&s,1,V_TTS,V_NO_QUESTION,"tts",2000,&t));
    assert(voice_tts_result(&s,2,t,9000)); assert(!voice_fetch(&s,3,1000,&t)); snap(4);
    assert(voice_fetch(&s,5,1000,&t)); assert(voice_downloaded(&s,6,t,true,16000));
    assert(!voice_play(&s,7,1500,&t)); snap(8);
    assert(!voice_play(&s,9,1008,&t)); assert(voice_play(&s,9,1100,&t));
    assert(voice_played(&s,1010,t)); assert(s.state==V_READY && s.cleanup_ticket);
    ready(V_TTS); assert(voice_paid(&s,1,V_TTS,V_NO_QUESTION,"tts",2000,&t));
    assert(voice_tts_result(&s,2,t,9000)); snap(3); assert(voice_fetch(&s,4,1000,&t));
    assert(!voice_downloaded(&s,5,t,false,16000)); assert(s.state==V_READY);
}
static void deadline(void) {
    ready(V_CAPS); assert(voice_press(&s,6000,8000,&t)); assert(voice_audio_ready(&s,6001,t));
    voice_tick(&s,8000); assert(!s.authorized && s.state==V_DISABLED && s.cleanup_ticket==t);
    assert((voice_actions(&s)&(V_CLEAR|V_CANCEL_IO|V_DROP_BUFFERS))==(V_CLEAR|V_CANCEL_IO|V_DROP_BUFFERS));
    assert(!voice_recorded(&s,8001,t,16000)); assert(!voice_snapshot(&s,8002,scope));
    ack(); snap(8003); assert(s.state==V_READY);
    voice_tick(&s,8002); assert(s.clock_fault && !s.authorized);
    scope.serial=++serial; scope.until_ms=16000; assert(!voice_snapshot(&s,8004,scope));
}
static void unknown(void) {
    ready(V_CAPS); assert(voice_paid(&s,1,V_ASK,V_WHO,"original",1000,&t)); uint64_t old=t;
    voice_paid_failure(&s,2,t,false,5); assert(s.state==V_UNKNOWN && s.pending);
    assert(!voice_query(&s,3,1000,&t)); snap(4);
    voice_invalidate(&s,5,false); snap(6);
    assert(!voice_query(&s,5001,6000,&t)); assert(voice_query(&s,5002,6000,&t));
    assert(strcmp(voice_query_key(&s,t),"original")==0);
    assert(!voice_ask_result(&s,5003,old,22,4,true));
    voice_query_result(&s,5004,t,false,0); snap(5005);
    assert(!voice_paid(&s,5006,V_ASK,V_WHO,"new",6000,&t));
    assert(voice_query(&s,5006,6000,&t)); voice_query_result(&s,5007,t,false,0); snap(5008);
    assert(voice_query(&s,5009,6000,&t)); voice_query_result(&s,5010,t,false,0); snap(5011);
    assert(!voice_query(&s,5012,6000,&t)); assert(s.pending);
    voice_invalidate(&s,5013,true); assert(!s.pending && !s.key[0]);
}
static void revoke_and_timeout(void) {
    ready(V_CAPS); assert(voice_paid(&s,1,V_ASK,V_WHO,"a",1000,&t));
    voice_tick(&s,1000); assert(s.pending && s.state==V_UNKNOWN && s.cleanup_ticket==t);
    assert(!voice_ask_result(&s,1001,t,22,4,true)); ack(); snap(1002);
    assert(voice_query(&s,1003,2000,&t)); voice_query_result(&s,1004,t,true,0);
    assert(!s.pending && !s.key[0]); assert(!voice_paid(&s,1005,V_ASK,V_WHO,"b",2000,&t));
    snap(1006); assert(voice_paid(&s,1007,V_ASK,V_WHO,"b",2000,&t));
    voice_invalidate(&s,1008,true); assert(!s.pending && !s.authorized && !s.key[0]);
    assert(!voice_ask_result(&s,1009,t,22,4,true));
}
static void scope_and_query_window(void) {
    ready(V_CAPS); assert(voice_paid(&s,1,V_ASK,V_WHO,"a",1000,&t));
    voice_paid_failure(&s,2,t,false,0); snap(3);
    snap(9999); assert(!voice_query(&s,10000,10003,&t));
    assert(voice_query(&s,10000,10002,&t)); voice_query_result(&s,10001,t,false,0);
    snap(10002); assert(!voice_query(&s,10002,10003,&t));
    voice_invalidate(&s,10003,true); scope.serial=++serial; scope.until_ms=18000;
    assert(!voice_snapshot(&s,10004,scope)); scope.generation=2; snap(10005); ack();
    assert(s.authorized && !s.pending);
    voice_invalidate(&s,10006,false); scope.revision=2; scope.serial=++serial;
    scope.until_ms=18000; assert(!voice_snapshot(&s,10007,scope));
    scope.revision=3; snap(10008); assert(voice_paid(&s,10009,V_ASK,V_WHO,"b",11000,&t));
    uint64_t old=t; scope.capability_revision=1; scope.caps=V_ASR; snap(10010);
    assert(!voice_ask_result(&s,10011,old,22,4,true)); assert(s.cleanup_ticket==old);
}
static void invalid_inputs(void) {
    ready(V_CAPS); voice_scope_t bad=scope; bad.serial=2; bad.caps=8;
    assert(!voice_snapshot(&s,1,bad)); bad=scope; bad.serial=2; bad.until_ms=9000;
    assert(!voice_snapshot(&s,2,bad)); bad=scope; bad.serial=2; bad.revision=2;
    assert(!voice_snapshot(&s,3,bad));
    assert(!voice_paid(&s,4,V_ASK,V_WHO,"bad key",1000,&t));
    assert(!voice_paid(&s,5,V_ASK,V_WHO,"a",3006,&t));
    assert(voice_paid(&s,6,V_ASK,V_WHO,"a",1000,&t));
    voice_paid_failure(&s,7,t,true,UINT32_MAX); snap(8);
    assert(!voice_paid(&s,9,V_ASK,V_WHO,"b",1000,&t));
}
int main(void) {
    void (*tests[])(void)={disabled,early_release,record_limits,asr_confirm,answer,tts,deadline,unknown,revoke_and_timeout,scope_and_query_window,invalid_inputs};
    for(size_t i=0;i<sizeof(tests)/sizeof(tests[0]);++i) tests[i]();
    printf("H13-PRE: %u scenario groups PASS\n",(unsigned)(sizeof(tests)/sizeof(tests[0]))); return 0;
}
