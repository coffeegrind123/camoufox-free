/*
 * dwscan: DirectWrite's black/white glyph scan converter (DWrite.dll
 * 10.0.22621.1 fs_ContourScan path), ported from a Python model of it
 * (render_dw_glyph) and bit-exact with that model on 13626 cases.
 *
 * Plain C99, libc only, no globals: every call is reentrant.
 *
 * Pipeline of dwscan_render, per glyph:
 *   stretch (x * sx, y * sy) -> fsc_RemoveDups per contour -> dw_bounds
 *   (fs_FindBitMapSize) -> scan (fsc_FillGlyph: lines, EvaluateSpline +
 *   fsc_CalcSpline, endpoint topology) -> fill -> dropout control per
 *   scan_flags -> CachedBitmapWriter::Pack emboldening.
 *
 * Memory: dwscan_render_ex takes an optional allocator; NULL (and
 * dwscan_render) uses malloc/free. All scratch memory is released before
 * the call returns. On success out->bits is owned by the caller and is
 * released with dwscan_free(out), which uses the allocator the bitmap was
 * made with (the allocator struct must outlive the bitmap). On failure
 * out is zeroed and owns nothing.
 */
#ifndef DWSCAN_H
#define DWSCAN_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Return codes. Errors 1..5 are the places where the Python
 * model raises; the rest are argument or resource checks of the C port. */
enum {
    DWSCAN_OK = 0,
    DWSCAN_E_ROW_BOUNDS = 1,      /* "row crossing out of bounds" */
    DWSCAN_E_COL_BOUNDS = 2,      /* "column crossing out of bounds" */
    DWSCAN_E_SPLINE_LARGE = 3,    /* fsc_CalcSpline 0x1306 (too large) */
    DWSCAN_E_SPLINE_OVERFLOW = 4, /* fsc_CalcSpline 0x1306 (overflow) */
    DWSCAN_E_RECORD = 5,          /* dropout record type 3 (0x1302) */
    DWSCAN_E_ARG = 10,            /* bad argument (see dwscan_render) */
    DWSCAN_E_NOMEM = 11,          /* allocator returned NULL */
    DWSCAN_E_RANGE = 12,          /* coordinates or bitmap too large */
    DWSCAN_E_SUBPIX = 13          /* smart dropout bisection did not end */
};

/* scan_flags bits (DWrite's scan control flags). */
enum {
    DWSCAN_STUBS_EXCLUDED = 1, /* bit 0: dropout ignores stubs */
    DWSCAN_NO_DROPOUT = 2,     /* bit 1: no dropout control, rows only */
    DWSCAN_SMART = 4           /* bit 2: smart dropout (with bit 1 clear) */
};

typedef struct dwscan_allocator {
    void *(*alloc)(void *ctx, size_t size); /* NULL on failure */
    void (*release)(void *ctx, void *ptr);  /* ptr may be NULL */
    void *ctx;
} dwscan_allocator;

/*
 * Result bitmap, in overscaled sample units (one sample = 1/sx pixel by
 * 1/sy pixel), y up:
 *   columns [x0, x1), rows [y0, y1); x1 already includes the embolden
 *   widening. width = x1 - x0, height = y1 - y0 (both >= 1).
 *   bits: height rows, TOP ROW FIRST: row r holds sample row y = y1 - 1 - r.
 *   Within a row, sample column x = x0 + c is bit (c & 7) (LSB first) of
 *   byte bits[r * stride + (c >> 3)], stride = (width + 7) / 8. Padding
 *   bits are 0. (Same layout as DWrite's own B/W buffer.)
 */
typedef struct dwscan_bitmap {
    int32_t x0, x1, y0, y1;
    int32_t width, height, stride;
    uint8_t *bits;
    const dwscan_allocator *allocator; /* NULL = libc */
} dwscan_bitmap;

/*
 * x, y: the hinted outline in 26.6 pixels, y up (ftout's points); on: bit 0
 * set = on-curve point. contour_ends: index of each contour's last point,
 * each >= -1 (else DWSCAN_E_ARG). Contour k is points
 * [prev_end + 1, end + 1) clipped to n_points, exactly as the Python
 * slice pts[start:end + 1] (empty when end + 1 <= start).
 * sx, sy >= 1: overscale. scan_flags: DWSCAN_* bits (2 = none, 1 = simple
 * with stubs excluded, 5 = smart with stubs excluded). embolden >= 0:
 * subpixels added per on-run by Pack (0 or 1 in DWrite).
 * Coordinates must satisfy |x * sx|, |y * sy| < 2^28; a bitmap larger
 * than 2^15 samples in either direction or 2^28 in all returns
 * DWSCAN_E_RANGE (the Python model has no such limits).
 */
int dwscan_render(const int32_t *x, const int32_t *y, const uint8_t *on, int n_points,
                  const int16_t *contour_ends, int n_contours, int sx, int sy,
                  int scan_flags, int embolden, dwscan_bitmap *out);

int dwscan_render_ex(const int32_t *x, const int32_t *y, const uint8_t *on, int n_points,
                     const int16_t *contour_ends, int n_contours, int sx, int sy,
                     int scan_flags, int embolden, const dwscan_allocator *allocator,
                     dwscan_bitmap *out);

void dwscan_free(dwscan_bitmap *bm);

/* Sample (x, y) in overscaled units, y up; 0 outside the bitmap. */
int dwscan_sample(const dwscan_bitmap *bm, int32_t x, int32_t y);

/*
 * Pixel box covering the bitmap: columns floor(x0 / sx) .. ceil(x1 / sx),
 * rows floor(y0 / sy) .. ceil(y1 / sy), y up. left = floor(x0 / sx),
 * top = ceil(y1 / sy) (y up; DWrite's bitmap top is -top), w and h in pixels.
 */
void dwscan_pixel_box(const dwscan_bitmap *bm, int sx, int sy, int32_t *left, int32_t *top,
                      int32_t *w, int32_t *h);

/*
 * Per-pixel sample counts (0 .. sx * sy) over dwscan_pixel_box, w * h
 * entries, top row first: counts[r * w + c] counts the samples
 * x = left * sx + c * sx + i, y = top * sy - 1 - r * sy - j for
 * 0 <= i < sx, 0 <= j < sy (what e2e.py computes). Returns DWSCAN_OK, or
 * DWSCAN_E_ARG for sx or sy < 1.
 */
int dwscan_coverage(const dwscan_bitmap *bm, int sx, int sy, uint16_t *counts);

#ifdef __cplusplus
}
#endif

#endif
