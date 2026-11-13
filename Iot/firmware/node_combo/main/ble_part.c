// node_combo BLE 부분: node_ble 0.2.0 main.c 에서 가져옴(수동 스캔 obs). 바꾼 점:
// - 기준 비컨 모드·채널 태그 탐침(CHAN_PROBE)은 뺐다(송신 안 함, 비공식 기능 제외).
// - 스캔 on/off 는 main.c 의 슬롯 스케줄러가 ble_listen() 으로 정한다(앱 TDM).
// node_ble 를 고치면 여기도 같이 고친다(firmware/README.md).
#include <stdio.h>
#include <stdlib.h>
#include <ctype.h>
#include <string.h>

#include "aiglass_common.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "nvs_flash.h"
#include "parts.h"

#define ADV_COPY_MAX 251
#define MAX_CIDS 16
#define MAX_NAMEPATS 4
#define NAMEPAT_LEN 24
#define DETAIL_LINE_MAX 1024

// HCI 확장 광고 보고 event properties 비트 (Core Spec Vol 4 Part E 7.7.65.13)
#define PROP_CONNECTABLE 0x01
#define PROP_SCANNABLE 0x02
#define PROP_LEGACY 0x10

typedef struct {
    uint64_t t_ms;
    uint8_t addr[6];  // NimBLE val[] 은 리틀엔디언 → enqueue 에서 표기 순서로 뒤집음
    int8_t rssi;
    uint8_t legacy_evtype;
    uint16_t props;
    bool legacy;
    uint8_t addr_type;    // BLE_ADDR_PUBLIC / RANDOM / *_ID
    uint8_t data_status;  // 0 완료, 1 미완(이어짐), 2 잘림
    uint8_t sid;
    uint8_t prim_phy, sec_phy;
    int8_t hdr_tx_power;  // 확장 광고 헤더 TxPower, 127 = 없음
    uint16_t periodic_itvl;
    uint8_t len;
    uint8_t data[ADV_COPY_MAX];
} adv_rec_t;

static QueueHandle_t s_q;
static uint8_t s_own_addr_type;
static volatile bool s_synced;
static volatile bool s_listen;       // 스캔 켜짐(BLE 슬롯)
static volatile uint32_t s_slot_rx;  // 현재 슬롯에서 받은 광고 보고 수
static bool s_filter_all = true;
static uint16_t s_cids[MAX_CIDS];
static int s_n_cids;
static bool s_detail;
static char s_namepats[MAX_NAMEPATS][NAMEPAT_LEN];  // 소문자, 부분 문자열 일치
static int s_n_namepats;
static volatile uint32_t s_n_rx, s_n_out, s_n_drop, s_n_filtered, s_n_trunc;

static int gap_cb(struct ble_gap_event *ev, void *arg);

// r 의 PDU·확장 광고 필드는 호출자가 채운다.
static void enqueue(adv_rec_t *r, const ble_addr_t *a, int8_t rssi, const uint8_t *data, uint8_t len)
{
    if (!g_ag.started || !s_listen) return;
    s_n_rx++;
    s_slot_rx++;
    r->t_ms = ag_now_ms();
    r->rssi = rssi;
    r->addr_type = a->type;
    for (int i = 0; i < 6; i++) r->addr[i] = a->val[5 - i];
    r->len = len > ADV_COPY_MAX ? ADV_COPY_MAX : len;
    memcpy(r->data, data, r->len);
    if (xQueueSend(s_q, r, 0) != pdTRUE) s_n_drop++;
    memset(r->addr, 0, sizeof r->addr);
}

static bool start_scan(void)
{
    int rc;
#if CONFIG_BT_NIMBLE_EXT_ADV
    struct ble_gap_ext_disc_params up = {
        .itvl = BLE_GAP_SCAN_ITVL_MS(CONFIG_AIGLASS_SCAN_ITVL_MS),
        .window = BLE_GAP_SCAN_WIN_MS(CONFIG_AIGLASS_SCAN_ITVL_MS),  // 창 = 간격 → 듀티 100%
        .passive = 1,
    };
#if CONFIG_AIGLASS_SCAN_CODED
    struct ble_gap_ext_disc_params cp = up;
    rc = ble_gap_ext_disc(s_own_addr_type, 0, 0, 0, BLE_HCI_SCAN_FILT_NO_WL, 0, &up, &cp, gap_cb, NULL);
#else
    rc = ble_gap_ext_disc(s_own_addr_type, 0, 0, 0, BLE_HCI_SCAN_FILT_NO_WL, 0, &up, NULL, gap_cb, NULL);
#endif
#else
    struct ble_gap_disc_params p = {
        .itvl = BLE_GAP_SCAN_ITVL_MS(CONFIG_AIGLASS_SCAN_ITVL_MS),
        .window = BLE_GAP_SCAN_WIN_MS(CONFIG_AIGLASS_SCAN_ITVL_MS),
        .filter_policy = BLE_HCI_SCAN_FILT_NO_WL,
        .limited = 0,
        .passive = 1,            // SCAN_REQ 를 보내지 않는다
        .filter_duplicates = 0,  // 모든 보고 수신
    };
    rc = ble_gap_disc(s_own_addr_type, BLE_HS_FOREVER, &p, gap_cb, NULL);
#endif
    return rc == 0;
}

