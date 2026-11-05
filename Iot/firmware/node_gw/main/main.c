// node_gw — BLE 중앙 게이트웨이 (ESP32-C5, 결정 G-29 2026-11-05).
//
// - Wi-Fi 엿듣기 센서(node_wifi BLE_UPLINK)들을 찾아 연결하고(서비스 UUID 로 구분), DATA 특성의 알림을 받아
//   스트림 [A5 5A][길이 u16][데이터그램] 을 다시 묶은 뒤, 데이터그램을 USB 로 한 줄씩 넘긴다:
//     {"type":"dg","link":<번호>,"oid":"<observer_id>","t_gw_ms":<게이트웨이 받은 시각>,"b64":"<데이터그램 base64>"}
//   데이터그램은 node_ble UDP 와 같은 형식 → 호스트는 tools/aiglass/net_udp.parse 로 푼다.
// - 연결 조건은 게이트웨이가 정한다(GWITVL, 기본 CONFIG_AIGLASS_GW_ITVL_MS — 시작값, 실측으로 정함).
//   간격이 길수록 센서의 BLE 무선 사용이 줄어 엿듣기 손실이 줄 것으로 예상(추정, 공존표 Sniffer×BLE 연결 = C1).
// - 호스트 → 센서 명령: SEND <observer_id|*> <명령…> → 센서 CMD 특성에 쓰기. 센서는 키·네트워크 설정을 원격으로 받지 않는다.
// - 5 s 마다 각 센서에 SYNC <t_gw_ms> gw 를 보낸다(시간 정렬, 0.3.0).
// - 5 s 마다 {"type":"gw","links":[…]} 로 링크별 상태(RSSI·MTU·데이터그램·바이트·동기 오류·마지막 수신 경과)를 낸다.
//   연결·끊김은 {"type":"gwlink","event":"conn|disc",…} 로 바로 낸다.
// - 센서의 BLE 주소는 RAM 에서 중복 연결 확인에만 쓰고 출력하지 않는다(firmware/AGENTS.md). 구분은 링크 번호·observer_id.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "aiglass_common.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "nvs_flash.h"

// node_wifi/main/ble_uplink.c 와 같은 UUID
#define AG_UUID(last) BLE_UUID128_INIT(0x01, 0xd9, 0xb7, 0xe5, 0xc3, 0xa1, 0x3a, 0x9d, 0x7e, 0x4f, 0x2b, 0x5c, last, 0x00, 0x1e, 0x6a)
static const ble_uuid128_t SVC_UUID = AG_UUID(0x01);
static const ble_uuid128_t DATA_UUID = AG_UUID(0x02);
static const ble_uuid128_t CMD_UUID = AG_UUID(0x03);

#define MAX_LINKS CONFIG_AIGLASS_GW_MAX_LINKS
#define RX_CAP 6144

enum { L_FREE = 0, L_DISC, L_READY };

typedef struct {
    int state;
    uint16_t conn;
    ble_addr_t addr;  // 중복 연결 확인용(출력 안 함)
    char oid[32];
    uint16_t svc_start, svc_end, data_h, cmd_h, cccd_h;
    uint16_t mtu;
    uint8_t rx[RX_CAP];
    size_t rx_n;
    uint32_t n_dg, n_bytes, n_bad, n_notif;
    uint64_t last_ms;
} link_t;

static link_t s_links[MAX_LINKS];
static uint8_t s_own_addr_type;
static volatile bool s_synced, s_connecting;
static volatile bool s_run;  // START~STOP (공통 코드는 on_start 뒤에 g_ag.started 를 켜므로 따로 둔다)
static uint16_t s_itvl_ms = CONFIG_AIGLASS_GW_ITVL_MS;
static int s_max_links = MAX_LINKS;
static volatile uint32_t s_n_conn, s_n_disc, s_n_dg, s_n_bad;

static void scan_start(void);
static int gap_cb(struct ble_gap_event *ev, void *arg);

