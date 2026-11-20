// node_ble 선택 기능 (CONFIG_AIGLASS_NET_UPLINK): BLE 수동 스캔 + Wi-Fi 로 데이터 전송.
// - 결정: 사용자 요청(2026-11-03, docs/decisions.md G-21). ESP32-C3 공존 표: Wi-Fi STA 접속 + BLE 스캔 = Y(안정).
// - 이 노드는 Wi-Fi 로 **송신한다**(공유기 접속·TCP/UDP). 엿듣기 노드(node_wifi)의 "송신 안 함" 규칙과 다른 구성이다.
//   다른 Wi-Fi 센서에는 이 보드도 송신원으로 보인다 → 배경 송신원으로 기록해 둔다.
// - 줄을 NETBATCH(기본 CONFIG_AIGLASS_NET_BATCH_MS)마다 묶어 보낸다.
// - 호스트는 포트 하나로 여러 보드를 받고 hello 의 observer_id 로 구분한다 → 보드마다 ID + IDSAVE (make net-setup ID=).
// - 키는 네트워크로 받지 않는다(USB 로 KEY → KEYSAVE). 공유기 비밀번호는 출력·되울림 안 함.
// - 설정(NVS "aiglass_net"): ssid, pass, host, port, on, proto, batch, short, z. USB 명령으로만 바꾼다.
//
// 전송 방식 (NETPROTO, 2026-11-04 추가 — EXP-014 사전 점검: 송신량이 BLE 수신을 줄임)
// - TCP: 줄을 그대로(JSON Lines) 보낸다. 짧은 형식·압축은 적용하지 않는다(비교 기준).
// - UDP: 데이터그램 = 머리말 + 내용(줄들, '\n' 구분). 한 데이터그램 ≤ 1400 B(IP 조각 방지).
//   머리말(리틀 엔디언): 'A''G', ver=1, flags(b0 deflate, b1 짧은 형식), boot_id u32, seq u32, 줄 수 u16,
//   압축 전 길이 u16, observer_id 길이 u8 + 문자열. ver 2 = 이진 고정 형식(flags b2, NETFMT BIN, bin_fmt.h). 호스트는 (observer_id, boot_id, seq) 로 유실·중복을 센다.
//   ver 3 = 이진 + 광고 상세 확장(flags b2|b3, NETDETAIL ON, 0.5.8). ver 2 만 아는 수신기는 ver 3 을 '모르는 버전'으로 버리므로
//   기본은 OFF(ver 2, 0.5.7 과 같은 바이트). 상세는 USB DETAIL 설정과 무관하고 NVS "det" 에 저장된다(USB 로만 바꿈).
//   호스트 → 보드 명령은 같은 소켓으로 받은 데이터그램(줄 단위 텍스트).
// - 짧은 형식(NETFMT SHORT, UDP 만): obs 줄의 키를 짧게 바꾸고 type·observer_id·modality·빈 값을 뺀다.
//   표는 tools/aiglass/net_udp.py 와 같아야 한다. USB 출력과 obs 아닌 줄(hb, hello, ack …)은 그대로.
// - 압축(NETZ ON, UDP 만): 작은 deflate 압축기(raw, zlib 헤더 없음, defl_fixed.c).
//   (ROM tdefl 은 작업 메모리 약 164 KB 가 필요해 남은 힙 약 35 KB 인 C3 에 맞지 않았다 → defl_fixed.c,
//   고정 허프만 + LZ77, 정적 약 10 KB.) 서버는 Python zlib.decompress(data, -15).
#include "net_uplink.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "aiglass_common.h"
#include "esp_event.h"
#include "esp_heap_caps.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "bin_fmt.h"
#include "defl_fixed.h"
#include "nvs.h"

#define NS "aiglass_net"
#define BIT_IP BIT0

enum { PROTO_TCP = 0, PROTO_UDP = 1 };

static char s_ssid[33], s_pass[65], s_host[40];
static uint16_t s_port;
static bool s_on;
static uint8_t s_proto = PROTO_UDP;  // 기본값 = G-27 (2026-11-04): UDP·BIN·압축 끔·1 s
static uint16_t s_batch_ms = CONFIG_AIGLASS_NET_BATCH_MS;
enum { FMT_FULL = 0, FMT_SHORT = 1, FMT_BIN = 2 };
static uint8_t s_fmt = FMT_BIN;  // FULL·SHORT 는 줄(텍스트), BIN 은 고정 레코드 (UDP 만)
static bool s_z;
static volatile bool s_det;  // NETDETAIL: 이진 업링크에 광고 상세 확장(ver 3)
static EventGroupHandle_t s_ev;
static volatile int s_sock = -1;
static volatile bool s_reconnect;
static volatile uint32_t s_n_drop, s_n_conn, s_n_flush, s_n_dgram, s_n_zfail;
static volatile uint32_t s_b_raw, s_b_tx;  // 보낸 내용의 원래 바이트 / 실제로 보낸 바이트(머리말 포함)
static uint32_t s_boot_id, s_seq;