static int gap_cb(struct ble_gap_event *ev, void *arg)
{
    switch (ev->type) {
#if CONFIG_BT_NIMBLE_EXT_ADV
    case BLE_GAP_EVENT_EXT_DISC: {
        const struct ble_gap_ext_disc_desc *d = &ev->ext_disc;
        adv_rec_t r = {.legacy = (d->props & PROP_LEGACY) != 0, .legacy_evtype = d->legacy_event_type,
                       .props = d->props, .data_status = d->data_status, .sid = d->sid,
                       .prim_phy = d->prim_phy, .sec_phy = d->sec_phy, .hdr_tx_power = d->tx_power,
                       .periodic_itvl = d->periodic_adv_itvl};
        enqueue(&r, &d->addr, d->rssi, d->data, d->length_data);
        return 0;
    }
#else
    case BLE_GAP_EVENT_DISC: {
        const struct ble_gap_disc_desc *d = &ev->disc;
        adv_rec_t r = {.legacy = true, .legacy_evtype = d->event_type, .prim_phy = 1, .hdr_tx_power = 127};
        enqueue(&r, &d->addr, d->rssi, d->data, d->length_data);
        return 0;
    }
#endif
    case BLE_GAP_EVENT_DISC_COMPLETE:
        if (g_ag.started && s_listen) start_scan();  // 슬롯 중에 스택이 스캔을 끝내면 재시작
        return 0;
    default:
        return 0;
    }
}

static const char *pdu_name(const adv_rec_t *r)
{
    if (r->legacy) {
        switch (r->legacy_evtype) {
        case BLE_HCI_ADV_RPT_EVTYPE_ADV_IND: return "ADV_IND";
        case BLE_HCI_ADV_RPT_EVTYPE_DIR_IND: return "ADV_DIRECT_IND";
        case BLE_HCI_ADV_RPT_EVTYPE_SCAN_IND: return "ADV_SCAN_IND";
        case BLE_HCI_ADV_RPT_EVTYPE_NONCONN_IND: return "ADV_NONCONN_IND";
        case BLE_HCI_ADV_RPT_EVTYPE_SCAN_RSP: return "SCAN_RSP";
        default: return "LEGACY_OTHER";
        }
    }
    if (r->props & PROP_CONNECTABLE) return "EXT_ADV_CONN";
    if (r->props & PROP_SCANNABLE) return "EXT_ADV_SCAN";
    return "EXT_ADV_NONCONN";
}

static void append(char *buf, size_t n, const char *s)
{
    size_t used = strlen(buf);
    if (used && used + 1 < n) strlcat(buf, ";", n);
    strlcat(buf, s, n);
}

// 주소 종류: 공개 / 랜덤 정적 / 해석 가능 사설(RPA) / 해석 불가 사설(NRPA). 랜덤 주소 상위 2비트만 본다.
static const char *addr_kind(const adv_rec_t *r)
{
    if (r->addr_type == BLE_ADDR_PUBLIC || r->addr_type == BLE_ADDR_PUBLIC_ID) return "public";
    switch (r->addr[0] >> 6) {
    case 3: return "random_static";
    case 1: return "rpa";
    case 0: return "nrpa";
    default: return "random_reserved";
    }
}

static const char *phy_name(uint8_t phy)
{
    switch (phy) {
    case 1: return "1M";
    case 2: return "2M";
    case 3: return "coded";
    default: return "";
    }
}

// AD 구조의 타입 번호 목록("01;03;FF")과 Flags 값. 이름·제조사 데이터 등의 값은 꺼내지 않는다.
static void ad_types(const uint8_t *d, uint8_t n, char *out, size_t out_n, int *flags)
{
    out[0] = '\0';
    *flags = -1;
    for (int i = 0; i + 1 < n;) {
        uint8_t l = d[i];
        if (l == 0 || i + 1 + l > n) break;
        char t[4];
        snprintf(t, sizeof t, "%02X", d[i + 1]);
        append(out, out_n, t);
        if (d[i + 1] == 0x01 && l >= 2) *flags = d[i + 2];
        i += 1 + l;
    }
}