static link_t *link_by_conn(uint16_t conn)
{
    for (int i = 0; i < MAX_LINKS; i++)
        if (s_links[i].state != L_FREE && s_links[i].conn == conn) return &s_links[i];
    return NULL;
}

static int n_links(void)
{
    int n = 0;
    for (int i = 0; i < MAX_LINKS; i++) n += s_links[i].state != L_FREE;
    return n;
}

// ---- base64 ----
static const char B64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

static size_t b64(const uint8_t *in, size_t n, char *out)
{
    size_t o = 0;
    for (size_t i = 0; i < n; i += 3) {
        uint32_t v = (uint32_t)in[i] << 16 | (i + 1 < n ? (uint32_t)in[i + 1] << 8 : 0) | (i + 2 < n ? in[i + 2] : 0);
        out[o++] = B64[v >> 18 & 63];
        out[o++] = B64[v >> 12 & 63];
        out[o++] = i + 1 < n ? B64[v >> 6 & 63] : '=';
        out[o++] = i + 2 < n ? B64[v & 63] : '=';
    }
    out[o] = '\0';
    return o;
}

// ---- 스트림 → 데이터그램 → USB 줄 ----
static char s_line[96 + (RX_CAP * 4) / 3 + 8];  // host 작업(NimBLE)에서만 씀

static void rx_process(link_t *l)
{
    for (;;) {
        if (l->rx_n < 4) return;
        if (l->rx[0] != 0xA5 || l->rx[1] != 0x5A) {  // 동기 다시 잡기
            size_t k = 1;
            while (k + 1 < l->rx_n && !(l->rx[k] == 0xA5 && l->rx[k + 1] == 0x5A)) k++;
            if (k + 1 >= l->rx_n && !(l->rx[l->rx_n - 1] == 0xA5)) k = l->rx_n;
            memmove(l->rx, l->rx + k, l->rx_n - k);
            l->rx_n -= k;
            l->n_bad++;
            s_n_bad++;
            continue;
        }
        uint16_t len;
        memcpy(&len, l->rx + 2, 2);
        if (len < 18 || len > RX_CAP - 4) {  // 말이 안 되는 길이: 표식만 버리고 다시 동기
            memmove(l->rx, l->rx + 2, l->rx_n - 2);
            l->rx_n -= 2;
            l->n_bad++;
            s_n_bad++;
            continue;
        }
        if (l->rx_n < 4u + len) return;  // 더 받아야 함
        const uint8_t *dg = l->rx + 4;
        if (dg[0] == 'A' && dg[1] == 'G') {
            uint8_t on = dg[16] < 31 ? dg[16] : 31;
            if (17u + on <= len) {
                memcpy(l->oid, dg + 17, on);
                l->oid[on] = '\0';
                for (int i = 0; i < on; i++)  // observer_id 는 출력 줄 안에 들어간다 → JSON 에 안전한 글자만
                    if (l->oid[i] == '"' || l->oid[i] == '\\' || (uint8_t)l->oid[i] < 0x20) l->oid[i] = '_';
            }
            int n = snprintf(s_line, sizeof s_line, "{\"type\":\"dg\",\"link\":%d,\"oid\":\"%s\",\"t_gw_ms\":%llu,\"b64\":\"",
                             (int)(l - s_links), l->oid, (unsigned long long)ag_now_ms());  // 받은 시각(지연·시간 정렬)
            n += (int)b64(dg, len, s_line + n);
            s_line[n++] = '"';
            s_line[n++] = '}';
            s_line[n] = '\0';
            ag_emit_line(s_line);
            l->n_dg++;
            s_n_dg++;
        } else {
            l->n_bad++;
            s_n_bad++;
        }
        memmove(l->rx, l->rx + 4 + len, l->rx_n - 4 - len);
        l->rx_n -= 4u + len;
    }
}

