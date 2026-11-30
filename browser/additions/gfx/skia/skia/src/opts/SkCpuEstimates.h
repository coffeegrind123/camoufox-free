/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/*
 * RCPPS and RSQRTPS as another x86 vendor's CPU computes them.
 *
 * The two estimate instructions are specified only to a relative error of
 * 1.5 * 2^-12, and Intel and AMD implement them with different tables: the
 * same input gives different bits on the two vendors, and the same bits on
 * every generation of one vendor (Intel 11th and 12th gen, AMD Zen 4 and
 * Zen 5 agree over all 2^32 inputs). Skia's raster pipeline uses them for
 * blend modes, perspective and matrix inversion, so a canvas a page reads back
 * shows which vendor drew it.
 *
 * A table holds the instruction's output for inputs 1.m (rcp) and for inputs
 * 1.m and 2.m (rsqrt), indexed by the top 12 mantissa bits; the output's
 * mantissa does not depend on the input's exponent. Intel's outputs depend on
 * fewer bits (11 for rcp, 10 for rsqrt) and its table repeats them. With the
 * recorded tables (SkCpuEstimateTables.h) these functions reproduce both
 * vendors' instructions for every input, special values included;
 * browser/tests/cpu-estimates/check.py runs that comparison.
 *
 * Intel's tables are also a formula: each entry is 1/c or 1/sqrt(c) at the
 * midpoint c of its input interval, rounded to the nearest multiple of 2^-13
 * (c = 1 + (j + 1/2) / 2^11 for rcp, c = 2^p (1 + (j + 1/2) / 2^10) for rsqrt).
 * All 2^11 and 2 x 2^10 entries agree. The AMD tables are not of this form.
 * sk_cpu_estimate_intel_rcp_avx2 computes the rcp entry instead of reading it.
 *
 * Plain C, so the check compiles exactly this code.
 */

#ifndef SkCpuEstimates_DEFINED
#define SkCpuEstimates_DEFINED

#include <stdint.h>

#define SK_CPU_ESTIMATE_BITS 12
#define SK_CPU_ESTIMATE_ENTRIES (1 << SK_CPU_ESTIMATE_BITS)
/* rcp[4096], rsqrt of 1.m[4096], rsqrt of 2.m[4096] */
#define SK_CPU_ESTIMATE_TABLE_SIZE (3 * SK_CPU_ESTIMATE_ENTRIES)

enum {
  SK_CPU_VENDOR_HOST = 0,
  SK_CPU_VENDOR_INTEL = 1,
  SK_CPU_VENDOR_AMD = 2,
  SK_CPU_IDENTITY_ARM64 = 3,
};

/* How the raster pipeline reads a table: sk_cpu_estimate_lookup_avx2. */
enum {
  SK_CPU_ESTIMATE_GATHER = 0,
  SK_CPU_ESTIMATE_EXTRACT = 1,
  SK_CPU_ESTIMATE_INTEL = 2, /* rcp computed, rsqrt by extraction */
};

static inline uint32_t sk_cpu_estimate_rcp(const uint32_t* table, uint32_t b) {
  uint32_t s = b & 0x80000000u, e = (b >> 23) & 0xff;
  if (e == 0xff) {
    return (b & 0x7fffff) ? (b | 0x400000u) : s; /* NaN is quieted, 1/inf is 0 */
  }
  if (e == 0) {
    return s | 0x7f800000u; /* zero and denormals give infinity */
  }
  uint32_t t = table[(b & 0x7fffff) >> (23 - SK_CPU_ESTIMATE_BITS)];
  int oe = (int)((t >> 23) & 0xff) + 127 - (int)e;
  if (oe <= 0) {
    return s; /* a result below the normal range is flushed to 0 */
  }
  return s | ((uint32_t)oe << 23) | (t & 0x7fffff);
}

