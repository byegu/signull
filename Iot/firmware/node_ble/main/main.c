// node_ble: 수동 BLE 스캐너 (+ 기준 비컨 모드). XIAO ESP32-C3 / ESP32-C5 DevKitC-1.
// 출력: JSON Lines (USB Serial/JTAG). 필드명은 data/README.md 의 observations.csv 를 따른다.
// 원본 주소는 큐 안에서만 잠시 존재하고, 출력 전에 HMAC 토큰으로 바뀐다.
// DETAIL ON: 특성 파악용 메타데이터(주소 종류, PHY, AD 타입 목록, 길이 등)를 덧붙인다. 값 원문은 내보내지 않는다.
#include <stdio.h>
#include <stdlib.h>
#include <ctype.h>
#include <string.h>

#include "aiglass_common.h"
#include "nvs.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "nvs_flash.h"
#include "chan_probe.h"
#if CONFIG_AIGLASS_NET_UPLINK
#include "net_uplink.h"
#endif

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
    uint8_t rx_chan;             // chan_probe: hdr[0] (가설), CP_CHAN_NONE = 없음
    bool have_hdr;
    uint8_t rx_hdr[CP_HDR_LEN];
    uint8_t len;
    uint8_t data[ADV_COPY_MAX];
} adv_rec_t;

typedef enum { MODE_SCAN, MODE_BEACON } node_mode_t;

static QueueHandle_t s_q;
static uint8_t s_own_addr_type;
static volatile bool s_synced;
static node_mode_t s_mode = MODE_SCAN;
// MODESAVE: 지금 모드를 NVS 에 저장. BEACON 이 저장돼 있으면 부팅해 BLE 가 준비되는 대로 혼자 비컨을 켠다
// (기준 비컨을 노트북 없이 전원만으로 구역 중앙에 둘 때). MODE SCAN + MODESAVE 로 해제.
#define BLE_NVS_NS "ag_ble"
static bool s_beacon_auto;
// 채널 고정 (0.5.7, 2026-11-06). 0 = 기본(37·38·39 모두), 37/38/39 = 그 채널만. 저장 안 함(재부팅하면 0).
// ADVCH: 비컨 광고 채널(NimBLE channel_map, 표준 HCI). SCANCH: 스캔 채널 — XIAO C3 전용, 헤더 없는 컨트롤러 함수
// esp_ble_scan_channel_setting(0|1|2|3) 사용(인자는 역어셈블로 추정, knowledge/esp32c3_ble_scan_channel_fix.md).
// 실제로 고정되는지는 make scanch-test 로 확인한다.
static uint8_t s_adv_ch;
static uint8_t s_scan_ch;
#if CONFIG_IDF_TARGET_ESP32C3
extern int esp_ble_scan_channel_setting(uint8_t ch_idx);  // libbtdm_app.a (arch_main.o), 0 = 기본, 1–3 = 37–39
#endif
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
    if (!g_ag.started) return;
    s_n_rx++;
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
#if CONFIG_IDF_TARGET_ESP32C3
    if (esp_ble_scan_channel_setting(s_scan_ch ? (uint8_t)(s_scan_ch - 36) : 0) != 0) return false;
#endif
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

// 기준 비컨: 비연결 광고, Flags + Manufacturer Data (Company ID 0xFFFF = 테스트용 예약값) + "AG"
static const uint8_t BEACON_ADV[] = {0x02, 0x01, 0x06, 0x05, 0xFF, 0xFF, 0xFF, 'A', 'G'};

static bool start_beacon(void)
{
#if CONFIG_BT_NIMBLE_EXT_ADV
    struct ble_gap_ext_adv_params p = {0};
    p.legacy_pdu = 1;
    p.connectable = 0;
    p.scannable = 0;
    p.own_addr_type = s_own_addr_type;
    p.primary_phy = BLE_HCI_LE_PHY_1M;
    p.secondary_phy = BLE_HCI_LE_PHY_1M;
    p.itvl_min = BLE_GAP_ADV_ITVL_MS(CONFIG_AIGLASS_BEACON_ITVL_MS);
    p.itvl_max = BLE_GAP_ADV_ITVL_MS(CONFIG_AIGLASS_BEACON_ITVL_MS);
    p.tx_power = 127;  // 컨트롤러 기본값
    p.sid = 0;
    p.channel_map = s_adv_ch ? (uint8_t)(1u << (s_adv_ch - 37)) : 0;  // 0 = 컨트롤러 기본(37·38·39)
    if (ble_gap_ext_adv_configure(0, &p, NULL, gap_cb, NULL) != 0) return false;
    struct os_mbuf *m = os_msys_get_pkthdr(sizeof BEACON_ADV, 0);
    if (!m || os_mbuf_append(m, BEACON_ADV, sizeof BEACON_ADV) != 0) return false;
    if (ble_gap_ext_adv_set_data(0, m) != 0) return false;
    return ble_gap_ext_adv_start(0, 0, 0) == 0;
#else
    struct ble_gap_adv_params p = {
        .conn_mode = BLE_GAP_CONN_MODE_NON,
        .disc_mode = BLE_GAP_DISC_MODE_GEN,
        .itvl_min = BLE_GAP_ADV_ITVL_MS(CONFIG_AIGLASS_BEACON_ITVL_MS),
        .itvl_max = BLE_GAP_ADV_ITVL_MS(CONFIG_AIGLASS_BEACON_ITVL_MS),
        .channel_map = s_adv_ch ? (uint8_t)(1u << (s_adv_ch - 37)) : 0,
    };
    if (ble_gap_adv_set_data(BEACON_ADV, sizeof BEACON_ADV) != 0) return false;
    return ble_gap_adv_start(s_own_addr_type, NULL, BLE_HS_FOREVER, &p, gap_cb, NULL) == 0;
#endif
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
                       .periodic_itvl = d->periodic_adv_itvl, .rx_chan = CP_CHAN_NONE};