// ---- GATT 찾기 → 구독 ----
static int on_subscribed(uint16_t conn, const struct ble_gatt_error *err, struct ble_gatt_attr *attr, void *arg)
{
    link_t *l = link_by_conn(conn);
    if (!l) return 0;
    if (err->status == 0) {
        l->state = L_READY;
        ag_emitf("{\"type\":\"gwlink\",\"event\":\"ready\",\"link\":%d,\"mtu\":%u}", (int)(l - s_links), l->mtu);
    } else {
        ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
    }
    return 0;
}

static int on_dsc(uint16_t conn, const struct ble_gatt_error *err, uint16_t chr_val_handle,
                  const struct ble_gatt_dsc *dsc, void *arg)
{
    link_t *l = link_by_conn(conn);
    if (!l) return 0;
    if (err->status == 0 && dsc && ble_uuid_u16(&dsc->uuid.u) == BLE_GATT_DSC_CLT_CFG_UUID16 && !l->cccd_h)
        l->cccd_h = dsc->handle;
    if (err->status == BLE_HS_EDONE) {
        if (!l->cccd_h) { ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM); return 0; }
        static const uint8_t on[2] = {1, 0};
        ble_gattc_write_flat(conn, l->cccd_h, on, sizeof on, on_subscribed, NULL);
    }
    return 0;
}

static int on_chr(uint16_t conn, const struct ble_gatt_error *err, const struct ble_gatt_chr *chr, void *arg)
{
    link_t *l = link_by_conn(conn);
    if (!l) return 0;
    if (err->status == 0 && chr) {
        if (!ble_uuid_cmp(&chr->uuid.u, &DATA_UUID.u)) l->data_h = chr->val_handle;
        else if (!ble_uuid_cmp(&chr->uuid.u, &CMD_UUID.u)) l->cmd_h = chr->val_handle;
    } else if (err->status == BLE_HS_EDONE) {
        if (!l->data_h) { ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM); return 0; }
        ble_gattc_disc_all_dscs(conn, l->data_h, l->svc_end, on_dsc, NULL);
    }
    return 0;
}

static int on_svc(uint16_t conn, const struct ble_gatt_error *err, const struct ble_gatt_svc *svc, void *arg)
{
    link_t *l = link_by_conn(conn);
    if (!l) return 0;
    if (err->status == 0 && svc) {
        l->svc_start = svc->start_handle;
        l->svc_end = svc->end_handle;
    } else if (err->status == BLE_HS_EDONE) {
        if (!l->svc_start) { ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM); return 0; }
        ble_gattc_disc_all_chrs(conn, l->svc_start, l->svc_end, on_chr, NULL);
    }
    return 0;
}

static int on_mtu(uint16_t conn, const struct ble_gatt_error *err, uint16_t mtu, void *arg)
{
    link_t *l = link_by_conn(conn);
    if (l && err->status == 0) l->mtu = mtu;
    ble_gattc_disc_svc_by_uuid(conn, &SVC_UUID.u, on_svc, NULL);
    return 0;
}

// ---- 찾기·연결 ----
static bool adv_has_svc(const uint8_t *data, uint8_t len)
{
    struct ble_hs_adv_fields f;
    if (ble_hs_adv_parse_fields(&f, data, len) != 0) return false;
    for (int i = 0; i < f.num_uuids128; i++)
        if (!ble_uuid_cmp(&f.uuids128[i].u, &SVC_UUID.u)) return true;
    return false;
}

static bool addr_linked(const ble_addr_t *a)
{
    for (int i = 0; i < MAX_LINKS; i++)
        if (s_links[i].state != L_FREE && !ble_addr_cmp(&s_links[i].addr, a)) return true;
    return false;
}

