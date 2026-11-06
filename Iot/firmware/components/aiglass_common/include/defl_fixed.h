// 작은 메모리용 deflate 압축기 (RFC 1951, 고정 허프만 블록 1개 + LZ77). node_ble NET_UPLINK 의 UDP 압축(NETZ), node_wifi BLE_UPLINK.
// - ROM 의 tdefl 은 작업 메모리 약 164 KB 가 필요해 Wi-Fi+BLE 를 함께 쓰는 C3 에 맞지 않았다(2026-11-04, 남은 힙 약 35 KB).
// - 출력은 zlib 헤더 없는 raw deflate → 서버는 Python zlib.decompress(data, -15) 로 푼다.
// - 정적 메모리: 해시 머리 1024×2 B + 체인 DF_MAX_IN×2 B. 한 번에 DF_MAX_IN 바이트까지.
#pragma once
#include <stddef.h>
#include <stdint.h>

#define DF_MAX_IN 4096

// in[0..n) 을 압축해 out(cap) 에 쓴다. 성공하면 출력 길이, 출력이 cap 을 넘거나 n > DF_MAX_IN 이면 0.
// 재진입 불가(정적 작업 메모리). 한 작업에서만 부른다.
size_t df_compress(const uint8_t *in, size_t n, uint8_t *out, size_t cap);