#if CONFIG_AIGLASS_CHAN_PROBE
        cp_entry_t ce;
        if (g_ag.started && cp_match(d->rssi, d->length_data, d->props, &ce)) {
            r.rx_chan = ce.chan;
            r.have_hdr = ce.chan != CP_CHAN_NONE;
            memcpy(r.rx_hdr, ce.hdr, CP_HDR_LEN);
        }
#endif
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
        if (g_ag.started && s_mode == MODE_SCAN) start_scan();  // 스택이 스캔을 끝내면 재시작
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

#if CONFIG_AIGLASS_NET_UPLINK
// pdu_name 과 같은 분류의 번호 (bin_fmt.h BF_PDU_*, 미리 정한 사전)
static uint8_t pdu_code(const adv_rec_t *r)
{
    if (r->legacy) {
        switch (r->legacy_evtype) {
        case BLE_HCI_ADV_RPT_EVTYPE_ADV_IND: return BF_PDU_ADV_IND;
        case BLE_HCI_ADV_RPT_EVTYPE_DIR_IND: return BF_PDU_ADV_DIRECT_IND;
        case BLE_HCI_ADV_RPT_EVTYPE_SCAN_IND: return BF_PDU_ADV_SCAN_IND;
        case BLE_HCI_ADV_RPT_EVTYPE_NONCONN_IND: return BF_PDU_ADV_NONCONN_IND;
        case BLE_HCI_ADV_RPT_EVTYPE_SCAN_RSP: return BF_PDU_SCAN_RSP;
        default: return BF_PDU_LEGACY_OTHER;
        }
    }
    if (r->props & PROP_CONNECTABLE) return BF_PDU_EXT_ADV_CONN;
    if (r->props & PROP_SCANNABLE) return BF_PDU_EXT_ADV_SCAN;
    return BF_PDU_EXT_ADV_NONCONN;
}
#endif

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

#if CONFIG_AIGLASS_NET_UPLINK
// addr_kind 와 같은 분류의 번호 (bin_fmt.h BF_AK_*)
static uint8_t addr_kind_code(const adv_rec_t *r)
{
    if (r->addr_type == BLE_ADDR_PUBLIC || r->addr_type == BLE_ADDR_PUBLIC_ID) return BF_AK_PUBLIC;
    switch (r->addr[0] >> 6) {
    case 3: return BF_AK_RANDOM_STATIC;
    case 1: return BF_AK_RPA;
    case 0: return BF_AK_NRPA;
    default: return BF_AK_RANDOM_RESERVED;
    }
}

// 이진 업링크 상세(ver 3): AD 타입 번호를 나온 순서대로(최대 BF_AD_MAX)와 Flags 값. 값 원문은 꺼내지 않는다.
static void ad_scan(const uint8_t *d, uint8_t n, bf_obs_t *o)
{
    o->n_ad = 0;
    for (int i = 0; i + 1 < n;) {
        uint8_t l = d[i];
        if (l == 0 || i + 1 + l > n) break;
        if (o->n_ad < BF_AD_MAX) o->ad[o->n_ad++] = d[i + 1];
        if (d[i + 1] == 0x01 && l >= 2 && !(o->dx & BF_DX_FLAGS)) { o->dx |= BF_DX_FLAGS; o->flags = d[i + 2]; }
        i += 1 + l;
    }
}
#endif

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
#if CONFIG_AIGLASS_NET_UPLINK
        uint8_t akc = addr_kind_code(&r);
#endif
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