static inline uint32_t sk_cpu_estimate_rsqrt(const uint32_t* table, uint32_t b) {
  uint32_t s = b & 0x80000000u, e = (b >> 23) & 0xff;
  if (e == 0xff) {
    return (b & 0x7fffff) ? (b | 0x400000u) : (s ? 0xffc00000u : 0);
  }
  if (e == 0) {
    return s | 0x7f800000u;
  }
  if (s) {
    return 0xffc00000u; /* a negative input gives the default NaN */
  }
  int p = ((int)e - 127) & 1;
  uint32_t t = table[(1 + p) * SK_CPU_ESTIMATE_ENTRIES +
                     ((b & 0x7fffff) >> (23 - SK_CPU_ESTIMATE_BITS))];
  int oe = (int)((t >> 23) & 0xff) - (((int)e - 127 - p) / 2);
  return ((uint32_t)oe << 23) | (t & 0x7fffff);
}

/*
 * The same two functions on whole vectors, for the raster pipeline's SSE and
 * HSW tiers. Every input gives the scalar functions' bits; estimates.c
 * `vcheck` compares them over all 2^32 inputs.
 *
 * The _full forms take every input: one table load per lane and the special
 * cases as selects, applied in the reverse order of the scalar code's branches
 * so the earliest branch wins. Out-of-range lanes (NaN, infinity, zero,
 * denormals) still index the table with their own mantissa, always in range.
 *
 * The inline forms are what the pipeline calls. They cost what one table load
 * per lane must, and little more: a blend calls rcp three times per pixel, and
 * PR #40's timing guard measured the _full forms drawing color-dodge, color-burn
 * and the non-separable modes 1.8-2.9x slower than the native instruction.
 * Every recorded output is 2^-1 * 1.m (rcp) or 2^-1 * 1.m and 2^0 * 1.m
 * (rsqrt), so the result's exponent is an integer add on the table word:
 *
 *   rcp:   2^-e        x  2^-1 * 1.t  =  (t - (e << 23)) + (127 << 23)
 *   rsqrt: 2^-(e-p)/2  x  2^k  * 1.t  =  t - ((e - 127 - p) << 22)
 *
 * with e the input's unbiased-by-127 exponent field and p its parity bit. Zeros
 * and denormals (exponent field 0) are a select; the inputs whose result needs
 * the special rules (rcp: exponent field 253 and up, so infinity, NaN and the
 * results that flush to zero; rsqrt: infinity, NaN and every negative input)
 * go to the _full form for the whole vector. Canvas content never makes them;
 * a lane of 0 (rcp of sa - s where s == sa, clip_color's l - mn) does.
 */
#if defined(__GNUC__) || defined(__clang__)
#define SK_CPU_ESTIMATE_COLD static __attribute__((noinline, cold, unused))
#define SK_CPU_ESTIMATE_LIKELY(x) __builtin_expect(!!(x), 1)
#else
#define SK_CPU_ESTIMATE_COLD static __declspec(noinline)
#define SK_CPU_ESTIMATE_LIKELY(x) (x)
#endif
#if defined(__SSE2__)
#include <emmintrin.h>

static inline __m128i sk_cpu_estimate_select_sse2(__m128i mask, __m128i a, __m128i b) {
  return _mm_or_si128(_mm_and_si128(mask, a), _mm_andnot_si128(mask, b));
}

static inline __m128i sk_cpu_estimate_lookup_sse2(const uint32_t* table, __m128i idx) {
  uint32_t i[4];
  _mm_storeu_si128((__m128i*)(void*)i, idx);
  return _mm_setr_epi32((int)table[i[0]], (int)table[i[1]], (int)table[i[2]], (int)table[i[3]]);
}