// 묶음 전송: 줄을 버퍼에 모아 s_batch_ms 마다 한 번에 보낸다.
// TCP 는 1 패킷 분량(1400 B)이 차면 바로 보낸다(기존 동작). UDP 는 버퍼가 3/4 차면 앞당겨 보낸다
// (묶음 주기를 늘려 송신 횟수를 줄이는 실험을 하려면 1400 B 즉시 전송이 걸림돌이라서).
#define BATCH_CAP 8192  // 0.5.3: 12 KB → 8 KB (×2). Wi-Fi 동적 송신 버퍼가 힙을 쓰므로 힙을 남긴다
#define TCP_KICK 1400
#define UDP_KICK (BATCH_CAP * 3 / 4)
// 메모리 16 KB 하나를 형식에 따라 나눠 쓴다.
//  텍스트(FULL·SHORT, TCP): 줄 버퍼 8 KB × 2 (BAT(i))
//  이진(BIN, UDP): 원문 레코드 3 KB × 2 (STAGE(i)) + 부호화된 데이터그램 송신 대기열 10 KB (s_q)
//  → 원문이 BIN_KICK 만큼 차면 바로 사전 부호화해 대기열로 옮기고, 묶음 주기가 되면 대기열을 한꺼번에 보낸다.
//    대기열에는 부호화된 상태(실측 약 13.4 B/관측)로 쌓이므로 2 s 묶음은 약 380 관측/s 까지 지킨다(계산).
static char s_mem[2 * BATCH_CAP];
#define BAT(i) (s_mem + (size_t)(i) * BATCH_CAP)
#define BIN_STAGE 3072
#define BIN_KICK (BIN_STAGE - 512)
#define STAGE(i) ((uint8_t *)s_mem + (size_t)(i) * BIN_STAGE)
#define Q_CAP (2 * BATCH_CAP - 2 * BIN_STAGE)
static uint8_t *const s_q = (uint8_t *)s_mem + 2 * BIN_STAGE;
static size_t s_q_n;           // 대기열 사용 바이트: [길이 u16][데이터그램] 반복
static uint16_t s_q_dg;        // 대기열 데이터그램 수
static volatile uint32_t s_n_early;  // 묶음 주기 전에 대기열이 차서 먼저 보낸 횟수
static volatile uint32_t s_n_retry;  // send() 가 ENOMEM/EAGAIN 으로 실패해 잠시 뒤 다시 보낸 횟수
static volatile uint32_t s_n_sfail;  // 재시도 후에도 못 보낸 데이터그램 수
static volatile int s_last_errno;     // 마지막 send() 실패 errno
static size_t s_bat_n[2];
static uint16_t s_bat_lines[2];
static int s_bat_cur;
static portMUX_TYPE s_bat_mux = portMUX_INITIALIZER_UNLOCKED;
static TaskHandle_t s_flush_task;
static volatile int s_state;  // 0 off, 1 wifi 접속 중/됨(IP 대기), 2 IP 받음, 3 TCP 연결됨 / UDP 준비됨
static bool s_wifi_started;

// UDP 데이터그램
#define DG_MAX 1400
#define Z_RAW_MAX DF_MAX_IN  // 압축 때 한 데이터그램에 넣어 볼 원래 내용 최대 크기(넘치면 반으로 줄여 다시)
static uint8_t s_dg[DG_MAX];  // flush 작업에서만 씀

static void load(void)
{
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READONLY, &h) != ESP_OK) return;
    size_t n;
    n = sizeof s_ssid; nvs_get_str(h, "ssid", s_ssid, &n);
    n = sizeof s_pass; nvs_get_str(h, "pass", s_pass, &n);
    n = sizeof s_host; nvs_get_str(h, "host", s_host, &n);
    nvs_get_u16(h, "port", &s_port);
    uint8_t v = 0;
    nvs_get_u8(h, "on", &v); s_on = v;
    v = PROTO_UDP; nvs_get_u8(h, "proto", &v); s_proto = v ? PROTO_UDP : PROTO_TCP;  // 저장값 없으면 UDP
    v = FMT_BIN; nvs_get_u8(h, "short", &v); s_fmt = v <= FMT_BIN ? v : FMT_BIN;  // 키 이름은 0.4.0 과 호환, 저장값 없으면 BIN
    v = 0; nvs_get_u8(h, "z", &v); s_z = v;
    v = 0; nvs_get_u8(h, "det", &v); s_det = v;
    uint16_t b = 0;
    if (nvs_get_u16(h, "batch", &b) == ESP_OK && b >= 20 && b <= 5000) s_batch_ms = b;
    nvs_close(h);
}

static bool save(void)
{
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READWRITE, &h) != ESP_OK) return false;
    esp_err_t e = nvs_set_str(h, "ssid", s_ssid);
    if (e == ESP_OK) e = nvs_set_str(h, "pass", s_pass);
    if (e == ESP_OK) e = nvs_set_str(h, "host", s_host);
    if (e == ESP_OK) e = nvs_set_u16(h, "port", s_port);
    if (e == ESP_OK) e = nvs_set_u8(h, "on", s_on ? 1 : 0);
    if (e == ESP_OK) e = nvs_set_u8(h, "proto", s_proto);
    if (e == ESP_OK) e = nvs_set_u8(h, "short", s_fmt);
    if (e == ESP_OK) e = nvs_set_u8(h, "z", s_z ? 1 : 0);
    if (e == ESP_OK) e = nvs_set_u8(h, "det", s_det ? 1 : 0);
    if (e == ESP_OK) e = nvs_set_u16(h, "batch", s_batch_ms);
    if (e == ESP_OK) e = nvs_commit(h);
    nvs_close(h);
    return e == ESP_OK;
}