// Local Name 에 NAMEPAT 패턴이 들어 있으면 "P<번호>". 이름 원문은 내보내지 않고 바로 지운다.
static void name_pattern(const uint8_t *name, uint8_t name_len, char *out, size_t out_n)
{
    out[0] = '\0';
    if (!name || !name_len) return;
    char nm[32];
    size_t n = name_len < sizeof nm - 1 ? name_len : sizeof nm - 1;
    for (size_t i = 0; i < n; i++) nm[i] = (char)tolower(name[i]);
    nm[n] = '\0';
    for (int i = 0; i < s_n_namepats; i++) {
        if (strstr(nm, s_namepats[i])) { snprintf(out, out_n, "P%d", i + 1); break; }
    }
    memset(nm, 0, sizeof nm);
}

static void writer_task(void *arg)
{
    static char line[DETAIL_LINE_MAX];
    adv_rec_t r;
    for (;;) {
        if (xQueueReceive(s_q, &r, portMAX_DELAY) != pdTRUE) continue;
        char tok[AG_TOKEN_HEX_LEN + 1];
        bool have_tok = ag_token(r.addr, tok);
        const char *akind = addr_kind(&r);
        memset(r.addr, 0, sizeof r.addr);
        if (!have_tok) { s_n_drop++; continue; }

        struct ble_hs_adv_fields f;
        memset(&f, 0, sizeof f);
        ble_hs_adv_parse_fields(&f, r.data, r.len);  // 파싱 오류여도 읽은 부분까지 사용

        char cid[8] = "";
        uint16_t cid_v = 0;
        if (f.mfg_data && f.mfg_data_len >= 2) {
            cid_v = (uint16_t)(f.mfg_data[0] | f.mfg_data[1] << 8);
            snprintf(cid, sizeof cid, "0x%04X", cid_v);
        }
        if (!s_filter_all) {
            bool hit = false;
            for (int i = 0; i < s_n_cids && cid[0]; i++) hit |= (s_cids[i] == cid_v);
            if (!hit) { s_n_filtered++; continue; }
        }

        // 서비스 UUID 목록 + 서비스 데이터의 UUID (구분 없이 같은 컬럼, 대문자 hex)
        char uuids[200] = "", u[40];
        for (int i = 0; i < f.num_uuids16; i++) { snprintf(u, sizeof u, "%04X", f.uuids16[i].value); append(uuids, sizeof uuids, u); }
        for (int i = 0; i < f.num_uuids32; i++) { snprintf(u, sizeof u, "%08lX", (unsigned long)f.uuids32[i].value); append(uuids, sizeof uuids, u); }
        for (int i = 0; i < f.num_uuids128; i++) {
            const uint8_t *v = f.uuids128[i].value;  // 리틀엔디언
            snprintf(u, sizeof u, "%02X%02X%02X%02X-%02X%02X-%02X%02X-%02X%02X-%02X%02X%02X%02X%02X%02X",
                     v[15], v[14], v[13], v[12], v[11], v[10], v[9], v[8], v[7], v[6], v[5], v[4], v[3], v[2], v[1], v[0]);
            append(uuids, sizeof uuids, u);
        }
        if (f.svc_data_uuid16 && f.svc_data_uuid16_len >= 2) {
            snprintf(u, sizeof u, "%04X", f.svc_data_uuid16[0] | f.svc_data_uuid16[1] << 8);
            append(uuids, sizeof uuids, u);
        }

        char txp[8] = "";
        if (f.tx_pwr_lvl_is_present) snprintf(txp, sizeof txp, "%d", f.tx_pwr_lvl);

        // Local Name 원문은 출력하지 않는다. NAMEPAT 일치 시 패턴 번호만.
        char npat[4];
        name_pattern(f.name, f.name_len, npat, sizeof npat);

        int n = snprintf(line, sizeof line,
                 "{\"type\":\"obs\",\"observer_id\":\"%s\",\"t_dev_ms\":%llu,\"modality\":\"ble\","
                 "\"device_token\":\"%s\",\"rssi_dbm\":%d,\"channel\":\"\",\"ble_pdu_type\":\"%s\","
                 "\"ble_company_id\":\"%s\",\"ble_service_uuids\":\"%s\",\"ble_name_pattern\":\"%s\","
                 "\"ble_tx_power_dbm\":\"%s\"",
                 g_ag.observer_id, (unsigned long long)r.t_ms, tok, r.rssi, pdu_name(&r), cid, uuids, npat, txp);
        if (s_detail && n > 0 && n < (int)sizeof line) {
            char types[96];
            int flags;
            ad_types(r.data, r.len, types, sizeof types, &flags);
            char flg[12] = "", hdr_txp[12] = "", sid[12] = "";
            if (flags >= 0) snprintf(flg, sizeof flg, "0x%02X", (unsigned)(flags & 0xFF));
            if (r.hdr_tx_power != 127) snprintf(hdr_txp, sizeof hdr_txp, "%d", r.hdr_tx_power);
            if (!r.legacy) snprintf(sid, sizeof sid, "%u", r.sid);
            n += snprintf(line + n, sizeof line - n,
                 ",\"ble_addr_kind\":\"%s\",\"ble_adv_props\":\"0x%02X\",\"ble_primary_phy\":\"%s\","
                 "\"ble_secondary_phy\":\"%s\",\"ble_adv_sid\":\"%s\",\"ble_periodic_itvl\":%u,"
                 "\"ble_data_status\":%u,\"ble_data_len\":%u,\"ble_ad_types\":\"%s\",\"ble_flags\":\"%s\","
                 "\"ble_mfg_len\":%u,\"ble_hdr_tx_power_dbm\":\"%s\"",
                 akind, r.props, phy_name(r.prim_phy), phy_name(r.sec_phy),
                 sid,
                 r.periodic_itvl, r.data_status, r.len, types, flg, f.mfg_data ? f.mfg_data_len : 0, hdr_txp);
        }
        if (n > 0 && n + 2 < (int)sizeof line) {
            line[n++] = '}';
            line[n] = '\0';
            ag_emit_line(line);
            s_n_out++;
        } else {
            s_n_trunc++;  // 잘린 JSON 은 내보내지 않는다
        }
    }
}

