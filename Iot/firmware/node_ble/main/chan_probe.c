// 설명은 chan_probe.h. 링크 옵션은 main/CMakeLists.txt (CONFIG_AIGLASS_CHAN_PROBE).
#include "sdkconfig.h"
#if CONFIG_AIGLASS_CHAN_PROBE
#include "chan_probe.h"

#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

// 단일 생산자(컨트롤러 LL 문맥) / 단일 소비자(NimBLE 호스트 태스크) 링. C5 는 단일 코어.
#define RING 128
#define MATCH_WINDOW 8
static cp_entry_t s_ring[RING];
static volatile uint32_t s_head, s_tail;

static volatile bool s_in_rx;
static TaskHandle_t s_rx_task;
static uint8_t s_hdr[CP_HDR_LEN];

static volatile uint32_t n_rx_calls, n_rx_isr, n_ev_in_rx, n_ev_out_rx, n_multi, n_ring_full, n_send_fail;
static volatile uint32_t n_match, n_nomatch, n_skip;

// 시그니처: 디스어셈블로 확인 (a0=ptype, a1=rxbuf, a2=hdr). 레지스터 값을 그대로 넘기려고 uintptr_t 로 받는다.
extern void __real_r_ble_ll_scan_rx_pkt_in(uintptr_t ptype, uintptr_t rxbuf, uintptr_t hdr);
extern int __real_r_ble_ll_hci_event_send(uint8_t *ev);

void __wrap_r_ble_ll_scan_rx_pkt_in(uintptr_t ptype, uintptr_t rxbuf, uintptr_t hdr)
{
    n_rx_calls++;
    if (xPortInIsrContext()) n_rx_isr++;
    if (hdr) memcpy(s_hdr, (const void *)hdr, CP_HDR_LEN);
    s_rx_task = xTaskGetCurrentTaskHandle();
    s_in_rx = true;
    __real_r_ble_ll_scan_rx_pkt_in(ptype, rxbuf, hdr);
    s_in_rx = false;
}

// HCI LE 확장 광고 보고(0x3E/0x0D) 한 건짜리의 필드 위치 (Core Spec Vol 4 Part E 7.7.65.13):
// [0]=0x3E [1]=len [2]=0x0D [3]=num [4..5]=evtype [6]=addr_type [7..12]=addr [13]=pphy [14]=sphy
// [15]=sid [16]=tx_power [17]=rssi [18..19]=per_itvl [20]=dir_type [21..26]=dir_addr [27]=data_len
int __wrap_r_ble_ll_hci_event_send(uint8_t *ev)
{
    bool pushed = false;
    if (ev && ev[0] == 0x3E && ev[1] >= 2 && ev[2] == 0x0D) {
        bool in_rx = s_in_rx && s_rx_task == xTaskGetCurrentTaskHandle();
        if (in_rx) n_ev_in_rx++; else n_ev_out_rx++;
        if (ev[3] != 1) {
            n_multi++;
        } else if (ev[1] >= 26) {
            if (s_tail - s_head >= RING) {
                n_ring_full++;
            } else {
                cp_entry_t *e = &s_ring[s_tail % RING];
                e->chan = in_rx ? s_hdr[0] : CP_CHAN_NONE;
                if (in_rx) memcpy(e->hdr, s_hdr, CP_HDR_LEN); else memset(e->hdr, 0, CP_HDR_LEN);
                e->ev_rssi = (int8_t)ev[17];
                e->data_len = ev[27];
                e->evtype = ev[4] & 0x1F;
                __asm__ volatile("" ::: "memory");
                s_tail++;
                pushed = true;
            }
        }
    }
    int rc = __real_r_ble_ll_hci_event_send(ev);
    if (rc != 0 && pushed) {  // 호스트로 못 갔으면 방금 넣은 항목을 되돌린다 (생산자 쪽만 건드림)
        s_tail--;
        n_send_fail++;
    }
    return rc;
}

bool cp_match(int8_t rssi, uint8_t data_len, uint8_t props, cp_entry_t *out)
{
    uint32_t avail = s_tail - s_head;
    uint32_t lim = avail < MATCH_WINDOW ? avail : MATCH_WINDOW;
    for (uint32_t k = 0; k < lim; k++) {
        const cp_entry_t *e = &s_ring[(s_head + k) % RING];
        if (e->ev_rssi == rssi && e->data_len == data_len && e->evtype == (props & 0x1F)) {
            *out = *e;
            __asm__ volatile("" ::: "memory");
            s_head += k + 1;
            n_match++;
            n_skip += k;
            return true;
        }
    }
    n_nomatch++;
    return false;
}

void cp_reset(void)
{
    s_head = s_tail;
    n_rx_calls = n_rx_isr = n_ev_in_rx = n_ev_out_rx = n_multi = n_ring_full = n_send_fail = 0;
    n_match = n_nomatch = n_skip = 0;
}

void cp_stats_json(char *buf, size_t n)
{
    // hb 여유(256 B) 때문에 배열 하나로: [rx_calls, rx_isr, ev_in_rx, ev_out_rx, multi, ring_full, send_fail,
    //                                     match, nomatch, skip]
    snprintf(buf, n, ",\"cp\":[%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu]",
             (unsigned long)n_rx_calls, (unsigned long)n_rx_isr, (unsigned long)n_ev_in_rx,
             (unsigned long)n_ev_out_rx, (unsigned long)n_multi, (unsigned long)n_ring_full,
             (unsigned long)n_send_fail, (unsigned long)n_match, (unsigned long)n_nomatch, (unsigned long)n_skip);
}
#endif
