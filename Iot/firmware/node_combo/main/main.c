// node_combo: ESP32-C5 한 보드에서 BLE 수동 스캔과 Wi-Fi 엿듣기를 시간을 나눠 번갈아 한다(앱 TDM).
// - 결정: docs/decisions.md G-20 (B), 방식 G-23 제안(앱 TDM, docs/planning/sensor_node_comms.md §3.1).
//   ESP-IDF 공존 표에서 Sniffer + BLE Scan 동시 사용은 불안정(C1)이라, 한 슬롯에는 무선 하나만 켠다.
// - 슈퍼프레임 = Wi-Fi 슬롯 SLOT_WIFI ms → BLE 슬롯 SLOT_BLE ms 반복. 한쪽을 0 으로 두면 다른 쪽만 계속 켠다.
// - Wi-Fi 슬롯 길이에 ±SLOT_JITTER ms 무작위 흔들림을 준다(0.1.1). 고정 주기(0.1.0: 520 ms)는 1 s 간격으로 광고하는
//   기기와 맞물려 광고가 몇 초씩 연달아 Wi-Fi 슬롯에만 떨어졌다(2026-11-03 기록 20261103T050542Z, pairing 광고 8 s 놓침).
//   흔들면 광고마다 BLE 슬롯에 들어갈 확률이 대략 BLE 비율(40%)로 독립에 가까워진다.
// - 슬롯마다 `slot` 줄(coverage)을 낸다: 실제로 들은 시간(listen_ms)과 받은 수(n_rx). 0건 슬롯도 낸다.
//   → 상태·위치 비교에서 "없음"이 "안 들었음"인지 가를 수 있다.
// - 송신하지 않는다: Wi-Fi 는 WIFI_MODE_NULL(연결·스캔 없음), BLE 는 passive 스캔(SCAN_REQ 없음), 광고 없음.
// - 출력 줄(obs/dsum/traffic)은 node_wifi 0.3.0·node_ble 0.2.0 과 같다. modality 로 구분한다.
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "aiglass_common.h"
#include "esp_random.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "parts.h"

static uint16_t s_ble_ms = CONFIG_AIGLASS_SLOT_BLE_MS, s_wifi_ms = CONFIG_AIGLASS_SLOT_WIFI_MS;
static uint16_t s_jitter_ms = CONFIG_AIGLASS_SLOT_JITTER_MS;
static SemaphoreHandle_t s_lock;  // 무선 on/off 는 스케줄러와 STOP(명령 태스크)이 이 잠금 안에서만
static TaskHandle_t s_sched;
static volatile bool s_run;
static bool s_on_w, s_on_b;
static volatile uint32_t s_n_slots, s_n_slot_fail;

static void slot(bool wifi, uint16_t ms, bool toggle)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (!s_run) { xSemaphoreGive(s_lock); return; }
    bool *on = wifi ? &s_on_w : &s_on_b;
    bool ok = true;
    if (toggle || !*on) {
        ok = wifi ? wifi_listen(true) : ble_listen(true);
        *on = ok;
    } else if (wifi) {
        wifi_apply_pending();  // 계속 켜 둔 Wi-Fi 단독: 슬롯 경계에서 CH 만 적용
    }
    if (!ok) s_n_slot_fail++;
    uint8_t ch = wifi_channel();
    uint64_t t0 = ag_now_ms();
    xSemaphoreGive(s_lock);

    uint64_t end = t0 + ms;
    for (;;) {  // STOP 이 알림으로 깨우면 바로 끝낸다. 다른 알림이면 남은 시간만큼 더 기다린다
        uint64_t now = ag_now_ms();
        if (!s_run || now >= end) break;
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(end - now) + 1);
    }

    xSemaphoreTake(s_lock, portMAX_DELAY);
    uint64_t t1 = ag_now_ms();
    uint32_t n = wifi ? wifi_take_slot_rx() : ble_take_slot_rx();
    if (toggle && *on) {
        if (wifi) wifi_listen(false);
        else ble_listen(false);
        *on = false;
    }
    xSemaphoreGive(s_lock);
    uint32_t listen = ok ? (uint32_t)(t1 - t0) : 0;
    if (wifi) wifi_add_listen_ms(listen);
    char chs[8] = "";
    if (wifi) snprintf(chs, sizeof chs, "%u", ch);
    ag_emitf("{\"type\":\"slot\",\"observer_id\":\"%s\",\"t_dev_ms\":%llu,\"t_start_ms\":%llu,\"modality\":\"%s\","
             "\"channel\":%s%s%s,\"listen_ms\":%lu,\"n_rx\":%lu,\"ok\":%s}",
             g_ag.observer_id, (unsigned long long)t1, (unsigned long long)t0, wifi ? "wifi" : "ble",
             wifi ? "" : "\"", wifi ? chs : "", wifi ? "" : "\"", (unsigned long)listen, (unsigned long)n,
             ok ? "true" : "false");
    s_n_slots++;
}