static void connect_to(const ble_addr_t *a)
{
    if (ble_gap_disc_cancel() != 0) return;
    uint16_t itvl = (uint16_t)(s_itvl_ms * 4 / 5);  // 1.25 ms 단위
    if (itvl < 6) itvl = 6;
    uint32_t tmo = (uint32_t)s_itvl_ms * 8;  // 감독 시간 = 간격 × 8 (최소 2 s, 최대 32 s)
    if (tmo < 2000) tmo = 2000;
    if (tmo > 32000) tmo = 32000;
    struct ble_gap_conn_params cp = {.scan_itvl = 0x0010, .scan_window = 0x0010, .itvl_min = itvl, .itvl_max = itvl,
                                     .latency = 0, .supervision_timeout = (uint16_t)(tmo / 10),
                                     .min_ce_len = 0, .max_ce_len = 0};
    s_connecting = true;
    if (ble_gap_connect(s_own_addr_type, a, 5000, &cp, gap_cb, NULL) != 0) {
        s_connecting = false;
        scan_start();
    }
}

static void scan_start(void)
{
    if (!s_synced || !s_run || s_connecting || n_links() >= s_max_links || ble_gap_disc_active()) return;
    struct ble_gap_disc_params p = {.itvl = BLE_GAP_SCAN_ITVL_MS(100), .window = BLE_GAP_SCAN_WIN_MS(50),
                                    .filter_policy = BLE_HCI_SCAN_FILT_NO_WL, .limited = 0, .passive = 1,
                                    .filter_duplicates = 1};
    ble_gap_disc(s_own_addr_type, BLE_HS_FOREVER, &p, gap_cb, NULL);
}

static int gap_cb(struct ble_gap_event *ev, void *arg)
{
    switch (ev->type) {
    case BLE_GAP_EVENT_DISC:
        if (!s_connecting && n_links() < s_max_links && adv_has_svc(ev->disc.data, ev->disc.length_data) &&
            !addr_linked(&ev->disc.addr))
            connect_to(&ev->disc.addr);
        return 0;
    case BLE_GAP_EVENT_DISC_COMPLETE:
        scan_start();
        return 0;
    case BLE_GAP_EVENT_CONNECT: {
        s_connecting = false;
        if (ev->connect.status == 0) {
            link_t *l = NULL;
            for (int i = 0; i < MAX_LINKS && !l; i++)
                if (s_links[i].state == L_FREE) l = &s_links[i];
            if (!l) { ble_gap_terminate(ev->connect.conn_handle, BLE_ERR_CONN_LIMIT); scan_start(); return 0; }
            memset(l, 0, sizeof *l);
            l->state = L_DISC;
            l->conn = ev->connect.conn_handle;
            l->mtu = 23;
            struct ble_gap_conn_desc d;
            if (ble_gap_conn_find(l->conn, &d) == 0) l->addr = d.peer_id_addr;
            l->last_ms = ag_now_ms();
            s_n_conn++;
            ag_emitf("{\"type\":\"gwlink\",\"event\":\"conn\",\"link\":%d,\"itvl_ms\":%u}", (int)(l - s_links), s_itvl_ms);
            ble_gap_set_data_len(l->conn, 251, 2120);  // 지원되면 긴 패킷(실패해도 계속)
            ble_gap_set_prefered_le_phy(l->conn, BLE_GAP_LE_PHY_2M_MASK, BLE_GAP_LE_PHY_2M_MASK, 0);
            ble_gattc_exchange_mtu(l->conn, on_mtu, NULL);
        }
        scan_start();
        return 0;
    }
    case BLE_GAP_EVENT_DISCONNECT: {
        link_t *l = link_by_conn(ev->disconnect.conn.conn_handle);
        if (l) {
            ag_emitf("{\"type\":\"gwlink\",\"event\":\"disc\",\"link\":%d,\"oid\":\"%s\",\"reason\":%d,\"dg\":%lu}",
                     (int)(l - s_links), l->oid, ev->disconnect.reason, (unsigned long)l->n_dg);
            memset(&l->addr, 0, sizeof l->addr);
            l->state = L_FREE;
        }
        s_n_disc++;
        scan_start();
        return 0;
    }
    case BLE_GAP_EVENT_NOTIFY_RX: {
        link_t *l = link_by_conn(ev->notify_rx.conn_handle);
        if (!l || ev->notify_rx.attr_handle != l->data_h) return 0;
        uint16_t n = OS_MBUF_PKTLEN(ev->notify_rx.om);
        if (l->rx_n + n > RX_CAP) { l->rx_n = 0; l->n_bad++; s_n_bad++; }  // 넘치면 비우고 다시 동기
        os_mbuf_copydata(ev->notify_rx.om, 0, n, l->rx + l->rx_n);
        l->rx_n += n;
        l->n_bytes += n;
        l->n_notif++;
        l->last_ms = ag_now_ms();
        rx_process(l);
        return 0;
    }
    case BLE_GAP_EVENT_MTU: {
        link_t *l = link_by_conn(ev->mtu.conn_handle);
        if (l) l->mtu = ev->mtu.value;
        return 0;
    }
    default:
        return 0;
    }
}

