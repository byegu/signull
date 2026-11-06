// 이진 고정 형식 — 설명은 bin_fmt.h.
#include "bin_fmt.h"

#include <string.h>

#define REC_TEXT 0x00
#define REC_OBS 0x01

size_t bf_stage_obs(uint8_t *dst, size_t cap, const bf_obs_t *o)
{
    size_t need = 1 + 4 + 8 + 1 + 1 + 1 + 2 + 1 + 1 + o->uuid_len;
    if (need > cap) return 0;
    uint8_t *p = dst;
    *p++ = REC_OBS;
    memcpy(p, &o->t_ms, 4); p += 4;
    memcpy(p, o->tok, 8); p += 8;
    *p++ = (uint8_t)o->rssi;
    *p++ = o->pdu;
    *p++ = o->pflags;
    memcpy(p, &o->cid, 2); p += 2;
    *p++ = (uint8_t)o->txp;
    *p++ = o->uuid_len;
    memcpy(p, o->uuids, o->uuid_len);
    return need;
}

size_t bf_stage_text(uint8_t *dst, size_t cap, const char *line, size_t n)
{
    if (n > 0xFFFF || 3 + n > cap) return 0;
    dst[0] = REC_TEXT;
    uint16_t l = (uint16_t)n;
    memcpy(dst + 1, &l, 2);
    memcpy(dst + 3, line, n);
    return 3 + n;
}

static size_t rec_len(const uint8_t *s, size_t n, size_t off)
{
    if (off >= n) return 0;
    if (s[off] == REC_TEXT) {
        if (off + 3 > n) return 0;
        uint16_t l;
        memcpy(&l, s + off + 1, 2);
        return off + 3 + l <= n ? 3u + l : 0;
    }
    if (off + 20 > n) return 0;
    size_t l = 20u + s[off + 19];
    return off + l <= n ? l : 0;
}

size_t bf_skip(const uint8_t *staged, size_t n, size_t off)
{
    size_t l = rec_len(staged, n, off);
    return l ? off + l : n;
}

static size_t put_varint(uint8_t *p, uint32_t v)
{
    size_t i = 0;
    while (v >= 0x80) { p[i++] = (uint8_t)(v | 0x80); v >>= 7; }
    p[i++] = (uint8_t)v;
    return i;
}

size_t bf_encode(const uint8_t *s, size_t n, size_t *off, uint8_t *out, size_t cap, uint16_t *nrec)
{
    static uint8_t toks[BF_MAX_TOK][8];
    static const uint8_t *profs[BF_MAX_PROF];  // staged 안의 속성 시작(pdu 바이트) 위치
    static uint8_t prof_len[BF_MAX_PROF];
    int n_tok = 0, n_prof = 0;
    uint32_t prev_t = 0;
    int have_prev = 0;
    size_t o = 0;
    *nrec = 0;
    uint8_t tmp[16 + 8 + 6 + 1 + BF_UUID_MAX + 8];
    while (*off < n) {
        size_t rl = rec_len(s, n, *off);
        if (!rl) { *off = n; break; }  // 잘못된 staging: 나머지 버림
        const uint8_t *r = s + *off;
        size_t k = 0;
        if (r[0] == REC_TEXT) {
            uint16_t l;
            memcpy(&l, r + 1, 2);
            uint8_t hdr[4];
            size_t hn = 0;
            hdr[hn++] = REC_TEXT;
            hn += put_varint(hdr + hn, l);
            if (o + hn + l > cap) break;
            memcpy(out + o, hdr, hn); o += hn;
            memcpy(out + o, r + 3, l); o += l;
        } else {
            uint32_t t;
            memcpy(&t, r + 1, 4);
            const uint8_t *tok = r + 5;
            int8_t rssi = (int8_t)r[13];
            const uint8_t *prof = r + 14;           // pdu, pflags, cid(2), txp, uuid_len, uuids
            uint8_t pflags = prof[1];
            size_t plen = 6u + prof[5];
            int ti = -1, pi = -1;
            for (int i = 0; i < n_tok; i++) if (!memcmp(toks[i], tok, 8)) { ti = i; break; }
            for (int i = 0; i < n_prof; i++)
                if (prof_len[i] == plen && !memcmp(profs[i], prof, plen)) { pi = i; break; }
            int nt = ti < 0, np = pi < 0;
            if ((nt && n_tok >= BF_MAX_TOK) || (np && n_prof >= BF_MAX_PROF)) break;  // 번호표 가득 → 다음 데이터그램
            tmp[k++] = (uint8_t)(REC_OBS | (nt << 7) | (np << 6));
            int32_t dt = have_prev ? (int32_t)(t - prev_t) : (int32_t)t;
            uint32_t zz = have_prev ? ((uint32_t)dt << 1) ^ (uint32_t)(dt >> 31) : t;  // 첫 관측은 t 그대로
            k += put_varint(tmp + k, zz);
            if (nt) { memcpy(tmp + k, tok, 8); k += 8; } else tmp[k++] = (uint8_t)ti;
            tmp[k++] = (uint8_t)rssi;
            if (np) {
                tmp[k++] = prof[0];
                tmp[k++] = pflags;
                if (pflags & BF_PF_CID) { memcpy(tmp + k, prof + 2, 2); k += 2; }
                if (pflags & BF_PF_TXP) tmp[k++] = prof[4];
                if (pflags & BF_PF_UUID) { tmp[k++] = prof[5]; memcpy(tmp + k, prof + 6, prof[5]); k += prof[5]; }
            } else {
                tmp[k++] = (uint8_t)pi;
            }
            if (o + k > cap) break;
            memcpy(out + o, tmp, k); o += k;
            if (nt) { memcpy(toks[n_tok], tok, 8); n_tok++; }
            if (np) { profs[n_prof] = prof; prof_len[n_prof] = (uint8_t)plen; n_prof++; }
            prev_t = t;
            have_prev = 1;
        }
        *off += rl;
        (*nrec)++;
    }
    return o;
}
