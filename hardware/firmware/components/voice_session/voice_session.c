#include "voice_session.h"
#include <string.h>

#define MAX_ID UINT64_C(9007199254740991)
static uint64_t after(uint64_t a, uint64_t b) { return b > UINT64_MAX-a ? UINT64_MAX : a+b; }
static void wipe(void *p, size_t n) { volatile unsigned char *b=p; while(n--) *b++=0; }
static bool question(voice_question_t q) { return q==V_WHAT_HAPPENED || q==V_WHO; }
static bool id(uint64_t n) { return n && n<=MAX_ID; }
static bool same_visit(voice_scope_t a, voice_scope_t b) {
    return a.generation==b.generation && a.session==b.session && a.book==b.book &&
        a.version==b.version && a.page==b.page && a.visit==b.visit &&
        a.capability_revision==b.capability_revision && a.caps==b.caps;
}
static void forget_pending(voice_session_t *s) {
    s->pending=false; s->paid_kind=0; s->queries=0; s->query_until=0;
    wipe(s->key,sizeof(s->key)); wipe(&s->pending_scope,sizeof(s->pending_scope));
}
static void clear(voice_session_t *s) {
    if(s->ticket) s->cleanup_ticket=s->ticket;
    else if(s->samples || s->media_until || s->answer_event) s->cleanup_ticket=s->sequence;
    if(s->pending && !s->query_until) s->query_until=after(s->last_ms,10000);
    s->ticket=0; s->deadline=0; s->samples=0; s->answer_event=0; s->answer_revision=0;
    s->media_until=0; s->capture_start=0; s->capture_end=0; s->question=V_NO_QUESTION; s->reliable=false;
    s->confirmed=false;
    s->fresh_after=s->last_serial;
    s->actions |= V_CLEAR|V_CANCEL_IO|V_DROP_BUFFERS;
    s->actions &= ~V_STOP_CAPTURE;
    s->state=!s->authorized || !s->scope.caps ? V_DISABLED : s->pending ? V_UNKNOWN : V_READY;
}
static void hide(voice_session_t *s, bool terminal) {
    s->authorized=false;
    if(terminal) { s->blocked_generation=s->last_generation; forget_pending(s); }
    clear(s); wipe(&s->scope,sizeof(s->scope));
}
void voice_init(voice_session_t *s) { memset(s,0,sizeof(*s)); }
void voice_tick(voice_session_t *s, uint64_t now) {
    if(now<s->last_ms) { s->clock_fault=true; hide(s,true); return; }
    s->last_ms=now;
    if(!s->authorized) return;
    if(now>=s->scope.until_ms) { hide(s,false); return; }
    if(s->media_until && now>=s->media_until) { clear(s); return; }
    if(s->ticket && now>=s->deadline) {
        if(s->state==V_RECORDING) {
            s->state=V_STOPPING; s->deadline=s->scope.until_ms; s->actions|=V_STOP_CAPTURE;
        } else clear(s);
    }
}
bool voice_snapshot(voice_session_t *s, uint64_t now, voice_scope_t a) {
    voice_tick(s,now);
    if(s->clock_fault || !a.serial || a.serial<=s->last_serial || !a.generation || a.generation<=s->blocked_generation ||
       a.generation<s->last_generation || !a.visit ||
       !id(a.session)||!id(a.book)||!id(a.version)||!id(a.page)||a.revision>MAX_ID||
       a.capability_revision>MAX_ID||(a.caps&~V_CAPS)||a.until_ms<=now||a.until_ms-now>8000) return false;
    if(a.generation==s->last_generation && a.revision<s->last_revision) return false;
    bool same=s->authorized && same_visit(s->scope,a);
    bool answer=same && s->state==V_WAIT_ANSWER && a.revision==s->answer_revision;
    if(s->pending && !same_visit(s->pending_scope,a)) forget_pending(s);
    if(!same || (a.revision!=s->scope.revision && !answer)) clear(s);
    s->scope=a; s->last_serial=a.serial; s->authorized=true;
    s->last_generation=a.generation; s->last_revision=a.revision;
    if(!a.caps) s->state=V_DISABLED;
    else if(s->state==V_DISABLED || s->state==V_UNKNOWN || s->state==V_READY)
        s->state=s->pending ? V_UNKNOWN : V_READY;
    return true;
}
void voice_invalidate(voice_session_t *s,uint64_t now,bool terminal) { voice_tick(s,now); hide(s,terminal); }
void voice_cancel(voice_session_t *s,uint64_t now) { voice_tick(s,now); clear(s); }
unsigned voice_actions(voice_session_t *s) { unsigned a=s->actions; s->actions=0; return a; }
bool voice_cleanup_done(voice_session_t *s,uint64_t t) {
    if(!t || t!=s->cleanup_ticket) return false;
    s->cleanup_ticket=0; return true;
}
static bool current(voice_session_t *s,uint64_t t,voice_state_t state) { return t && t==s->ticket && s->state==state; }
bool voice_ticket_current(voice_session_t *s,uint64_t now,uint64_t t) {
    voice_tick(s,now); return s->authorized && t && t==s->ticket && now<s->deadline;
}
static bool available(voice_session_t *s,unsigned cap) {
    return s->authorized && (s->scope.caps&cap) && !s->ticket && !s->cleanup_ticket;
}
static bool start(voice_session_t *s,uint64_t now,uint64_t end,voice_state_t state,uint64_t *t) {
    if(!t||s->sequence==UINT64_MAX||end<=now||end>s->scope.until_ms||s->ticket||s->cleanup_ticket) return false;
    s->ticket=++s->sequence; *t=s->ticket; s->deadline=end; s->state=state; return true;
}
static void done(voice_session_t *s,voice_state_t state) { s->ticket=0; s->deadline=0; s->state=state; }
static void refresh(voice_session_t *s) { s->fresh_after=s->last_serial; s->actions|=V_REFRESH; }
static bool fresh(voice_session_t *s) { return s->last_serial>s->fresh_after; }
bool voice_press(voice_session_t *s,uint64_t now,uint64_t end,uint64_t *t) {
    voice_tick(s,now);
    return s->state==V_READY && available(s,V_ASR) && !s->pending && fresh(s) && end>now &&
        end-now>=500 && end-now<=10000 && start(s,now,end,V_STARTING,t);
}
bool voice_audio_ready(voice_session_t *s,uint64_t now,uint64_t t) {
    voice_tick(s,now);
    if(!current(s,t,V_STARTING)) return false;
    if(s->deadline-now<500) { clear(s); return false; }
    s->capture_start=now; s->capture_end=s->deadline; s->state=V_RECORDING; return true;
}
void voice_release(voice_session_t *s,uint64_t now) {
    voice_tick(s,now);
    if(s->state==V_STARTING) clear(s);
    else if(s->state==V_RECORDING) { s->capture_end=now; s->state=V_STOPPING; s->deadline=s->scope.until_ms; s->actions|=V_STOP_CAPTURE; }
}
bool voice_recorded(voice_session_t *s,uint64_t now,uint64_t t,size_t samples) {
    voice_tick(s,now);
    if(!current(s,t,V_STOPPING)) return false;
    done(s,V_READY); s->actions &= ~V_STOP_CAPTURE;
    if(samples<8000 || samples>160000 || samples>(s->capture_end-s->capture_start)*16) { clear(s); return false; }
    s->samples=samples; s->state=V_RECORDED; refresh(s); return true;
}
static bool key_valid(const char *k) {
    if(!k) return false;
    for(size_t i=0;i<=64;i++) {
        char c=k[i]; if(!c) return i!=0;
        if(!((c>='A'&&c<='Z')||(c>='a'&&c<='z')||(c>='0'&&c<='9')||c=='_'||c=='-')) return false;
    }
    return false;
}
bool voice_paid(voice_session_t *s,uint64_t now,unsigned kind,voice_question_t q,const char *key,uint64_t end,uint64_t *t) {
    voice_tick(s,now);
    if(s->pending||!fresh(s)||!key_valid(key)||!available(s,kind)||end<=now||end-now>3000||now<s->retry_at) return false;
    voice_state_t next;
    if(kind==V_ASR && s->state==V_RECORDED && q==V_NO_QUESTION) next=V_RECOGNIZING;
    else if(kind==V_ASK && question(q) && (s->state==V_READY ||
            (s->state==V_CONFIRM && (s->reliable || s->confirmed) && q==s->question))) next=V_ASKING;
    else if(kind==V_TTS && q==V_NO_QUESTION && (s->state==V_READY || s->state==V_ANSWER)) next=V_SYNTHESIZING;
    else return false;
    if(!start(s,now,end,next,t)) return false;
    s->paid_kind=kind; s->pending=true; s->pending_scope=s->scope; strcpy(s->key,key);
    s->query_until=0; s->queries=0; return true;
}
bool voice_asr_result(voice_session_t *s,uint64_t now,uint64_t t,bool reliable,voice_question_t q) {
    voice_tick(s,now); if(!current(s,t,V_RECOGNIZING)) return false;
    forget_pending(s); done(s,V_CONFIRM); s->samples=0; s->actions|=V_DROP_BUFFERS;
    s->reliable=reliable && question(q); s->question=s->reliable?q:V_NO_QUESTION; refresh(s); return true;
}
bool voice_select_fixed(voice_session_t *s,uint64_t now,voice_question_t q) {
    voice_tick(s,now);
    if(s->state!=V_CONFIRM || !s->authorized || !question(q)) return false;
    s->question=q; s->confirmed=true;
    return true;
}
bool voice_ask_result(voice_session_t *s,uint64_t now,uint64_t t,uint64_t event,uint64_t rev,bool generated) {
    voice_tick(s,now); if(!current(s,t,V_ASKING)) return false;
    if(!id(event)||rev>MAX_ID||rev!=s->scope.revision+1) { clear(s); return false; }
    forget_pending(s); done(s,V_WAIT_ANSWER); s->answer_event=generated?event:0; s->answer_revision=rev;
    s->question=V_NO_QUESTION; s->reliable=false; refresh(s); return true;
}
bool voice_answer_verified(voice_session_t *s,uint64_t now,uint64_t event) {
    voice_tick(s,now);
    if(s->state!=V_WAIT_ANSWER||!fresh(s)||s->scope.revision!=s->answer_revision) return false;
    if(!event||event!=s->answer_event) { clear(s); return false; }
    s->state=V_ANSWER; return true;
}
bool voice_tts_result(voice_session_t *s,uint64_t now,uint64_t t,uint64_t until) {
    voice_tick(s,now); if(!current(s,t,V_SYNTHESIZING)) return false;
    if(until<=now) { clear(s); return false; }
    forget_pending(s); done(s,V_FETCH); s->media_until=until; refresh(s); return true;
}
bool voice_fetch(voice_session_t *s,uint64_t now,uint64_t end,uint64_t *t) {
    voice_tick(s,now); return s->state==V_FETCH && available(s,V_TTS) && fresh(s) &&
        end>now && end-now<=3000 && end<=s->media_until && start(s,now,end,V_DOWNLOADING,t);
}
bool voice_downloaded(voice_session_t *s,uint64_t now,uint64_t t,bool valid,size_t samples) {
    voice_tick(s,now); if(!current(s,t,V_DOWNLOADING)) return false;
    done(s,V_READY); if(!valid||!samples||samples>240000) { clear(s); return false; }
    s->samples=samples; s->state=V_PLAY_READY; refresh(s); return true;
}
bool voice_play(voice_session_t *s,uint64_t now,uint64_t end,uint64_t *t) {
    voice_tick(s,now); return s->state==V_PLAY_READY && available(s,V_TTS) && fresh(s) &&
        end>now && end<=s->media_until && (s->samples+15)/16<=end-now && start(s,now,end,V_PLAYING,t);
}
bool voice_played(voice_session_t *s,uint64_t now,uint64_t t) {
    voice_tick(s,now); if(!current(s,t,V_PLAYING)) return false;
    done(s,V_READY); clear(s); return true;
}
static void backoff(voice_session_t *s,uint64_t now,uint32_t seconds) {
    uint64_t end=after(now,(uint64_t)seconds*1000); if(end>s->retry_at) s->retry_at=end;
}
void voice_paid_failure(voice_session_t *s,uint64_t now,uint64_t t,bool definite,uint32_t seconds) {
    voice_tick(s,now);
    if(!s->pending||!t||s->ticket!=t||(s->state!=V_RECOGNIZING&&s->state!=V_ASKING&&s->state!=V_SYNTHESIZING)) return;
    backoff(s,now,seconds); if(definite) forget_pending(s);
    done(s,V_READY); clear(s); refresh(s);
}
bool voice_query(voice_session_t *s,uint64_t now,uint64_t end,uint64_t *t) {
    voice_tick(s,now);
    if(s->state!=V_UNKNOWN||!s->pending||!available(s,s->paid_kind)||!fresh(s)||
       !same_visit(s->scope,s->pending_scope)||s->queries>=3||now<s->retry_at||end<=now||
       end-now>3000||end>s->query_until||!start(s,now,end,V_QUERYING,t)) return false;
    ++s->queries; return true;
}
const char *voice_query_key(const voice_session_t *s,uint64_t t) {
    return t && t==s->ticket && s->state==V_QUERYING && s->pending?s->key:NULL;
}
void voice_query_result(voice_session_t *s,uint64_t now,uint64_t t,bool terminal,uint32_t seconds) {
    voice_tick(s,now); if(!current(s,t,V_QUERYING)) return;
    backoff(s,now,seconds); if(terminal) forget_pending(s);
    done(s,s->pending?V_UNKNOWN:V_READY); refresh(s);
}