// ---- 짧은 형식 (obs 줄만). 표는 tools/aiglass/net_udp.py SHORT_KEYS 와 같아야 한다 ----
static const char *const K_LONG[] = {
    "t_dev_ms", "device_token", "rssi_dbm", "channel", "ble_pdu_type", "ble_company_id", "ble_service_uuids",
    "ble_name_pattern", "ble_tx_power_dbm", "ble_addr_kind", "ble_adv_props", "ble_primary_phy",
    "ble_secondary_phy", "ble_adv_sid", "ble_periodic_itvl", "ble_data_status", "ble_data_len", "ble_ad_types",
    "ble_flags", "ble_mfg_len", "ble_hdr_tx_power_dbm"};
static const char *const K_SHORT[] = {"t", "d", "r", "c", "p", "m", "u", "n", "x", "ak", "ap", "p1",
                                      "p2", "sd", "pi", "ds", "dl", "at", "fl", "ml", "hx"};
#define N_KEYS (sizeof K_LONG / sizeof K_LONG[0])

// {"type":"obs",...} 한 줄을 짧은 형식으로. 성공하면 길이, 형식이 예상과 다르면 0(원래 줄을 그대로 보냄).
// 값은 우리 펌웨어가 만든 것(따옴표·역슬래시 없음)이라는 전제. 역슬래시가 보이면 포기한다.
static size_t compact_obs(const char *in, char *out, size_t cap)
{
    if (strncmp(in, "{\"type\":\"obs\"", 13)) return 0;
    const char *p = in + 1;
    size_t o = 0;
    bool first = true;
    if (cap < 3) return 0;
    out[o++] = '{';
    while (*p && *p != '}') {
        if (*p == ',') { p++; continue; }
        if (*p != '"') return 0;
        const char *k = ++p;
        while (*p && *p != '"') p++;
        if (*p != '"') return 0;
        size_t kn = (size_t)(p - k);
        p++;
        if (*p != ':') return 0;
        p++;
        const char *v = p;
        if (*p == '"') {
            p++;
            while (*p && *p != '"') { if (*p == '\\') return 0; p++; }
            if (*p != '"') return 0;
            p++;
        } else {
            while (*p && *p != ',' && *p != '}') p++;
        }
        size_t vn = (size_t)(p - v);
        // 뺄 것: type(obs 로 정해짐), observer_id(머리말), modality(ble), 빈 문자열 값
        if ((kn == 4 && !strncmp(k, "type", 4)) || (kn == 11 && !strncmp(k, "observer_id", 11)) ||
            (kn == 8 && !strncmp(k, "modality", 8)) || (vn == 2 && v[0] == '"' && v[1] == '"'))
            continue;
        const char *sk = NULL;
        for (size_t i = 0; i < N_KEYS; i++)
            if (strlen(K_LONG[i]) == kn && !strncmp(K_LONG[i], k, kn)) { sk = K_SHORT[i]; break; }
        size_t skn = sk ? strlen(sk) : kn;
        if (o + (first ? 0 : 1) + skn + 3 + vn + 2 > cap) return 0;
        if (!first) out[o++] = ',';
        first = false;
        out[o++] = '"';
        memcpy(out + o, sk ? sk : k, skn); o += skn;
        out[o++] = '"';
        out[o++] = ':';
        memcpy(out + o, v, vn); o += vn;
    }
    if (*p != '}') return 0;
    out[o++] = '}';
    out[o] = '\0';
    return o;
}

// 송신 잠금 안에서 불림 → 막히지 않게 버퍼에 복사만 한다. 버퍼가 차면 그 줄은 버림(n_net_drop).
static void sink(const char *line)
{
    if (s_sock < 0) return;
    static char tmp[AG_LINE_MAX * 2];  // 송신 잠금 안에서만 씀
    size_t n = 0;
    bool udp_bin = s_proto == PROTO_UDP && s_fmt == FMT_BIN;
    if (udp_bin) {  // 관측은 net_obs() 가 고정 레코드로 넣는다. 나머지 줄(hb, hello …)은 텍스트 레코드로
        if (!strncmp(line, "{\"type\":\"obs\"", 13)) return;
        size_t ln = strlen(line);
        bool kick2 = false;
        taskENTER_CRITICAL(&s_bat_mux);
        size_t *len2 = &s_bat_n[s_bat_cur];
        size_t w = bf_stage_text((uint8_t *)STAGE(s_bat_cur) + *len2, BIN_STAGE - *len2, line, ln);
        if (w) { *len2 += w; s_bat_lines[s_bat_cur]++; kick2 = *len2 >= BIN_KICK; } else s_n_drop++;
        taskEXIT_CRITICAL(&s_bat_mux);
        if (kick2 && s_flush_task) xTaskNotifyGive(s_flush_task);
        return;
    }
    if (s_proto == PROTO_UDP && s_fmt == FMT_SHORT) n = compact_obs(line, tmp, sizeof tmp);
    const char *src = n ? tmp : line;
    if (!n) n = strlen(line);
    bool kick = false;
    taskENTER_CRITICAL(&s_bat_mux);
    size_t *len = &s_bat_n[s_bat_cur];
    if (*len + n + 1 <= BATCH_CAP) {
        memcpy(BAT(s_bat_cur) + *len, src, n);
        BAT(s_bat_cur)[*len + n] = '\n';
        *len += n + 1;
        s_bat_lines[s_bat_cur]++;
        kick = *len >= (s_proto == PROTO_UDP ? UDP_KICK : TCP_KICK);
    } else {
        s_n_drop++;
    }
    taskEXIT_CRITICAL(&s_bat_mux);
    if (kick && s_flush_task) xTaskNotifyGive(s_flush_task);
}