SK_CPU_ESTIMATE_COLD __m128i sk_cpu_estimate_rcp_sse2_full(const uint32_t* table, __m128i b) {
  const __m128i sign = _mm_set1_epi32((int)0x80000000u), mant = _mm_set1_epi32(0x7fffff),
                byte = _mm_set1_epi32(0xff);
  __m128i s = _mm_and_si128(b, sign), e = _mm_and_si128(_mm_srli_epi32(b, 23), byte),
          m = _mm_and_si128(b, mant);
  __m128i t = sk_cpu_estimate_lookup_sse2(table, _mm_srli_epi32(m, 23 - SK_CPU_ESTIMATE_BITS));
  __m128i oe = _mm_sub_epi32(_mm_add_epi32(_mm_and_si128(_mm_srli_epi32(t, 23), byte),
                                           _mm_set1_epi32(127)),
                             e);
  __m128i r = _mm_or_si128(_mm_or_si128(s, _mm_slli_epi32(oe, 23)), _mm_and_si128(t, mant));
  r = sk_cpu_estimate_select_sse2(_mm_cmpgt_epi32(oe, _mm_setzero_si128()), r, s);
  r = sk_cpu_estimate_select_sse2(_mm_cmpeq_epi32(e, _mm_setzero_si128()),
                                  _mm_or_si128(s, _mm_set1_epi32(0x7f800000)), r);
  __m128i special = sk_cpu_estimate_select_sse2(_mm_cmpeq_epi32(m, _mm_setzero_si128()), s,
                                                _mm_or_si128(b, _mm_set1_epi32(0x400000)));
  return sk_cpu_estimate_select_sse2(_mm_cmpeq_epi32(e, byte), special, r);
}

SK_CPU_ESTIMATE_COLD __m128i sk_cpu_estimate_rsqrt_sse2_full(const uint32_t* table, __m128i b) {
  const __m128i sign = _mm_set1_epi32((int)0x80000000u), mant = _mm_set1_epi32(0x7fffff),
                byte = _mm_set1_epi32(0xff), one = _mm_set1_epi32(1),
                dnan = _mm_set1_epi32((int)0xffc00000u), zero = _mm_setzero_si128();
  __m128i s = _mm_and_si128(b, sign), e = _mm_and_si128(_mm_srli_epi32(b, 23), byte),
          m = _mm_and_si128(b, mant);
  __m128i eu = _mm_sub_epi32(e, _mm_set1_epi32(127));
  __m128i p = _mm_and_si128(eu, one);
  __m128i idx = _mm_add_epi32(_mm_slli_epi32(_mm_add_epi32(p, one), SK_CPU_ESTIMATE_BITS),
                              _mm_srli_epi32(m, 23 - SK_CPU_ESTIMATE_BITS));
  __m128i t = sk_cpu_estimate_lookup_sse2(table, idx);
  /* (e - 127 - p) is even, so the arithmetic shift is the scalar's exact / 2. */
  __m128i oe = _mm_sub_epi32(_mm_and_si128(_mm_srli_epi32(t, 23), byte),
                             _mm_srai_epi32(_mm_sub_epi32(eu, p), 1));
  __m128i r = _mm_or_si128(_mm_slli_epi32(oe, 23), _mm_and_si128(t, mant));
  r = sk_cpu_estimate_select_sse2(_mm_cmpeq_epi32(s, zero), r, dnan);
  r = sk_cpu_estimate_select_sse2(_mm_cmpeq_epi32(e, zero),
                                  _mm_or_si128(s, _mm_set1_epi32(0x7f800000)), r);
  __m128i inf = sk_cpu_estimate_select_sse2(_mm_cmpeq_epi32(s, zero), zero, dnan);
  __m128i special = sk_cpu_estimate_select_sse2(_mm_cmpeq_epi32(m, zero), inf,
                                                _mm_or_si128(b, _mm_set1_epi32(0x400000)));
  return sk_cpu_estimate_select_sse2(_mm_cmpeq_epi32(e, byte), special, r);
}
static inline __m128i sk_cpu_estimate_rcp_sse2(const uint32_t* table, __m128i b) {
  const __m128i expo = _mm_set1_epi32(0x7f800000);
  __m128i x = _mm_and_si128(b, expo);
  if (SK_CPU_ESTIMATE_LIKELY(!_mm_movemask_epi8(_mm_cmpgt_epi32(x, _mm_set1_epi32(252 << 23))))) {
    __m128i t = sk_cpu_estimate_lookup_sse2(
        table, _mm_and_si128(_mm_srli_epi32(b, 23 - SK_CPU_ESTIMATE_BITS),
                             _mm_set1_epi32(SK_CPU_ESTIMATE_ENTRIES - 1)));
    __m128i r = _mm_add_epi32(_mm_sub_epi32(t, x), _mm_set1_epi32(127 << 23));
    r = sk_cpu_estimate_select_sse2(_mm_cmpeq_epi32(x, _mm_setzero_si128()), expo, r);
    return _mm_or_si128(r, _mm_andnot_si128(_mm_set1_epi32(0x7fffffff), b));
  }
  return sk_cpu_estimate_rcp_sse2_full(table, b);
}

