#include "voice_wire.h"
#include "device_json.h"
#include <string.h>

#define FIELD(o, k) cJSON_GetObjectItemCaseSensitive((o), (k))
static bool shape(const cJSON *o, int n)
{
    return cJSON_IsObject(o) && cJSON_GetArraySize(o) == n;
}
static const char *text(const cJSON *o, const char *key, size_t min, size_t max)
{
    const char *s = cJSON_GetStringValue(FIELD(o, key));
    if (!s) return NULL;
    size_t n = strlen(s);
    return n >= min && n <= max ? s : NULL;
}
static bool literal(const cJSON *o, const char *key, const char *expected)
{
    const char *s = text(o, key, 1, 64);
    return s && !strcmp(s, expected);
}
static int digits(const char *s, size_t n)
{
    int v = 0;
    for (size_t i = 0; i < n; ++i) {
        if (s[i] < '0' || s[i] > '9') return -1;
        v = v * 10 + s[i] - '0';
    }
    return v;
}
static bool leap(int y) { return y % 4 == 0 && (y % 100 != 0 || y % 400 == 0); }
/* B6a emits UTC ISO-8601 with Z, optionally fractional seconds. Floor rather
 * than extend expiry. Caller converts to its trusted monotonic deadline. */
static bool utc(const char *s, uint64_t *out)
{
    static const int days[] = {31,28,31,30,31,30,31,31,30,31,30,31};
    if (!s || strlen(s) < 20 || s[4]!='-' || s[7]!='-' || s[10]!='T' ||
        s[13]!=':' || s[16]!=':') return false;
    int y=digits(s,4), m=digits(s+5,2), d=digits(s+8,2);
    int h=digits(s+11,2), n=digits(s+14,2), sec=digits(s+17,2);
    if (y<1970 || m<1 || m>12 || d<1 || d>days[m-1]+(m==2 && leap(y)) ||
        h<0 || h>23 || n<0 || n>59 || sec<0 || sec>59) return false;
    const char *z=s+19;
    unsigned ms=0;
    if (*z=='.') {
        const char *f=++z;
        while (*z>='0' && *z<='9') ++z;
        if (z==f || z-f>9) return false;
        for (int i=0;i<3;++i) ms=ms*10U+(i<z-f?(unsigned)(f[i]-'0'):0U);
    }
    if (strcmp(z,"Z") && strcmp(z,"+00:00")) return false;
    uint64_t total=(uint64_t)(y-1970)*365U;
    total+=(y-1)/4-(y-1)/100+(y-1)/400-(1969/4-1969/100+1969/400);
    for (int i=1;i<m;++i) total+=days[i-1]+(i==2 && leap(y));
    *out=(((total+(unsigned)(d-1))*24U+(unsigned)h)*60U*60U+
          (unsigned)(n*60+sec))*1000U+ms;
    return true;
}
static void wipe_tree(cJSON *node)
{
    for (;node;node=node->next) {
        wipe_tree(node->child);
        if (node->valuestring) voice_buffer_erase(node->valuestring,strlen(node->valuestring));
        if (node->string) voice_buffer_erase(node->string,strlen(node->string));
    }
}
static bool audio_path(const char *s)
{
    static const char prefix[]="/api/v1/devices/me/media/audio-";
    if (!s || strlen(s)!=sizeof(prefix)-1+32 || memcmp(s,prefix,sizeof(prefix)-1)) return false;
    for (s+=sizeof(prefix)-1;*s;++s)
        if (!((*s>='a'&&*s<='z')||(*s>='A'&&*s<='Z')||(*s>='0'&&*s<='9')||*s=='_'||*s=='-'))
            return false;
    return true;
}
static bool result(voice_wire_reply_t *out, voice_wire_kind_t kind, const cJSON *data)
{
    if (kind==VW_ASR) {
        const char *s=text(data,"text",0,VW_TEXT_MAX);
        const cJSON *reliable=FIELD(data,"reliable");
        if (!shape(data,3)||!s||!literal(data,"status","RECOGNIZED")||!cJSON_IsBool(reliable)) return false;
        strcpy(out->text,s);
        out->reliable=cJSON_IsTrue(reliable);
        out->question=!strcmp(s,"这一页发生了什么？")?V_WHAT_HAPPENED:
                      !strcmp(s,"故事里有谁？")?V_WHO:V_NO_QUESTION;
        return true;
    }
    if (kind==VW_ASK) {
        const char *s=text(data,"outputText",1,VW_TEXT_MAX);
        const char *status=text(data,"status",1,16);
        if (!shape(data,4)||!s||!status||
            !device_json_integer(data,"interactionEventId",1,DEVICE_MAX_ID,&out->event)||
            !device_json_integer(data,"revision",1,DEVICE_MAX_ID,&out->revision)) return false;
        if (!strcmp(status,"GENERATED")) out->answer=VW_GENERATED;
        else if (!strcmp(status,"FALLBACK")) out->answer=VW_FALLBACK;
        else if (!strcmp(status,"BLOCKED")) out->answer=VW_BLOCKED;
        else return false;
        strcpy(out->text,s);
        return true;
    }
    if (kind==VW_TTS) {
        const char *path=text(data,"audioUrl",1,sizeof(out->audio_path)-1);
        if (!shape(data,2)||!audio_path(path)||!utc(text(data,"expiresAt",20,36),&out->expires_utc_ms))
            return false;
        strcpy(out->audio_path,path);
        return true;
    }
    return false;
}
bool voice_wire_decode(voice_wire_reply_t *out, voice_wire_kind_t original, bool receipt,
                       unsigned http_status, const char *body, size_t size)
{
    if (!out) return false;
    voice_buffer_erase(out,sizeof(*out));
    if (!body || !size || size>DEVICE_BODY_MAX ||
        (original!=VW_ASK && original!=VW_ASR && original!=VW_TTS) ||
        http_status!=(receipt||original==VW_ASR?200U:201U)) return false;
    cJSON *root=device_json_parse(body,size);
    const cJSON *data=FIELD(root,"data");
    bool ok=false;
    if (shape(root,2)&&text(root,"requestId",1,DEVICE_REQUEST_ID_MAX)&&cJSON_IsObject(data)) {
        if (!receipt) {
            ok=result(out,original,data);
            if (ok) out->receipt=VW_RESULT;
        } else if (shape(data,2)&&literal(data,"state","SUCCEEDED")) {
            const cJSON *value=FIELD(data,"result");
            if (cJSON_IsNull(value)) { ok=true; out->receipt=VW_NO_RESULT; }
            else if (result(out,original,value)) { ok=true; out->receipt=VW_RESULT; }
        } else if (shape(data,2)&&literal(data,"state","FAILED")) {
            const cJSON *error=FIELD(data,"error");
            if (shape(error,2)&&text(error,"code",1,64)&&text(error,"message",1,DEVICE_ERROR_MAX)) {
                ok=true; out->receipt=VW_FAILED;
            }
        }
    }
    wipe_tree(root);
    cJSON_Delete(root);
    if (!ok) voice_buffer_erase(out,sizeof(*out));
    return ok;
}
