// 이진 고정 형식 (NETFMT BIN, UDP 만) — node_ble NET_UPLINK 데이터그램 ver 2, NETDETAIL ON 이면 ver 3.
// ESP 의존 없음(PC 에서 gcc 로 시험: tests/test_fw_binfmt.py). 디코더: tools/aiglass/net_udp.py.
//
// 1) 버퍼(staging)에는 고정 레코드를 쌓는다 → 같은 버퍼에 JSON 보다 훨씬 많이 담는다.
//    텍스트 줄(hb, hello, ack …): [0x00][len u16][바이트]
//    관측:                       [0x01][t u32][token 8][rssi i8][pdu u8][pflags u8][cid u16][txp i8][uuid_len u8][uuids]
//                                (기본 19 B + UUID 문자열)
//    상세 관측(0.5.8, NETDETAIL ON 일 때만 쌓음): [0x02][위와 같음][dx u8][dlen u8][flags u8][name_len u8][mfg_len u8][n_ad u8][ad n_ad]
//                                (+6 B + AD 유형 수. 0x02 는 버퍼 전용, 데이터그램 내용의 관측 머리는 늘 0x01 계열)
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
//
// 상세 확장 (ver 3, 머리말 flags b3, 0.5.8 NETDETAIL ON — 설계 firmware/README.md "BIN ver 3 상세 확장"):
//   속성 묶음 끝(uuids 뒤)에 [dx u8][dlen u8][flags u8?][name_len u8?][mfg_len u8?][n_ad u8][ad types n_ad] 를 붙인다.
//   dx: b0–2 주소 종류(BF_AK_*), b3 flags 있음, b4 이름 AD(08/09) 있음, b5 제조사 데이터 있음, b6 데이터 잘림/미완, b7 0(예약)
//   dlen: 광고(또는 SCAN_RSP) 데이터 길이. ad types: AD 구조 타입 번호를 나온 순서대로(최대 BF_AD_MAX, 넘으면 앞 것만).
//   이름·제조사 데이터·서비스 데이터의 값 원문은 넣지 않는다(이름은 길이만).
//   ver 2 (NETDETAIL OFF) 데이터그램은 0.5.7 과 바이트 단위로 같다 — 상세가 버퍼에 있어도 부호화 때 빠진다.
//   ver 3 인데 버퍼 레코드에 상세가 없으면(켠 직후) dx 주소 종류 7(모름)·나머지 0 으로 보낸다.
#pragma once
#include <stddef.h>
#include <stdint.h>

#define BF_UUID_MAX 200
#define BF_MAX_TOK 128   // 데이터그램당 토큰 번호표 최대
#define BF_MAX_PROF 64   // 데이터그램당 속성 번호표 최대
#define BF_AD_MAX 16     // 상세: AD 유형 목록 최대 개수

// pdu 번호 (미리 정한 사전) — net_udp.py PDU_NAMES 와 같은 순서
enum { BF_PDU_ADV_IND, BF_PDU_ADV_DIRECT_IND, BF_PDU_ADV_SCAN_IND, BF_PDU_ADV_NONCONN_IND, BF_PDU_SCAN_RSP,
       BF_PDU_LEGACY_OTHER, BF_PDU_EXT_ADV_CONN, BF_PDU_EXT_ADV_SCAN, BF_PDU_EXT_ADV_NONCONN };

#define BF_PF_CID 0x01
#define BF_PF_TXP 0x02
#define BF_PF_UUID 0x04
#define BF_PF_NPAT_SHIFT 3

// 상세 dx 비트
enum { BF_AK_PUBLIC, BF_AK_RANDOM_STATIC, BF_AK_RPA, BF_AK_NRPA, BF_AK_RANDOM_RESERVED };
#define BF_DX_AK_MASK 0x07
#define BF_DX_FLAGS 0x08
#define BF_DX_NAME 0x10
#define BF_DX_MFG 0x20
#define BF_DX_TRUNC 0x40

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
    // 상세 (ver 3 에서만 전송)
    uint8_t dx;
    uint8_t dlen;
    uint8_t flags;
    uint8_t name_len;
    uint8_t mfg_len;
    uint8_t n_ad;
    uint8_t ad[BF_AD_MAX];
} bf_obs_t;

// staging 버퍼에 레코드 하나를 쓴다. 쓴 바이트 수, 자리가 없으면 0.
// detail != 0 이면 상세(dx …ad)까지 쌓는다(0x02 레코드).
size_t bf_stage_obs(uint8_t *dst, size_t cap, const bf_obs_t *o, int detail);
size_t bf_stage_text(uint8_t *dst, size_t cap, const char *line, size_t n);

// staged[*off..n) 의 레코드를 payload(out, cap)로 부호화. 다음 레코드가 cap 을 넘으면 멈춘다.
// 반환: payload 길이. *off 는 넣지 못한 첫 레코드 위치로, *nrec 은 넣은 레코드 수.
// *nrec == 0 이면 첫 레코드 하나가 cap 보다 크다(호출자가 건너뜀: bf_skip).
// detail != 0 이면 속성 묶음에 상세 확장을 붙인다(데이터그램 ver 3 + 머리말 flags b3 로 보내야 한다).
size_t bf_encode(const uint8_t *staged, size_t n, size_t *off, uint8_t *out, size_t cap, uint16_t *nrec, int detail);
size_t bf_skip(const uint8_t *staged, size_t n, size_t off);  // 다음 레코드 위치