static size_t dg_header(uint8_t *h, uint8_t flags, uint16_t nlines, uint16_t raw_len)
{
    size_t oid_n = strnlen(g_ag.observer_id, 31);
    h[0] = 'A'; h[1] = 'G'; h[2] = (flags & 4) ? ((flags & 8) ? 3 : 2) : 1; h[3] = flags;
    memcpy(h + 4, &s_boot_id, 4);
    memcpy(h + 8, &s_seq, 4);
    memcpy(h + 12, &nlines, 2);
    memcpy(h + 14, &raw_len, 2);
    h[16] = (uint8_t)oid_n;
    memcpy(h + 17, g_ag.observer_id, oid_n);
    return 17 + oid_n;
}

// 줄 묶음 p[0..len) (줄마다 '\n', nlines 줄)을 데이터그램 하나로 보낸다. 압축이 넘치면 false(호출자가 반으로 나눔).
static bool udp_send_chunk(int s, const char *p, size_t len, uint16_t nlines, bool *too_big)
{
    *too_big = false;
    uint8_t flags = s_fmt == FMT_SHORT ? 2 : 0;
    bool z = s_z;
    size_t hn = dg_header(s_dg, flags | (z ? 1 : 0), nlines, (uint16_t)len);
    size_t body;
    if (z) {
        body = df_compress((const uint8_t *)p, len, s_dg + hn, DG_MAX - hn);
        if (!body) { *too_big = true; s_n_zfail++; return false; }
    } else {
        if (hn + len > DG_MAX) { *too_big = true; return false; }
        memcpy(s_dg + hn, p, len);
        body = len;
    }
    int w = send(s, s_dg, hn + body, 0);
    s_seq++;  // 보내기 실패도 번호를 쓴다 → 호스트에는 유실로 보인다
    if (w < 0) { s_n_drop += nlines; return true; }
    s_n_dgram++;
    s_b_raw += len;
    s_b_tx += (uint32_t)w;
    return true;
}

// 버퍼의 줄들을 데이터그램 크기에 맞게 나눠 보낸다.
static void udp_flush(int s, const char *buf, size_t n)
{
    size_t off = 0;
    size_t limit = s_z ? Z_RAW_MAX : DG_MAX - 48;
    while (off < n) {
        // off 부터 limit 안에서 줄 경계까지
        size_t end = off, last = off;
        uint16_t nl = 0, last_nl = 0;
        while (end < n) {
            const char *e = memchr(buf + end, '\n', n - end);
            if (!e) { end = n; break; }
            size_t next = (size_t)(e - buf) + 1;
            if (next - off > limit && last > off) break;
            last = next; last_nl = ++nl; end = next;
            if (next - off > limit) break;  // 한 줄이 한도보다 큼: 혼자 보내 봄
        }
        if (last == off) { last = end; last_nl = 1; }
        bool too_big;
        if (udp_send_chunk(s, buf + off, last - off, last_nl, &too_big)) {
            off = last;
            limit = s_z ? Z_RAW_MAX : DG_MAX - 48;
        } else if (too_big && last_nl > 1) {
            limit = (last - off) / 2;  // 반으로 줄여 다시
        } else {  // 한 줄도 못 넣음 → 버림
            s_n_drop += last_nl;
            off = last;
        }
    }
}

// 관측 하나를 고정 레코드로 버퍼에 넣는다(NETFMT BIN + UDP 일 때만, main.c writer 작업에서 부름).
bool net_bin_active(void) { return s_sock >= 0 && s_proto == PROTO_UDP && s_fmt == FMT_BIN; }

void net_obs(const bf_obs_t *o)
{
    if (!net_bin_active()) return;
    bool kick = false;
    taskENTER_CRITICAL(&s_bat_mux);
    size_t *len = &s_bat_n[s_bat_cur];
    size_t w = bf_stage_obs(STAGE(s_bat_cur) + *len, BIN_STAGE - *len, o, s_det);
    if (w) { *len += w; s_bat_lines[s_bat_cur]++; kick = *len >= BIN_KICK; } else s_n_drop++;
    taskEXIT_CRITICAL(&s_bat_mux);
    if (kick && s_flush_task) xTaskNotifyGive(s_flush_task);
}