// ---- 상태 줄 ----
static void gw_line(void)
{
    char buf[1400];
    int n = snprintf(buf, sizeof buf, "{\"type\":\"gw\",\"observer_id\":\"%s\",\"t_dev_ms\":%llu,\"itvl_ms\":%u,\"links\":[",
                     g_ag.observer_id, (unsigned long long)ag_now_ms(), s_itvl_ms);
    bool first = true;
    uint64_t now = ag_now_ms();
    for (int i = 0; i < MAX_LINKS && n < (int)sizeof buf - 200; i++) {
        link_t *l = &s_links[i];
        if (l->state == L_FREE) continue;
        int8_t rssi = 0;
        ble_gap_conn_rssi(l->conn, &rssi);
        n += snprintf(buf + n, sizeof buf - n,
                      "%s{\"link\":%d,\"oid\":\"%s\",\"st\":\"%s\",\"rssi\":%d,\"mtu\":%u,\"dg\":%lu,\"bytes\":%lu,\"bad\":%lu,"
                      "\"age_ms\":%llu}",
                      first ? "" : ",", i, l->oid, l->state == L_READY ? "ready" : "disc", rssi, l->mtu,
                      (unsigned long)l->n_dg, (unsigned long)l->n_bytes, (unsigned long)l->n_bad,
                      (unsigned long long)(now - l->last_ms));
        first = false;
    }
    snprintf(buf + n, sizeof buf - n, "]}");
    ag_emit_line(buf);
}

// 각 센서에 게이트웨이 시각을 보낸다(SYNC <t_gw_ms> gw). 센서는 받은 순간의 자기 시각을 붙여 sync 줄로 답하고,
// 그 줄은 데이터그램으로 돌아온다 → 호스트가 센서↔게이트웨이 오프셋을 추정(tools/aiglass/timesync.py).
// 게이트웨이↔노트북 오프셋은 노트북이 USB 로 보내는 SYNC 로 따로 잡는다. 전달은 다음 연결 이벤트 때(지연 0~간격).
static void sync_links(void)
{
    char msg[48];
    for (int i = 0; i < MAX_LINKS; i++) {
        link_t *l = &s_links[i];
        if (l->state != L_READY || !l->cmd_h) continue;
        int m = snprintf(msg, sizeof msg, "SYNC %llu gw\n", (unsigned long long)ag_now_ms());
        ble_gattc_write_no_rsp_flat(l->conn, l->cmd_h, msg, (uint16_t)m);
    }
}

static void status_task(void *arg)
{
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(CONFIG_AIGLASS_HEARTBEAT_MS));
        gw_line();
        sync_links();
    }
}