static inline __m128i sk_cpu_estimate_rsqrt_sse2(const uint32_t* table, __m128i b) {
  const __m128i expo = _mm_set1_epi32(0x7f800000), bias = _mm_set1_epi32((int)0x80000000u);
  /* b >= 0x7f800000 unsigned: infinity, NaN, or negative. */
  if (SK_CPU_ESTIMATE_LIKELY(!_mm_movemask_epi8(
          _mm_cmpgt_epi32(_mm_xor_si128(b, bias), _mm_set1_epi32((int)(0x7f7fffffu ^ 0x80000000u)))))) {
    const __m128i half = _mm_set1_epi32(SK_CPU_ESTIMATE_ENTRIES);
    /* (exponent parity, top mantissa bits) -> the 1.m or 2.m half */
    __m128i idx = _mm_add_epi32(
        _mm_xor_si128(_mm_and_si128(_mm_srli_epi32(b, 23 - SK_CPU_ESTIMATE_BITS),
                                    _mm_set1_epi32(2 * SK_CPU_ESTIMATE_ENTRIES - 1)),
                      half),
        half);
    __m128i x = _mm_and_si128(b, expo), y = _mm_srli_epi32(x, 1);
    __m128i t = sk_cpu_estimate_lookup_sse2(table, idx);
    __m128i r = _mm_add_epi32(_mm_sub_epi32(_mm_sub_epi32(t, y), _mm_and_si128(y, _mm_set1_epi32(1 << 22))),
                              _mm_set1_epi32(128 << 22));
    return sk_cpu_estimate_select_sse2(_mm_cmpeq_epi32(x, _mm_setzero_si128()), expo, r);
  }
  return sk_cpu_estimate_rsqrt_sse2_full(table, b);
}
#endif

#if defined(__AVX2__)
#include <immintrin.h>

SK_CPU_ESTIMATE_COLD __m256i sk_cpu_estimate_rcp_avx2_full(const uint32_t* table, __m256i b) {
  const __m256i mant = _mm256_set1_epi32(0x7fffff), byte = _mm256_set1_epi32(0xff),
                zero = _mm256_setzero_si256();
  __m256i s = _mm256_and_si256(b, _mm256_set1_epi32((int)0x80000000u)),
          e = _mm256_and_si256(_mm256_srli_epi32(b, 23), byte), m = _mm256_and_si256(b, mant);
  __m256i t = _mm256_i32gather_epi32((const int*)table,
                                     _mm256_srli_epi32(m, 23 - SK_CPU_ESTIMATE_BITS), 4);
  __m256i oe = _mm256_sub_epi32(_mm256_add_epi32(_mm256_and_si256(_mm256_srli_epi32(t, 23), byte),
                                                 _mm256_set1_epi32(127)),
                                e);
  __m256i r = _mm256_or_si256(_mm256_or_si256(s, _mm256_slli_epi32(oe, 23)),
                              _mm256_and_si256(t, mant));
  r = _mm256_blendv_epi8(s, r, _mm256_cmpgt_epi32(oe, zero));
  r = _mm256_blendv_epi8(r, _mm256_or_si256(s, _mm256_set1_epi32(0x7f800000)),
                         _mm256_cmpeq_epi32(e, zero));
  __m256i special = _mm256_blendv_epi8(_mm256_or_si256(b, _mm256_set1_epi32(0x400000)), s,
                                       _mm256_cmpeq_epi32(m, zero));
  return _mm256_blendv_epi8(r, special, _mm256_cmpeq_epi32(e, byte));
}