// 고정 레코드 버퍼 → 사전 부호화 데이터그램들. 압축(NETZ)이면 내용을 최대 DF_MAX_IN 까지 넣어 압축해 보고,
// 데이터그램에 안 들어가면 내용 한도를 반으로 줄여 같은 위치부터 다시 부호화한다(사전도 새로 시작).
static uint8_t s_payload[DF_MAX_IN];  // flush 작업에서만 씀

// 대기열의 데이터그램을 모두 보낸다(묶음 주기마다, 또는 대기열이 찼을 때).
static void q_send(int s)
{
    size_t i = 0;
    while (i + 2 <= s_q_n) {
        uint16_t l;
        memcpy(&l, s_q + i, 2);
        const uint8_t *dg = s_q + i + 2;
        uint16_t nrec;
        memcpy(&nrec, dg + 12, 2);
        // 묶음을 한꺼번에 보내면 Wi-Fi 송신 버퍼가 순간적으로 차서 ENOMEM 이 난다(0.5.1 실측: 2 s 묶음 데이터그램 유실).
        // → 잠깐(5 ms) 기다렸다 같은 데이터그램을 다시 보낸다. 최대 40 회(약 200 ms).
        int w = -1;
        for (int tries = 0; s >= 0 && tries < 40; tries++) {
            w = send(s, dg, l, 0);
            if (w >= 0 || (errno != ENOMEM && errno != EAGAIN && errno != ENOBUFS)) break;
            s_n_retry++;
            vTaskDelay(pdMS_TO_TICKS(5));
        }
        if (w < 0) { s_n_drop += nrec; s_n_sfail++; s_last_errno = errno; }
        else { s_n_dgram++; s_b_tx += (uint32_t)w; }
        i += 2u + l;
    }
    s_q_n = 0;
    s_q_dg = 0;
    s_n_flush++;
}

// 부호화한 내용 하나를 데이터그램으로 만들어 대기열에 넣는다. 자리가 없으면 먼저 보낸다(n_early).
static void q_put(int s, size_t plen, uint16_t nrec, bool z, bool det)
{
    if (s_q_n + 2 + DG_MAX > Q_CAP) { q_send(s); s_n_early++; }
    uint8_t *dg = s_q + s_q_n + 2;
    size_t hn = dg_header(dg, (uint8_t)(4 | (z ? 1 : 0) | (det ? 8 : 0)), nrec, (uint16_t)plen);
    size_t body;
    if (z) {
        body = df_compress(s_payload, plen, dg + hn, DG_MAX - hn);
    } else {
        memcpy(dg + hn, s_payload, plen);
        body = plen;
    }
    s_seq++;  // 보내기 실패도 번호를 쓴다 → 호스트에는 유실로 보인다
    uint16_t l = (uint16_t)(hn + body);
    memcpy(s_q + s_q_n, &l, 2);
    s_q_n += 2u + l;
    s_q_dg++;
    s_b_raw += plen;
}

// 원문 레코드 버퍼 → 사전 부호화 데이터그램 → 대기열. 압축(NETZ)이면 내용을 최대 DF_MAX_IN 까지 넣어 압축해 보고,
// 데이터그램에 안 들어가면 내용 한도를 반으로 줄여 같은 위치부터 다시 부호화한다(사전도 새로 시작).
static void bin_encode_to_q(int s, const uint8_t *buf, size_t n)
{
    size_t off = 0;
    const size_t raw_lim = DG_MAX - 48;  // 머리말(≤ 48 B) 포함 데이터그램 ≤ DG_MAX 1400 B (ver 3 도 같은 한도)
    const bool det = s_det;  // 한 버퍼는 한 형식으로(부호화 중 명령이 와도 머리말과 내용이 어긋나지 않게)
    while (off < n) {
        size_t limit = s_z ? DF_MAX_IN : raw_lim;
        for (;;) {
            size_t o2 = off;
            uint16_t nrec;
            size_t plen = bf_encode(buf, n, &o2, s_payload, limit, &nrec, det);
            if (!nrec) { s_n_drop++; off = bf_skip(buf, n, off); break; }  // 레코드 하나가 한도보다 큼
            if (!s_z) { q_put(s, plen, nrec, false, det); off = o2; break; }
            static uint8_t probe[DG_MAX];
            if (df_compress(s_payload, plen, probe, DG_MAX - 48)) { q_put(s, plen, nrec, true, det); off = o2; break; }
            s_n_zfail++;
            if (limit <= raw_lim) { q_put(s, plen, nrec, false, det); off = o2; break; }  // 압축 안 해도 들어감
            limit = plen / 2 > raw_lim ? plen / 2 : raw_lim;
        }
    }
}