// ---- 명령 ----
// FILTER CID 05D6,FFFF (FILTER ALL 은 main.c 가 ble_filter_all 로), DETAIL ON|OFF, NAMEPAT <a,b,...> | NAMEPAT (비움)
bool ble_cmd(const char *cmd, const char *arg)
{
    if (!strcmp(cmd, "DETAIL")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        if (!strcasecmp(arg, "ON")) s_detail = true;
        else if (!strcasecmp(arg, "OFF")) s_detail = false;
        else { ag_err(cmd, "ON or OFF"); return true; }
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "NAMEPAT")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        char tmp[128];
        strlcpy(tmp, arg, sizeof tmp);
        s_n_namepats = 0;
        for (char *t = strtok(tmp, ","); t && s_n_namepats < MAX_NAMEPATS; t = strtok(NULL, ",")) {
            while (*t == ' ') t++;
            if (!*t) continue;
            char *d = s_namepats[s_n_namepats++];
            strlcpy(d, t, NAMEPAT_LEN);
            for (char *c = d; *c; c++) *c = (char)tolower((unsigned char)*c);
        }
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "FILTER")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        if (!strncasecmp(arg, "CID ", 4)) {
            char tmp[128];
            strlcpy(tmp, arg + 4, sizeof tmp);
            s_n_cids = 0;
            for (char *t = strtok(tmp, ", "); t && s_n_cids < MAX_CIDS; t = strtok(NULL, ", ")) {
                s_cids[s_n_cids++] = (uint16_t)strtoul(t, NULL, 16);
            }
            s_filter_all = (s_n_cids == 0);
            ag_ack(cmd);
            return true;
        }
        return false;  // main.c 가 처리(ALL / NOBEACON)
    }
    return false;
}

void ble_filter_all(void) { s_filter_all = true; s_n_cids = 0; }

// 슬롯 경계에서 호출. 반환: 켜기 성공 여부(호스트 동기 전이면 false).
bool ble_listen(bool on)
{
    if (on) {
        if (!s_synced) return false;
        s_slot_rx = 0;
        s_listen = true;
        if (!start_scan()) { s_listen = false; return false; }
        return true;
    }
    s_listen = false;
    ble_gap_disc_cancel();
    return true;
}

uint32_t ble_take_slot_rx(void) { uint32_t n = s_slot_rx; s_slot_rx = 0; return n; }
bool ble_ready(void) { return s_synced; }

void ble_status(char *buf, size_t n)
{
    // hb 한 줄을 Wi-Fi 와 나눠 쓰므로 짧게
    snprintf(buf, n, "\"ble_n_rx\":%lu,\"ble_n_out\":%lu,\"ble_n_drop\":%lu,\"n_trunc\":%lu",
             (unsigned long)s_n_rx, (unsigned long)s_n_out, (unsigned long)s_n_drop, (unsigned long)s_n_trunc);
}

// ---- NimBLE ----
static void on_sync(void)
{
    ble_hs_util_ensure_addr(0);
    ble_hs_id_infer_auto(0, &s_own_addr_type);
    s_synced = true;
}

static void host_task(void *param)
{
    nimble_port_run();
    nimble_port_freertos_deinit();
}

void ble_init(void)
{
    s_q = xQueueCreate(CONFIG_AIGLASS_BLE_QUEUE_LEN, sizeof(adv_rec_t));
    xTaskCreate(writer_task, "ag_bwriter", 6144, NULL, 4, NULL);
    ESP_ERROR_CHECK(nimble_port_init());
    ble_hs_cfg.sync_cb = on_sync;
    nimble_port_freertos_init(host_task);
}