SK_CPU_ESTIMATE_COLD __m256i sk_cpu_estimate_rsqrt_avx2_full(const uint32_t* table, __m256i b) {
  const __m256i mant = _mm256_set1_epi32(0x7fffff), byte = _mm256_set1_epi32(0xff),
                one = _mm256_set1_epi32(1), dnan = _mm256_set1_epi32((int)0xffc00000u),
                zero = _mm256_setzero_si256();
  __m256i s = _mm256_and_si256(b, _mm256_set1_epi32((int)0x80000000u)),
          e = _mm256_and_si256(_mm256_srli_epi32(b, 23), byte), m = _mm256_and_si256(b, mant);
  __m256i eu = _mm256_sub_epi32(e, _mm256_set1_epi32(127));
  __m256i p = _mm256_and_si256(eu, one);
  __m256i idx = _mm256_add_epi32(_mm256_slli_epi32(_mm256_add_epi32(p, one), SK_CPU_ESTIMATE_BITS),
                                 _mm256_srli_epi32(m, 23 - SK_CPU_ESTIMATE_BITS));
  __m256i t = _mm256_i32gather_epi32((const int*)table, idx, 4);
  __m256i oe = _mm256_sub_epi32(_mm256_and_si256(_mm256_srli_epi32(t, 23), byte),
                                _mm256_srai_epi32(_mm256_sub_epi32(eu, p), 1));
  __m256i r = _mm256_or_si256(_mm256_slli_epi32(oe, 23), _mm256_and_si256(t, mant));
  __m256i positive = _mm256_cmpeq_epi32(s, zero);
  r = _mm256_blendv_epi8(dnan, r, positive);
  r = _mm256_blendv_epi8(r, _mm256_or_si256(s, _mm256_set1_epi32(0x7f800000)),
                         _mm256_cmpeq_epi32(e, zero));
  __m256i inf = _mm256_blendv_epi8(dnan, zero, positive);
  __m256i special = _mm256_blendv_epi8(_mm256_or_si256(b, _mm256_set1_epi32(0x400000)), inf,
                                       _mm256_cmpeq_epi32(m, zero));
  return _mm256_blendv_epi8(r, special, _mm256_cmpeq_epi32(e, byte));
}

/* Intel's rcp table word for each lane's top 11 mantissa bits j: 1/c with
 * c = 1 + (j + 1/2) / 2^11, rounded to the nearest multiple of 2^-13. The
 * float division rounds once to 24 bits first, and for two entries
 * (j = 1984, 2047) that lands exactly on a 2^-14 tie that 1/c itself is never
 * on (1/c = 2^12 / odd); the FMA residual 1 - c q says which side 1/c is,
 * and taking 1 from q when q is above it rounds those ties the right way. */
#if defined(__FMA__)
static inline __m256i sk_cpu_estimate_intel_rcp_avx2(__m256i b) {
  const __m256 one = _mm256_set1_ps(1.0f);
  __m256 c = _mm256_castsi256_ps(_mm256_or_si256(_mm256_and_si256(b, _mm256_set1_epi32(0x7ff000)),
                                                 _mm256_set1_epi32(0x3f800800)));
  __m256 q = _mm256_div_ps(one, c);
  __m256i below = _mm256_srai_epi32(_mm256_castps_si256(_mm256_fnmadd_ps(c, q, one)), 31);
  __m256i r = _mm256_add_epi32(_mm256_add_epi32(_mm256_castps_si256(q), below),
                               _mm256_set1_epi32(0x400));
  return _mm256_and_si256(r, _mm256_set1_epi32((int)0xfffff800u));
}
#endif

/* How the pipeline reads a table (sk_cpu_estimates_read()). One gather, or the
 * eight indices extracted and loaded one by one: the loads cost about 17% less
 * than the gather in a blend stage on AMD (EPYC 7763, 9V74, 9V45) and about 15%
 * more on Intel (Xeon 6975P-C), so an AMD host takes the loads. An AMD host
 * emulates Intel, whose rcp entry is computed instead (SK_CPU_ESTIMATE_INTEL):
 * on an EPYC 9V74 the loads drew color-dodge 3.2x the native RCPPS. */