// 주기마다 버퍼를 바꿔 끼우고 모인 줄을 한 번에 보낸다. 줄 단위로만 쌓이므로 줄이 잘리지 않는다.
static void flush_task(void *arg)
{
    TickType_t next_send = xTaskGetTickCount() + pdMS_TO_TICKS(s_batch_ms);
    for (;;) {
        bool bin = s_proto == PROTO_UDP && s_fmt == FMT_BIN;
        if (bin) {
            // 이진: 원문이 차면(알림) 부호화만, 묶음 주기가 되면 대기열을 보낸다
            TickType_t now = xTaskGetTickCount();
            TickType_t wait = (int32_t)(next_send - now) > 0 ? next_send - now : 0;
            ulTaskNotifyTake(pdTRUE, wait);
            taskENTER_CRITICAL(&s_bat_mux);
            int b = s_bat_cur;
            size_t n = s_bat_n[b];
            s_bat_cur ^= 1;
            s_bat_n[s_bat_cur] = 0;
            s_bat_lines[s_bat_cur] = 0;
            taskEXIT_CRITICAL(&s_bat_mux);
            int s = s_sock;
            if (n) bin_encode_to_q(s, STAGE(b), n);
            if ((int32_t)(xTaskGetTickCount() - next_send) >= 0) {
                if (s_q_n) q_send(s);
                next_send = xTaskGetTickCount() + pdMS_TO_TICKS(s_batch_ms);
            }
            continue;
        }
        if (s_q_n) { s_q_n = 0; s_q_dg = 0; }  // 형식이 바뀌어 남은 이진 대기열은 버린다
        next_send = xTaskGetTickCount() + pdMS_TO_TICKS(s_batch_ms);
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(s_batch_ms));
        taskENTER_CRITICAL(&s_bat_mux);
        int b = s_bat_cur;
        size_t n = s_bat_n[b];
        uint16_t nl = s_bat_lines[b];
        s_bat_cur ^= 1;
        s_bat_n[s_bat_cur] = 0;
        s_bat_lines[s_bat_cur] = 0;
        taskEXIT_CRITICAL(&s_bat_mux);
        int s = s_sock;
        if (!n) continue;
        if (s < 0) { s_n_drop += nl; continue; }
        if (s_proto == PROTO_UDP) {
            udp_flush(s, BAT(b), n);
        } else {
            size_t off = 0;
            while (off < n) {
                int w = send(s, BAT(b) + off, n - off, 0);  // 송신 시간 제한(SO_SNDTIMEO)은 연결 때 설정
                if (w <= 0) { s_n_drop++; shutdown(s, SHUT_RDWR); break; }  // 끊긴 것으로 보고 수신 쪽이 정리
                off += (size_t)w;
            }
            s_b_raw += n;
            s_b_tx += off;
        }
        s_n_flush++;
    }
}

static void on_wifi(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(s_ev, BIT_IP);
        if (s_state > 1) s_state = 1;
        vTaskDelay(pdMS_TO_TICKS(1000));
        if (s_on) esp_wifi_connect();
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        s_state = 2;
        xEventGroupSetBits(s_ev, BIT_IP);
    }
}

static void handle_rx(char *line, size_t *len, char c, size_t cap)
{
    if (c == '\r') return;
    if (c == '\n') {
        line[*len] = '\0';
        if (*len) ag_handle_line(line, true);
        memset(line, 0, cap);
        *len = 0;
    } else if (*len < cap - 1) {
        line[(*len)++] = c;
    }
}

static void net_task(void *arg)
{
    char line[200];
    size_t len = 0;
    for (;;) {
        xEventGroupWaitBits(s_ev, BIT_IP, pdFALSE, pdTRUE, portMAX_DELAY);
        s_reconnect = false;
        bool udp = s_proto == PROTO_UDP;
        struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(s_port)};
        if (inet_pton(AF_INET, s_host, &a.sin_addr) != 1) { vTaskDelay(pdMS_TO_TICKS(5000)); continue; }
        int s = socket(AF_INET, udp ? SOCK_DGRAM : SOCK_STREAM, IPPROTO_IP);
        if (s < 0) { vTaskDelay(pdMS_TO_TICKS(2000)); continue; }
        if (connect(s, (struct sockaddr *)&a, sizeof a) != 0) { close(s); vTaskDelay(pdMS_TO_TICKS(2000)); continue; }
        if (!udp) {
            int one = 1;
            setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);  // 묶음은 앱이 만들고 바로 보낸다
            struct timeval tv = {.tv_sec = 2};
            setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
        } else {
            struct timeval tv = {.tv_sec = 1};  // 명령 수신 대기 — 설정 변경(s_reconnect)을 1 s 안에 반영
            setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
        }
        taskENTER_CRITICAL(&s_bat_mux);
        s_bat_n[0] = s_bat_n[1] = 0;
        s_bat_lines[0] = s_bat_lines[1] = 0;
        taskEXIT_CRITICAL(&s_bat_mux);
        s_sock = s;
        s_state = 3;
        s_n_conn++;
        // 연결 직후 hello 를 다시 보내 호스트가 펌웨어를 알게 한다
        ag_emitf("{\"type\":\"hello\",\"fw\":\"%s\",\"observer_id\":\"%s\",\"modality\":\"ble\",\"transport\":\"%s\","
                 "\"key_set\":%s}", CONFIG_AIGLASS_FW_NAME, g_ag.observer_id, udp ? "udp" : "tcp",
                 g_ag.key_set ? "true" : "false");
        len = 0;
        if (udp) {
            char dg[256];
            while (!s_reconnect && s_on && (xEventGroupGetBits(s_ev) & BIT_IP)) {
                int r = recv(s, dg, sizeof dg, 0);
                if (r > 0) {
                    for (int i = 0; i < r; i++) handle_rx(line, &len, dg[i], sizeof line);
                    handle_rx(line, &len, '\n', sizeof line);  // 데이터그램 끝 = 줄 끝
                }
            }
        } else {
            for (;;) {
                char c;
                int r = recv(s, &c, 1, 0);
                if (r <= 0) break;
                handle_rx(line, &len, c, sizeof line);
            }
        }
        s_sock = -1;
        if (s_state == 3) s_state = 2;
        if (!udp) shutdown(s, SHUT_RDWR);
        close(s);
        vTaskDelay(pdMS_TO_TICKS(udp ? 200 : 1000));
    }
}