#if CONFIG_AIGLASS_NET_UPLINK
        if (net_bin_active()) {  // 이진 고정 형식(NETFMT BIN): JSON 대신 고정 레코드로 Wi-Fi 버퍼에 (USB 는 아래 JSON 그대로)
            bf_obs_t o = {.t_ms = (uint32_t)r.t_ms, .rssi = r.rssi, .pdu = pdu_code(&r)};
            for (int i = 0; i < 8; i++) {
                unsigned v = 0;
                sscanf(tok + 2 * i, "%2x", &v);
                o.tok[i] = (uint8_t)v;
            }
            if (cid[0]) { o.pflags |= BF_PF_CID; o.cid = cid_v; }
            if (f.tx_pwr_lvl_is_present) { o.pflags |= BF_PF_TXP; o.txp = f.tx_pwr_lvl; }
            if (npat[0] == 'P' && npat[1] >= '1' && npat[1] <= '4') o.pflags |= (uint8_t)((npat[1] - '0') << BF_PF_NPAT_SHIFT);
            size_t ul = strlen(uuids);
            if (ul) { o.pflags |= BF_PF_UUID; o.uuids = uuids; o.uuid_len = (uint8_t)(ul < BF_UUID_MAX ? ul : BF_UUID_MAX); }
            // 상세(NETDETAIL ON 일 때만 전송, 버퍼에는 늘 쌓음): 주소 종류, 데이터 길이, AD 타입 순서, Flags, 이름·제조사 길이
            o.dx = akc;
            o.dlen = r.len;
            if (r.data_status != 0) o.dx |= BF_DX_TRUNC;
            if (f.name && f.name_len) { o.dx |= BF_DX_NAME; o.name_len = f.name_len; }  // 이름은 길이만
            if (f.mfg_data) { o.dx |= BF_DX_MFG; o.mfg_len = f.mfg_data_len; }
            ad_scan(r.data, r.len, &o);
            net_obs(&o);
        }
#endif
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
            char nlen[8] = "";  // 이름 AD(08/09) 길이, 없으면 빈 값. 이름 원문은 내보내지 않는다
            if (f.name && f.name_len) snprintf(nlen, sizeof nlen, "%u", (unsigned)f.name_len);
            n += snprintf(line + n, sizeof line - n,
                 ",\"ble_addr_kind\":\"%s\",\"ble_adv_props\":\"0x%02X\",\"ble_primary_phy\":\"%s\","
                 "\"ble_secondary_phy\":\"%s\",\"ble_adv_sid\":\"%s\",\"ble_periodic_itvl\":%u,"
                 "\"ble_data_status\":%u,\"ble_data_len\":%u,\"ble_ad_types\":\"%s\",\"ble_flags\":\"%s\","
                 "\"ble_mfg_len\":%u,\"ble_hdr_tx_power_dbm\":\"%s\",\"ble_name_len\":\"%s\"",
                 akind, r.props, phy_name(r.prim_phy), phy_name(r.sec_phy),
                 sid,
                 r.periodic_itvl, r.data_status, r.len, types, flg, f.mfg_data ? f.mfg_data_len : 0, hdr_txp, nlen);
#if CONFIG_AIGLASS_CHAN_PROBE
            if (n > 0 && n < (int)sizeof line) {
                char rc[4] = "", rh[2 * CP_HDR_LEN + 1] = "";
                if (r.have_hdr) {
                    snprintf(rc, sizeof rc, "%u", r.rx_chan);
                    for (int i = 0; i < CP_HDR_LEN; i++) snprintf(rh + 2 * i, 3, "%02x", r.rx_hdr[i]);
                }
                n += snprintf(line + n, sizeof line - n, ",\"ble_rx_chan\":\"%s\",\"ble_rx_hdr\":\"%s\"", rc, rh);
            }
#endif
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
// MODE SCAN|BEACON, FILTER ALL | FILTER CID 05D6,FFFF, DETAIL ON|OFF, NAMEPAT <a,b,...> | NAMEPAT (비움),
// ADVCH 0|37|38|39 (비컨 광고 채널), SCANCH 0|37|38|39 (스캔 채널, C3 전용)
static bool on_cmd(const char *cmd, const char *arg)
{
#if CONFIG_AIGLASS_NET_UPLINK
    if (net_cmd(cmd, arg)) return true;
#endif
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
    if (!strcmp(cmd, "MODE")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        if (!strcasecmp(arg, "SCAN")) s_mode = MODE_SCAN;
        else if (!strcasecmp(arg, "BEACON")) s_mode = MODE_BEACON;
        else { ag_err(cmd, "SCAN or BEACON"); return true; }
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "ADVCH") || !strcmp(cmd, "SCANCH")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        char *end;
        long c = strtol(arg, &end, 10);
        if (*arg == '\0' || *end != '\0' || !(c == 0 || (c >= 37 && c <= 39))) { ag_err(cmd, "0, 37, 38 or 39"); return true; }
#if !CONFIG_IDF_TARGET_ESP32C3
        if (!strcmp(cmd, "SCANCH") && c != 0) { ag_err(cmd, "scan channel fix: ESP32-C3 only"); return true; }
#endif
        if (!strcmp(cmd, "ADVCH")) s_adv_ch = (uint8_t)c;
        else s_scan_ch = (uint8_t)c;
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "MODESAVE")) {
        nvs_handle_t h;
        if (nvs_open(BLE_NVS_NS, NVS_READWRITE, &h) != ESP_OK) { ag_err(cmd, "nvs"); return true; }
        esp_err_t e = nvs_set_u8(h, "mode", (uint8_t)s_mode);
        if (e == ESP_OK) e = nvs_commit(h);
        nvs_close(h);
        if (e != ESP_OK) { ag_err(cmd, "nvs"); return true; }
        s_beacon_auto = (s_mode == MODE_BEACON);
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "FILTER")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        if (!strcasecmp(arg, "ALL")) { s_filter_all = true; s_n_cids = 0; ag_ack(cmd); return true; }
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
        ag_err(cmd, "ALL or CID <hex,...>");
        return true;
    }
    return false;
}