static inline __m256i sk_cpu_estimate_lookup_avx2(const uint32_t* table, __m256i idx, int extract) {
  if (!extract) {
    return _mm256_i32gather_epi32((const int*)table, idx, 4);
  }
  __m128i lo = _mm256_castsi256_si128(idx), hi = _mm256_extracti128_si256(idx, 1);
  uint64_t a = (uint64_t)_mm_cvtsi128_si64(lo), c = (uint64_t)_mm_extract_epi64(lo, 1),
           d = (uint64_t)_mm_cvtsi128_si64(hi), e = (uint64_t)_mm_extract_epi64(hi, 1);
  __m128i l = _mm_cvtsi32_si128((int)table[(uint32_t)a]);
  l = _mm_insert_epi32(l, (int)table[a >> 32], 1);
  l = _mm_insert_epi32(l, (int)table[(uint32_t)c], 2);
  l = _mm_insert_epi32(l, (int)table[c >> 32], 3);
  __m128i h = _mm_cvtsi32_si128((int)table[(uint32_t)d]);
  h = _mm_insert_epi32(h, (int)table[d >> 32], 1);
  h = _mm_insert_epi32(h, (int)table[(uint32_t)e], 2);
  h = _mm_insert_epi32(h, (int)table[e >> 32], 3);
  return _mm256_inserti128_si256(_mm256_castsi128_si256(l), h, 1);
}
static inline __m256i sk_cpu_estimate_rcp_avx2_by(const uint32_t* table, __m256i b, int how) {
  const __m256i expo = _mm256_set1_epi32(0x7f800000);
  __m256i x = _mm256_and_si256(b, expo);
  if (SK_CPU_ESTIMATE_LIKELY(_mm256_testz_si256(_mm256_cmpgt_epi32(x, _mm256_set1_epi32(252 << 23)),
                                                _mm256_cmpgt_epi32(x, _mm256_set1_epi32(252 << 23))))) {
#if defined(__FMA__)
    __m256i t = how == SK_CPU_ESTIMATE_INTEL
                    ? sk_cpu_estimate_intel_rcp_avx2(b)
                    : sk_cpu_estimate_lookup_avx2(
                          table,
                          _mm256_and_si256(_mm256_srli_epi32(b, 23 - SK_CPU_ESTIMATE_BITS),
                                           _mm256_set1_epi32(SK_CPU_ESTIMATE_ENTRIES - 1)),
                          how != SK_CPU_ESTIMATE_GATHER);
#else
    __m256i t = sk_cpu_estimate_lookup_avx2(
        table,
        _mm256_and_si256(_mm256_srli_epi32(b, 23 - SK_CPU_ESTIMATE_BITS),
                         _mm256_set1_epi32(SK_CPU_ESTIMATE_ENTRIES - 1)),
        how != SK_CPU_ESTIMATE_GATHER);
#endif
    __m256i r = _mm256_add_epi32(_mm256_sub_epi32(t, x), _mm256_set1_epi32(127 << 23));
    r = _mm256_blendv_epi8(r, expo, _mm256_cmpeq_epi32(x, _mm256_setzero_si256()));
    return _mm256_or_si256(r, _mm256_andnot_si256(_mm256_set1_epi32(0x7fffffff), b));
  }
  return sk_cpu_estimate_rcp_avx2_full(table, b);
}
static inline __m256i sk_cpu_estimate_rcp_avx2(const uint32_t* table, __m256i b) {
  return sk_cpu_estimate_rcp_avx2_by(table, b, 0);
}
static inline __m256i sk_cpu_estimate_rcp_avx2_extract(const uint32_t* table, __m256i b) {
  return sk_cpu_estimate_rcp_avx2_by(table, b, SK_CPU_ESTIMATE_EXTRACT);
}
#if defined(__FMA__)
/* Intel's rcp only: the table is used for the special inputs alone. */
static inline __m256i sk_cpu_estimate_rcp_avx2_intel(const uint32_t* table, __m256i b) {
  return sk_cpu_estimate_rcp_avx2_by(table, b, SK_CPU_ESTIMATE_INTEL);
}
#endif