static void start_wifi(void)
{
    if (s_wifi_started || !s_on || !s_ssid[0] || !s_host[0] || !s_port) return;
    wifi_config_t wc = {0};
    strlcpy((char *)wc.sta.ssid, s_ssid, sizeof wc.sta.ssid);
    strlcpy((char *)wc.sta.password, s_pass, sizeof wc.sta.password);
    wc.sta.threshold.authmode = s_pass[0] ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wc));
    memset(&wc, 0, sizeof wc);
    ESP_ERROR_CHECK(esp_wifi_start());  // BT 와 함께 쓰므로 모뎀 절전(기본 WIFI_PS_MIN_MODEM) 유지
    s_wifi_started = true;
    s_state = 1;
}

void net_init(void)
{
    load();
    s_boot_id = esp_random();
    s_ev = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));  // 비밀번호는 우리 NVS 에만
    ESP_ERROR_CHECK(esp_wifi_set_country_code(CONFIG_AIGLASS_NET_COUNTRY_CODE, false));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_wifi, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_wifi, NULL));
    ag_set_net_sink(sink);
    xTaskCreate(net_task, "ag_net", 4096, NULL, 4, NULL);
    xTaskCreate(flush_task, "ag_flush", 4096, NULL, 4, &s_flush_task);
    start_wifi();
}