// ---- 명령 ----
// SEND <observer_id|*> <명령…>, GWITVL <ms>, GWMAX <n>, GWINFO
static bool on_cmd(const char *cmd, const char *arg)
{
    if (!strcmp(cmd, "SEND")) {
        char oid[32] = "";
        int k = 0;
        if (sscanf(arg, "%31s %n", oid, &k) != 1 || !arg[k]) { ag_err(cmd, "SEND <observer_id|*> <command>"); return true; }
        char msg[200];
        int m = snprintf(msg, sizeof msg, "%s\n", arg + k);
        int sent = 0;
        for (int i = 0; i < MAX_LINKS; i++) {
            link_t *l = &s_links[i];
            if (l->state != L_READY || !l->cmd_h) continue;
            if (strcmp(oid, "*") && strcmp(oid, l->oid)) continue;
            if (ble_gattc_write_no_rsp_flat(l->conn, l->cmd_h, msg, (uint16_t)m) == 0) sent++;
        }
        if (!sent) { ag_err(cmd, "no ready link"); return true; }
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "GWITVL")) {
        int ms = atoi(arg);
        if (ms < 8 || ms > 4000) { ag_err(cmd, "8..4000 ms"); return true; }
        s_itvl_ms = (uint16_t)ms;
        uint16_t itvl = (uint16_t)(ms * 4 / 5);
        uint32_t tmo = (uint32_t)ms * 8;
        if (tmo < 2000) tmo = 2000;
        if (tmo > 32000) tmo = 32000;
        struct ble_gap_upd_params up = {.itvl_min = itvl, .itvl_max = itvl, .latency = 0,
                                        .supervision_timeout = (uint16_t)(tmo / 10)};
        for (int i = 0; i < MAX_LINKS; i++)  // 이미 연결된 센서에도 적용 요청
            if (s_links[i].state != L_FREE) ble_gap_update_params(s_links[i].conn, &up);
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "GWMAX")) {
        int v = atoi(arg);
        if (v < 1 || v > MAX_LINKS) { ag_err(cmd, "1..CONFIG_AIGLASS_GW_MAX_LINKS"); return true; }
        s_max_links = v;
        ag_ack(cmd);
        scan_start();
        return true;
    }
    if (!strcmp(cmd, "GWINFO")) {
        gw_line();
        return true;
    }
    return false;
}

static bool needs_key(void) { return false; }  // 게이트웨이는 토큰을 만들지 않는다

static bool on_start(void)
{
    s_run = true;
    scan_start();
    return s_synced;
}

static void on_stop(void)
{
    s_run = false;
    ble_gap_disc_cancel();
    for (int i = 0; i < MAX_LINKS; i++)
        if (s_links[i].state != L_FREE) ble_gap_terminate(s_links[i].conn, BLE_ERR_REM_USER_CONN_TERM);
}

static void status_json(char *buf, size_t n)
{
    int ready = 0;
    for (int i = 0; i < MAX_LINKS; i++) ready += s_links[i].state == L_READY;
    snprintf(buf, n, "\"links\":%d,\"ready\":%d,\"scan\":%s,\"itvl_ms\":%u,\"n_conn\":%lu,\"n_disc\":%lu,\"n_dg\":%lu,\"n_bad\":%lu",
             n_links(), ready, ble_gap_disc_active() ? "true" : "false", s_itvl_ms, (unsigned long)s_n_conn,
             (unsigned long)s_n_disc, (unsigned long)s_n_dg, (unsigned long)s_n_bad);
}

static const ag_hooks_t HOOKS = {
    .modality = "gw",
    .on_cmd = on_cmd,
    .needs_key = needs_key,
    .on_start = on_start,
    .on_stop = on_stop,
    .status_json = status_json,
};

static void on_sync(void)
{
    ble_hs_util_ensure_addr(0);
    ble_hs_id_infer_auto(0, &s_own_addr_type);
    s_synced = true;
    scan_start();
}

static void host_task(void *arg)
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
    ag_init(CONFIG_AIGLASS_OBSERVER_ID, &HOOKS);
    ESP_ERROR_CHECK(nimble_port_init());
    ble_hs_cfg.sync_cb = on_sync;
    nimble_port_freertos_init(host_task);
    xTaskCreate(status_task, "ag_gwstat", 4096, NULL, 3, NULL);
}