static inline __m256i sk_cpu_estimate_rsqrt_avx2_by(const uint32_t* table, __m256i b, int how) {
  const __m256i expo = _mm256_set1_epi32(0x7f800000), bias = _mm256_set1_epi32((int)0x80000000u);
  /* b >= 0x7f800000 unsigned: infinity, NaN, or negative. */
  __m256i bad = _mm256_cmpgt_epi32(_mm256_xor_si256(b, bias),
                                   _mm256_set1_epi32((int)(0x7f7fffffu ^ 0x80000000u)));
  if (SK_CPU_ESTIMATE_LIKELY(_mm256_testz_si256(bad, bad))) {
    const __m256i half = _mm256_set1_epi32(SK_CPU_ESTIMATE_ENTRIES);
    /* (exponent parity, top mantissa bits) -> the 1.m or 2.m half */
    __m256i idx = _mm256_add_epi32(
        _mm256_xor_si256(_mm256_and_si256(_mm256_srli_epi32(b, 23 - SK_CPU_ESTIMATE_BITS),
                                          _mm256_set1_epi32(2 * SK_CPU_ESTIMATE_ENTRIES - 1)),
                         half),
        half);
    __m256i x = _mm256_and_si256(b, expo), y = _mm256_srli_epi32(x, 1);
    __m256i t = sk_cpu_estimate_lookup_avx2(table, idx, how != SK_CPU_ESTIMATE_GATHER);
    __m256i r = _mm256_add_epi32(
        _mm256_sub_epi32(_mm256_sub_epi32(t, y), _mm256_and_si256(y, _mm256_set1_epi32(1 << 22))),
        _mm256_set1_epi32(128 << 22));
    return _mm256_blendv_epi8(r, expo, _mm256_cmpeq_epi32(x, _mm256_setzero_si256()));
  }
  return sk_cpu_estimate_rsqrt_avx2_full(table, b);
}
static inline __m256i sk_cpu_estimate_rsqrt_avx2(const uint32_t* table, __m256i b) {
  return sk_cpu_estimate_rsqrt_avx2_by(table, b, 0);
}
static inline __m256i sk_cpu_estimate_rsqrt_avx2_extract(const uint32_t* table, __m256i b) {
  return sk_cpu_estimate_rsqrt_avx2_by(table, b, SK_CPU_ESTIMATE_EXTRACT);
}
#endif

#ifdef __cplusplus
/* The recorded table of the vendor general.cpu_identity names, or
 * nullptr when the native instruction already gives that vendor's bits: the
 * pref is 0, or names the CPU this runs on (SkCpuEstimates_mozilla.cpp). */
const uint32_t* sk_cpu_estimates();

/* The same, resolved once when SkOpts initialises (the moment the opts tiers
 * are chosen too), for the raster pipeline: an inline load instead of a call.
 * The call made every rcp and rsqrt stage spill its vector registers, which
 * slowed estimate blends even on the native path (identity 0, or the host's
 * own vendor), a cost a page can time. Opus keeps sk_cpu_estimates(). */
extern const uint32_t* gSkCpuEstimatesForPipeline;
void sk_cpu_estimates_init_pipeline();
static inline const uint32_t* sk_cpu_estimates_cached() { return gSkCpuEstimatesForPipeline; }

/* How the pipeline reads that table, SK_CPU_ESTIMATE_GATHER, _EXTRACT or _INTEL
 * (sk_cpu_estimate_lookup_avx2), resolved with the table. */
extern int gSkCpuEstimatesRead;
static inline int sk_cpu_estimates_read() { return gSkCpuEstimatesRead; }

/* Whether general.cpu_identity names an ARM64 machine on this x86-64 one:
 * the opts tiers then switch to Skia's AArch64 code, built against
 * SkNeonEmu.h (the _neonemu.cpp files). */
bool sk_cpu_emulates_arm64();

/* Whether general.cpu_identity names an x86-64 machine on this aarch64 one:
 * the opts tiers then switch to Skia's x86 code, built against simde
 * (the _x86emu.cpp files). */
bool sk_cpu_emulates_x86();
#endif

#endif