static void sched_task(void *arg)
{
    for (;;) {
        if (!s_run) { ulTaskNotifyTake(pdTRUE, portMAX_DELAY); continue; }
        bool both = s_wifi_ms && s_ble_ms;
        uint16_t w = s_wifi_ms;
        if (both && s_jitter_ms) {  // Wi-Fi 슬롯 = wifi_ms ± jitter (최소 50 ms)
            int v = (int)s_wifi_ms - (int)s_jitter_ms + (int)(esp_random() % (2u * s_jitter_ms + 1u));
            w = (uint16_t)(v < 50 ? 50 : v);
        }
        if (s_wifi_ms) slot(true, w, both);
        if (s_ble_ms && s_run) slot(false, s_ble_ms, both);
    }
}

// ---- 명령 ----
// SLOT <ble_ms> <wifi_ms> [jitter_ms] (STOP 상태, 각 0 또는 50..5000, 둘 다 0 불가, jitter 0..wifi_ms/2)
// FILTER ALL (양쪽) | FILTER NOBEACON (Wi-Fi) | FILTER CID <hex,...> (BLE)
// 나머지: Wi-Fi(CH, TRAFFIC, DSUM, DWIN) → BLE(DETAIL, NAMEPAT)
static bool on_cmd(const char *cmd, const char *arg)
{
    if (!strcmp(cmd, "SLOT")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        char *e, *e2;
        long b = strtol(arg, &e, 10), w = strtol(e, &e2, 10), j = strtol(e2, NULL, 10);
        if (e2 == e) j = -1;
        bool has_j = false;
        for (const char *c = e2; *c; c++) if (*c != ' ') { has_j = true; break; }
        bool okb = b == 0 || (b >= 50 && b <= 5000), okw = w == 0 || (w >= 50 && w <= 5000);
        bool okj = !has_j || (j >= 0 && j <= w / 2);
        if (!okb || !okw || !okj || (b == 0 && w == 0)) {
            ag_err(cmd, "SLOT <ble 0|50..5000> <wifi 0|50..5000> [jitter 0..wifi/2]");
            return true;
        }
        s_ble_ms = (uint16_t)b;
        s_wifi_ms = (uint16_t)w;
        if (has_j) s_jitter_ms = (uint16_t)j;
        else if (s_jitter_ms > s_wifi_ms / 2) s_jitter_ms = (uint16_t)(s_wifi_ms / 2);
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "FILTER")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        if (!strcasecmp(arg, "ALL")) { wifi_filter(false); ble_filter_all(); ag_ack(cmd); return true; }
        if (!strcasecmp(arg, "NOBEACON")) { wifi_filter(true); ag_ack(cmd); return true; }
        if (ble_cmd(cmd, arg)) return true;
        ag_err(cmd, "ALL | NOBEACON | CID <hex,...>");
        return true;
    }
    return wifi_cmd(cmd, arg) || ble_cmd(cmd, arg);
}

static bool needs_key(void) { return true; }

static bool on_start(void)
{
    if (s_ble_ms && !ble_ready()) return false;
    if (s_wifi_ms && !wifi_prepare()) return false;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_on_w = s_on_b = false;
    s_run = true;
    xSemaphoreGive(s_lock);
    xTaskNotifyGive(s_sched);
    return true;
}

static void on_stop(void)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_run = false;
    if (s_on_w) wifi_listen(false);
    if (s_on_b) ble_listen(false);
    s_on_w = s_on_b = false;
    xSemaphoreGive(s_lock);
    xTaskNotifyGive(s_sched);
}

static void status_json(char *buf, size_t n)
{
    wifi_status(buf, n);
    size_t u = strlen(buf);
    if (u + 2 < n) { buf[u++] = ','; buf[u] = '\0'; ble_status(buf + u, n - u); }
    u = strlen(buf);
    if (u < n)
        snprintf(buf + u, n - u, ",\"slot_ble_ms\":%u,\"slot_wifi_ms\":%u,\"slot_jitter_ms\":%u,\"n_slots\":%lu,\"n_slot_fail\":%lu",
                 s_ble_ms, s_wifi_ms, s_jitter_ms, (unsigned long)s_n_slots, (unsigned long)s_n_slot_fail);
}

static const ag_hooks_t HOOKS = {
    .modality = "combo",
    .on_cmd = on_cmd,
    .needs_key = needs_key,
    .on_start = on_start,
    .on_stop = on_stop,
    .status_json = status_json,
};

void app_main(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);
    s_lock = xSemaphoreCreateMutex();
    xTaskCreate(sched_task, "ag_sched", 4096, NULL, 5, &s_sched);
    ag_init(CONFIG_AIGLASS_OBSERVER_ID, &HOOKS);
    wifi_init();
    ble_init();
}
