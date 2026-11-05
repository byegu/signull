// 이진 고정 형식 (NETFMT BIN, UDP 만) — node_ble NET_UPLINK 데이터그램 ver 2.
// ESP 의존 없음(PC 에서 gcc 로 시험: tests/test_fw_binfmt.py). 디코더: tools/aiglass/net_udp.py.
//
// 1) 버퍼(staging)에는 고정 레코드를 쌓는다 → 같은 버퍼에 JSON 보다 훨씬 많이 담는다.
//    텍스트 줄(hb, hello, ack …): [0x00][len u16][바이트]
//    관측:                       [0x01][t u32][token 8][rssi i8][pdu u8][pflags u8][cid u16][txp i8][uuid_len u8][uuids]
//                                (기본 19 B + UUID 문자열)
// 2) 데이터그램 내용(payload)으로 바꿀 때 사전 부호화:
//    텍스트: 0x00, 길이(varint), 바이트
//    관측:   H = 0x01 | NT<<7 | NP<<6
//            dt = 앞 관측과의 시각 차이(ms, zigzag varint; 데이터그램 첫 관측은 t 전체)
//            NT ? token 8 B (새 번호 부여) : token 번호 u8
//            rssi i8
//            NP ? 속성 묶음 [pdu u8][pflags u8][cid u16?][txp i8?][uuid_len u8 + uuids?] (새 번호) : 속성 번호 u8
//    미리 정한 사전: pdu 번호표(BF_PDU_*), 이름 패턴 P1–P4 → pflags 비트. 토큰·속성 번호표는 데이터그램마다 새로 시작
//    (데이터그램 하나를 잃어도 나머지는 각자 풀린다).
// pflags: b0 cid 있음, b1 txp 있음, b2 uuids 있음, b3–5 이름 패턴 번호(0 = 없음, 1–4 = P1–P4)
#pragma once
#include <stddef.h>
#include <stdint.h>

#define BF_UUID_MAX 200
#define BF_MAX_TOK 128   // 데이터그램당 토큰 번호표 최대
#define BF_MAX_PROF 64   // 데이터그램당 속성 번호표 최대

// pdu 번호 (미리 정한 사전) — net_udp.py PDU_NAMES 와 같은 순서
enum { BF_PDU_ADV_IND, BF_PDU_ADV_DIRECT_IND, BF_PDU_ADV_SCAN_IND, BF_PDU_ADV_NONCONN_IND, BF_PDU_SCAN_RSP,
       BF_PDU_LEGACY_OTHER, BF_PDU_EXT_ADV_CONN, BF_PDU_EXT_ADV_SCAN, BF_PDU_EXT_ADV_NONCONN };

#define BF_PF_CID 0x01
#define BF_PF_TXP 0x02
#define BF_PF_UUID 0x04
#define BF_PF_NPAT_SHIFT 3

typedef struct {
    uint32_t t_ms;
    uint8_t tok[8];
    int8_t rssi;
    uint8_t pdu;
    uint8_t pflags;
    uint16_t cid;
    int8_t txp;
    uint8_t uuid_len;
    const char *uuids;  // uuid_len 바이트 (NUL 필요 없음)
} bf_obs_t;

// staging 버퍼에 레코드 하나를 쓴다. 쓴 바이트 수, 자리가 없으면 0.
size_t bf_stage_obs(uint8_t *dst, size_t cap, const bf_obs_t *o);
size_t bf_stage_text(uint8_t *dst, size_t cap, const char *line, size_t n);

// staged[*off..n) 의 레코드를 payload(out, cap)로 부호화. 다음 레코드가 cap 을 넘으면 멈춘다.
// 반환: payload 길이. *off 는 넣지 못한 첫 레코드 위치로, *nrec 은 넣은 레코드 수.
// *nrec == 0 이면 첫 레코드 하나가 cap 보다 크다(호출자가 건너뜀: bf_skip).
size_t bf_encode(const uint8_t *staged, size_t n, size_t *off, uint8_t *out, size_t cap, uint16_t *nrec);
size_t bf_skip(const uint8_t *staged, size_t n, size_t off);  // 다음 레코드 위치