static bool needs_key(void) { return s_mode == MODE_SCAN; }

static bool on_start(void)
{
    if (!s_synced) return false;
#if CONFIG_AIGLASS_CHAN_PROBE
    cp_reset();
#endif
    return s_mode == MODE_SCAN ? start_scan() : start_beacon();
}

static void on_stop(void)
{
    if (s_mode == MODE_SCAN) {
        ble_gap_disc_cancel();
    } else {
#if CONFIG_BT_NIMBLE_EXT_ADV
        ble_gap_ext_adv_stop(0);
#else
        ble_gap_adv_stop();
#endif
    }
}

static void status_json(char *buf, size_t n)
{
    snprintf(buf, n, "\"mode\":\"%s\",\"filter\":\"%s\",\"detail\":%s,\"n_rx\":%lu,\"n_out\":%lu,\"n_drop\":%lu,"
             "\"n_filtered\":%lu,\"n_trunc\":%lu,\"q_free\":%u,\"adv_ch\":%u,\"scan_ch\":%u",
             s_mode == MODE_SCAN ? "scan" : "beacon", s_filter_all ? "all" : "cid", s_detail ? "true" : "false",
             (unsigned long)s_n_rx, (unsigned long)s_n_out, (unsigned long)s_n_drop, (unsigned long)s_n_filtered,
             (unsigned long)s_n_trunc, (unsigned)uxQueueSpacesAvailable(s_q), (unsigned)s_adv_ch, (unsigned)s_scan_ch);
#if CONFIG_AIGLASS_CHAN_PROBE
    size_t used = strlen(buf);
    if (used < n) cp_stats_json(buf + used, n - used);
#endif
#if CONFIG_AIGLASS_NET_UPLINK
    size_t u2 = strlen(buf);
    if (u2 < n) net_status(buf + u2, n - u2);
#endif
}

static const ag_hooks_t HOOKS = {
    .modality = "ble",
    .on_cmd = on_cmd,
    .needs_key = needs_key,
    .on_start = on_start,
    .on_stop = on_stop,
    .status_json = status_json,
};

// ---- NimBLE ----
static void on_sync(void)
{
    ble_hs_util_ensure_addr(0);
    ble_hs_id_infer_auto(0, &s_own_addr_type);
    s_synced = true;
    if (s_beacon_auto && !g_ag.started) {  // 저장된 BEACON: 키 없이 바로 비컨
        s_mode = MODE_BEACON;
        if (start_beacon()) {
            g_ag.started = true;
            ag_emitf("{\"type\":\"beacon_auto\",\"observer_id\":\"%s\",\"itvl_ms\":%d}", g_ag.observer_id, CONFIG_AIGLASS_BEACON_ITVL_MS);
        }
    }
}

static void host_task(void *param)
{
    nimble_port_run();
    nimble_port_freertos_deinit();
}

void app_main(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    s_q = xQueueCreate(CONFIG_AIGLASS_QUEUE_LEN, sizeof(adv_rec_t));
    xTaskCreate(writer_task, "ag_writer", 6144, NULL, 4, NULL);
    {
        nvs_handle_t h;
        uint8_t m = 0;
        if (nvs_open(BLE_NVS_NS, NVS_READONLY, &h) == ESP_OK) {
            if (nvs_get_u8(h, "mode", &m) == ESP_OK && m == MODE_BEACON) s_beacon_auto = true;
            nvs_close(h);
        }
    }
    ag_init(CONFIG_AIGLASS_OBSERVER_ID, &HOOKS);

    ESP_ERROR_CHECK(nimble_port_init());
    ble_hs_cfg.sync_cb = on_sync;
    nimble_port_freertos_init(host_task);
#if CONFIG_AIGLASS_NET_UPLINK
    net_init();
#endif
}
