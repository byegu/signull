// 작은 메모리용 deflate 압축기 — 설명은 defl_fixed.h. PC 검증: tests/test_fw_defl.py (gcc + Python zlib 왕복).
#include "defl_fixed.h"

#include <string.h>

#define HASH_BITS 10
#define HASH_SIZE (1u << HASH_BITS)
#define MAX_CHAIN 16
#define MIN_MATCH 3
#define MAX_MATCH 258

static uint16_t s_head[HASH_SIZE];  // 위치+1 (0 = 없음)
static uint16_t s_prev[DF_MAX_IN];  // 위치+1

typedef struct {
    uint8_t *out;
    size_t cap, n;
    uint32_t bits;
    int nbits;
    int over;
} bw_t;

static void put_bits(bw_t *w, uint32_t v, int nb)  // LSB 먼저
{
    w->bits |= v << w->nbits;
    w->nbits += nb;
    while (w->nbits >= 8) {
        if (w->n >= w->cap) { w->over = 1; w->nbits = 0; w->bits = 0; return; }
        w->out[w->n++] = (uint8_t)w->bits;
        w->bits >>= 8;
        w->nbits -= 8;
    }
}

static void put_code(bw_t *w, uint32_t code, int len)  // 허프만 부호는 MSB 먼저 → 뒤집어서
{
    uint32_t r = 0;
    for (int i = 0; i < len; i++) r |= ((code >> i) & 1u) << (len - 1 - i);
    put_bits(w, r, len);
}

static void put_litlen(bw_t *w, int sym)  // 고정 허프만 리터럴/길이 부호
{
    if (sym < 144) put_code(w, 0x30 + sym, 8);
    else if (sym < 256) put_code(w, 0x190 + (sym - 144), 9);
    else if (sym < 280) put_code(w, sym - 256, 7);
    else put_code(w, 0xC0 + (sym - 280), 8);
}

static const uint16_t LEN_BASE[29] = {3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31,
                                      35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258};
static const uint8_t LEN_EXTRA[29] = {0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0};
static const uint16_t DIST_BASE[30] = {1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129,
                                       193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097,
                                       6145, 8193, 12289, 16385, 24577};
static const uint8_t DIST_EXTRA[30] = {0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13};

static void put_match(bw_t *w, int len, int dist)
{
    int i = 28;
    while (LEN_BASE[i] > len) i--;
    put_litlen(w, 257 + i);
    if (LEN_EXTRA[i]) put_bits(w, (uint32_t)(len - LEN_BASE[i]), LEN_EXTRA[i]);
    int d = 29;
    while (DIST_BASE[d] > dist) d--;
    put_code(w, (uint32_t)d, 5);
    if (DIST_EXTRA[d]) put_bits(w, (uint32_t)(dist - DIST_BASE[d]), DIST_EXTRA[d]);
}

static inline uint32_t hash3(const uint8_t *p)
{
    return ((uint32_t)p[0] * 2654435761u ^ (uint32_t)p[1] * 40503u ^ (uint32_t)p[2]) & (HASH_SIZE - 1);
}

size_t df_compress(const uint8_t *in, size_t n, uint8_t *out, size_t cap)
{
    if (n > DF_MAX_IN) return 0;
    memset(s_head, 0, sizeof s_head);
    bw_t w = {.out = out, .cap = cap};
    put_bits(&w, 1, 1);  // BFINAL
    put_bits(&w, 1, 2);  // BTYPE = 01 (고정 허프만)
    size_t i = 0;
    while (i < n && !w.over) {
        int best_len = 0, best_dist = 0;
        if (i + MIN_MATCH <= n) {
            uint32_t h = hash3(in + i);
            uint16_t cand = s_head[h];
            int chain = MAX_CHAIN;
            size_t max_len = n - i < MAX_MATCH ? n - i : MAX_MATCH;
            while (cand && chain--) {
                size_t j = cand - 1;
                if (in[j] == in[i] && in[j + best_len] == in[i + best_len]) {
                    size_t l = 0;
                    while (l < max_len && in[j + l] == in[i + l]) l++;
                    if ((int)l > best_len) { best_len = (int)l; best_dist = (int)(i - j); if (l == max_len) break; }
                }
                cand = s_prev[j];
            }
            s_prev[i] = s_head[h];
            s_head[h] = (uint16_t)(i + 1);
        }
        if (best_len >= MIN_MATCH) {
            put_match(&w, best_len, best_dist);
            // 건너뛰는 위치도 해시에 넣어 다음 일치를 찾게 한다
            for (size_t k = i + 1; k < i + (size_t)best_len && k + MIN_MATCH <= n; k++) {
                uint32_t h2 = hash3(in + k);
                s_prev[k] = s_head[h2];
                s_head[h2] = (uint16_t)(k + 1);
            }
            i += (size_t)best_len;
        } else {
            put_litlen(&w, in[i]);
            i++;
        }
    }
    put_litlen(&w, 256);  // 블록 끝
    if (w.nbits && !w.over) put_bits(&w, 0, 8 - w.nbits);
    return w.over ? 0 : w.n;
}
