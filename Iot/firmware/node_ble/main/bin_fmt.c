// 이진 고정 형식 — 설명은 bin_fmt.h.
#include "bin_fmt.h"

#include <string.h>

#define REC_TEXT 0x00
#define REC_OBS 0x01
#define REC_OBS_D 0x02  // 버퍼(staging) 전용: 상세가 붙은 관측. 데이터그램 내용에는 나오지 않는다

// 상세가 없는 관측을 ver 3 으로 보낼 때 쓰는 상세(주소 종류 7 = 모름, 나머지 0) — NETDETAIL 을 켠 직후 버퍼에 남은 관측용
static const uint8_t NO_DETAIL[6] = {BF_DX_AK_MASK, 0, 0, 0, 0, 0};

size_t bf_stage_obs(uint8_t *dst, size_t cap, const bf_obs_t *o, int detail)
{
    uint8_t nad = o->n_ad > BF_AD_MAX ? BF_AD_MAX : o->n_ad;
    size_t need = 1 + 4 + 8 + 1 + 1 + 1 + 2 + 1 + 1 + o->uuid_len + (detail ? 6u + nad : 0u);
    if (need > cap) return 0;
    uint8_t *p = dst;
    *p++ = detail ? REC_OBS_D : REC_OBS;
    memcpy(p, &o->t_ms, 4); p += 4;
    memcpy(p, o->tok, 8); p += 8;
    *p++ = (uint8_t)o->rssi;
    *p++ = o->pdu;
    *p++ = o->pflags;
    memcpy(p, &o->cid, 2); p += 2;
    *p++ = (uint8_t)o->txp;
    *p++ = o->uuid_len;
    memcpy(p, o->uuids, o->uuid_len); p += o->uuid_len;
    if (!detail) return need;  // 0.5.7 과 같은 19 B + UUID
    *p++ = o->dx;
    *p++ = o->dlen;
    *p++ = (o->dx & BF_DX_FLAGS) ? o->flags : 0;  // 없는 값은 0 으로 → 같은 속성끼리 바이트가 같다
    *p++ = (o->dx & BF_DX_NAME) ? o->name_len : 0;
    *p++ = (o->dx & BF_DX_MFG) ? o->mfg_len : 0;
    *p++ = nad;
    memcpy(p, o->ad, nad);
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
    size_t ul = s[off + 19];
    if (s[off] != REC_OBS_D) return off + 20 + ul <= n ? 20u + ul : 0;
    if (off + 26 + ul > n) return 0;
    size_t l = 26u + ul + s[off + 25 + ul];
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

size_t bf_encode(const uint8_t *s, size_t n, size_t *off, uint8_t *out, size_t cap, uint16_t *nrec, int detail)
{
    static uint8_t toks[BF_MAX_TOK][8];
    static const uint8_t *profs[BF_MAX_PROF];  // staged 안의 속성 시작(pdu 바이트) 위치
    static uint8_t prof_len[BF_MAX_PROF];
    static const uint8_t *dets[BF_MAX_PROF];   // 상세 시작(dx 바이트) 위치 (ver 3 만)
    static uint8_t det_len[BF_MAX_PROF];
    int n_tok = 0, n_prof = 0;
    uint32_t prev_t = 0;
    int have_prev = 0;
    size_t o = 0;
    *nrec = 0;
    uint8_t tmp[16 + 8 + 6 + 1 + BF_UUID_MAX + 8 + 6 + BF_AD_MAX];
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
            const uint8_t *prof = r + 14;           // pdu, pflags, cid(2), txp, uuid_len, uuids, 상세
            uint8_t pflags = prof[1];
            size_t plen = 6u + prof[5];
            // 상세: dx, dlen, flags, name_len, mfg_len, n_ad, ad. ver 2 는 상세를 보지 않는다 → 0.5.7 과 같은 바이트·번호표
            const uint8_t *det = r[0] == REC_OBS_D ? prof + plen : NO_DETAIL;
            size_t dlen = detail ? 6u + det[5] : 0u;
            int ti = -1, pi = -1;
            for (int i = 0; i < n_tok; i++) if (!memcmp(toks[i], tok, 8)) { ti = i; break; }
            for (int i = 0; i < n_prof; i++)
                if (prof_len[i] == plen && !memcmp(profs[i], prof, plen) &&
                    det_len[i] == dlen && !memcmp(dets[i], det, dlen)) { pi = i; break; }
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
                if (detail) {
                    uint8_t dx = det[0];
                    tmp[k++] = dx;
                    tmp[k++] = det[1];
                    if (dx & BF_DX_FLAGS) tmp[k++] = det[2];
                    if (dx & BF_DX_NAME) tmp[k++] = det[3];
                    if (dx & BF_DX_MFG) tmp[k++] = det[4];
                    tmp[k++] = det[5];
                    memcpy(tmp + k, det + 6, det[5]); k += det[5];
                }
            } else {
                tmp[k++] = (uint8_t)pi;
            }
            if (o + k > cap) break;
            memcpy(out + o, tmp, k); o += k;
            if (nt) { memcpy(toks[n_tok], tok, 8); n_tok++; }
            if (np) { profs[n_prof] = prof; prof_len[n_prof] = (uint8_t)plen; dets[n_prof] = det; det_len[n_prof] = (uint8_t)dlen; n_prof++; }
            prev_t = t;
            have_prev = 1;
        }
        *off += rl;
        (*nrec)++;
    }
    return o;
}