// ---- 명령 (USB 전용) ----
// NETSSID <ssid> / NETPASS <비밀번호> / NETHOST <IPv4> <포트> / NET ON|OFF / NETINFO
// NETPROTO TCP|UDP / NETBATCH <20..5000 ms> / NETFMT FULL|SHORT|BIN (UDP 만) / NETZ ON|OFF (UDP 만)
// NETDETAIL ON|OFF (BIN 만, 0.5.8): 광고 상세 확장 → 데이터그램 ver 3. 수신 쪽 파서가 ver 3 을 알아야 켠다
bool net_cmd(const char *cmd, const char *arg)
{
    bool ours = !strcmp(cmd, "NETSSID") || !strcmp(cmd, "NETPASS") || !strcmp(cmd, "NETHOST") ||
                !strcmp(cmd, "NET") || !strcmp(cmd, "NETINFO") || !strcmp(cmd, "NETPROTO") ||
                !strcmp(cmd, "NETBATCH") || !strcmp(cmd, "NETFMT") || !strcmp(cmd, "NETZ") ||
                !strcmp(cmd, "NETDETAIL");
    if (!ours) return false;
    if (ag_cmd_is_remote() && strcmp(cmd, "NETINFO")) { ag_err(cmd, "USB only"); return true; }
    bool reconnect = false;
    if (!strcmp(cmd, "NETSSID")) {
        if (!*arg || strlen(arg) >= sizeof s_ssid) { ag_err(cmd, "1..32 chars"); return true; }
        strlcpy(s_ssid, arg, sizeof s_ssid);
    } else if (!strcmp(cmd, "NETPASS")) {
        if (strlen(arg) >= sizeof s_pass || (strlen(arg) > 0 && strlen(arg) < 8)) { ag_err(cmd, "8..63 chars or empty"); return true; }
        strlcpy(s_pass, arg, sizeof s_pass);
        memset((char *)arg, 0, strlen(arg));
    } else if (!strcmp(cmd, "NETHOST")) {
        char ip[40];
        int port = 0;
        struct in_addr tmp;
        if (sscanf(arg, "%39s %d", ip, &port) != 2 || port < 1 || port > 65535 || inet_pton(AF_INET, ip, &tmp) != 1) {
            ag_err(cmd, "NETHOST <IPv4> <port>");
            return true;
        }
        strlcpy(s_host, ip, sizeof s_host);
        s_port = (uint16_t)port;
        reconnect = true;
    } else if (!strcmp(cmd, "NET")) {
        if (!strcasecmp(arg, "ON")) s_on = true;
        else if (!strcasecmp(arg, "OFF")) s_on = false;
        else { ag_err(cmd, "ON or OFF"); return true; }
    } else if (!strcmp(cmd, "NETPROTO")) {
        if (!strcasecmp(arg, "TCP")) s_proto = PROTO_TCP;
        else if (!strcasecmp(arg, "UDP")) s_proto = PROTO_UDP;
        else { ag_err(cmd, "TCP or UDP"); return true; }
        reconnect = true;
    } else if (!strcmp(cmd, "NETBATCH")) {
        int ms = atoi(arg);
        if (ms < 20 || ms > 5000) { ag_err(cmd, "20..5000 ms"); return true; }
        s_batch_ms = (uint16_t)ms;
    } else if (!strcmp(cmd, "NETFMT")) {
        uint8_t f;
        if (!strcasecmp(arg, "FULL")) f = FMT_FULL;
        else if (!strcasecmp(arg, "SHORT")) f = FMT_SHORT;
        else if (!strcasecmp(arg, "BIN")) f = FMT_BIN;
        else { ag_err(cmd, "FULL, SHORT or BIN"); return true; }
        // 형식이 바뀌면 버퍼에 쌓인 것(다른 형식)을 버린다
        taskENTER_CRITICAL(&s_bat_mux);
        if (f != s_fmt) { s_bat_n[0] = s_bat_n[1] = 0; s_bat_lines[0] = s_bat_lines[1] = 0; }
        s_fmt = f;
        taskEXIT_CRITICAL(&s_bat_mux);
    } else if (!strcmp(cmd, "NETZ")) {
        if (!strcasecmp(arg, "OFF")) s_z = false;
        else if (!strcasecmp(arg, "ON")) s_z = true;
        else { ag_err(cmd, "ON or OFF"); return true; }
    } else if (!strcmp(cmd, "NETDETAIL")) {
        if (!strcasecmp(arg, "OFF")) s_det = false;
        else if (!strcasecmp(arg, "ON")) s_det = true;
        else { ag_err(cmd, "ON or OFF"); return true; }
    } else {  // NETINFO
        esp_netif_ip_info_t ip = {0};
        esp_netif_t *nf = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
        if (nf) esp_netif_get_ip_info(nf, &ip);
        ag_emitf("{\"type\":\"net\",\"on\":%s,\"ssid_set\":%s,\"pass_set\":%s,\"host\":\"%s\",\"port\":%u,\"state\":%d,"
                 "\"ip\":\"" IPSTR "\",\"n_conn\":%lu,\"n_net_drop\":%lu,\"proto\":\"%s\",\"batch_ms\":%u,\"fmt\":\"%s\","
                 "\"z\":%s,\"detail\":%s,\"heap_free\":%u,\"heap_min\":%u,\"heap_largest\":%u,\"n_sfail\":%lu,\"last_errno\":%d,\"boot_id\":%lu,\"seq\":%lu,\"n_zfail\":%lu}",
                 s_on ? "true" : "false", s_ssid[0] ? "true" : "false", s_pass[0] ? "true" : "false", s_host, s_port,
                 s_state, IP2STR(&ip.ip), (unsigned long)s_n_conn, (unsigned long)s_n_drop,
                 s_proto == PROTO_UDP ? "udp" : "tcp", s_batch_ms, s_fmt == FMT_BIN ? "bin" : s_fmt == FMT_SHORT ? "short" : "full",
                 s_z ? "true" : "false", s_det ? "true" : "false",
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_8BIT), (unsigned)heap_caps_get_minimum_free_size(MALLOC_CAP_8BIT),
                 (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_8BIT), (unsigned long)s_n_sfail, s_last_errno,
                 (unsigned long)s_boot_id,
                 (unsigned long)s_seq, (unsigned long)s_n_zfail);
        return true;
    }
    if (!save()) { ag_err(cmd, "nvs"); return true; }
    ag_ack(cmd);
    if (reconnect) {  // TCP 는 recv 를 깨우려고 shutdown, UDP 는 1 s 수신 제한 안에 s_reconnect 를 본다
        s_reconnect = true;
        int s = s_sock;
        if (s >= 0) shutdown(s, SHUT_RDWR);
    }
    if (!strcmp(cmd, "NET") && s_on) start_wifi();
    if (!strcmp(cmd, "NET") && !s_on && s_wifi_started) { esp_wifi_stop(); s_wifi_started = false; s_state = 0; }
    return true;
}

void net_status(char *buf, size_t n)
{
    // net: off | wifi | ip | tcp | udp (3 = 연결됨/준비됨). net_proto: tcp | udp[+s][+z] (s 짧은 형식, z 압축)
    static const char *st[] = {"off", "wifi", "ip", "tcp"};
    const char *now = (s_state & 3) == 3 && s_proto == PROTO_UDP ? "udp" : st[s_state & 3];
    char proto[16];
    snprintf(proto, sizeof proto, "%s%s%s%s", s_proto == PROTO_UDP ? "udp" : "tcp",
             s_proto == PROTO_UDP ? (s_fmt == FMT_BIN ? "+b" : s_fmt == FMT_SHORT ? "+s" : "") : "", s_proto == PROTO_UDP && s_z ? "+z" : "",
             s_proto == PROTO_UDP && s_fmt == FMT_BIN && s_det ? "+d" : "");
    snprintf(buf, n, ",\"net\":\"%s\",\"net_proto\":\"%s\",\"n_net_drop\":%lu,\"n_net_flush\":%lu,\"net_batch_ms\":%u,"
             "\"n_usb_drop\":%lu,\"n_dgram\":%lu,\"b_raw\":%lu,\"b_tx\":%lu,\"n_early\":%lu,\"n_retry\":%lu",
             now, proto,
             (unsigned long)s_n_drop, (unsigned long)s_n_flush, s_batch_ms, (unsigned long)ag_usb_drops(),
             (unsigned long)s_n_dgram, (unsigned long)s_b_raw, (unsigned long)s_b_tx, (unsigned long)s_n_early, (unsigned long)s_n_retry);
}
