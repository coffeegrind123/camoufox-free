/*
 * dwscan.c: C port of a Python model of DirectWrite's B/W scan converter
 * (render_dw_glyph), itself read from DWrite.dll and checked against
 * DirectWrite's own bitmaps. The model is the specification; every integer
 * step here reproduces its semantics:
 *
 *   - Python ints are unbounded. All coordinate arithmetic is int64_t,
 *     which holds every intermediate for inputs within the documented range.
 *   - Python's `>>` floors on negatives: asr() does that portably (C leaves
 *     right shifts of negative values implementation-defined).
 *   - Python's `<<` on negatives: shl() multiplies (a left shift of a
 *     negative signed value is undefined in C).
 *   - the model's _i32 (int32 wraparound): w32().
 *   - the model's _cdiv truncates toward zero: C99 `/` does the same.
 *   - `& ~0x3f` on negative values: int64_t is two's complement by the
 *     standard, so the bitwise AND matches Python's infinite two's complement.
 *   - _compdiv returns 0x80000000 unwrapped when its divisor is 0; it is
 *     kept as int64_t so later sums match.
 *   - sorted() is stable: crossings are bucketed by list in insertion order
 *     and insertion-sorted per list (stable).
 */
#include "dwscan.h"

#include <stdlib.h>
#include <string.h>

#define UNSET 0x7fffffffLL
#define COORD_LIMIT ((int64_t)1 << 28)
#define DIM_LIMIT ((int64_t)1 << 15)
#define AREA_LIMIT ((int64_t)1 << 28)
#define SPLINE_LEAF 0xc81            /* EvaluateSpline: leaf when both spans < this */
#define SPLINE_OVERFLOW 0x22ffffffLL /* fsc_CalcSpline overflow guard */
#define SUBPIX_MAX_STEPS (1L << 24)

enum { REC_LINE = 0, REC_SPLINE = 1, REC_ENDPOINT = 2 };

/* PowerOf2 table (DWrite DAT_1801d9310) and precision shifts (DAT_1801db0f0). */
static const int POW_TAB[16] = {0, 1, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4};
static const int SHIFT_TAB[38] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
                                  0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 2, 2, 2, 3, 3};

/* ------------------------------------------------------------------------ */
/* integer helpers                                                           */

static int64_t asr(int64_t v, int s)
{
    if (v >= 0) {
        return v >> s;
    }
    return -1 - ((-1 - v) >> s);
}

static int64_t shl(int64_t v, int s)
{
    return v * ((int64_t)1 << s);
}

static int64_t w32(int64_t v)
{
    uint32_t u = (uint32_t)(uint64_t)v;
    if (u & 0x80000000u) {
        return (int64_t)u - ((int64_t)1 << 32);
    }
    return (int64_t)u;
}

static int64_t iabs(int64_t v)
{
    return v < 0 ? -v : v;
}

/* CompDiv(int d, int64 n): n / d rounded to nearest, C truncation. */
static int64_t compdiv(int64_t d, int64_t n)
{
    int64_t h = d / 2;
    int64_t adj = ((d < 0) == (n < 0)) ? h : -h;

    if (d == 0) {
        return UNSET + ((n + adj < 0) ? 1 : 0);
    }
    return w32((n + adj) / d);
}

/* Table-driven PowerOf2 of |v|; -1 where Python would index past the table. */
static int powerof2(int64_t v)
{
    int64_t u = iabs(v);
    int sh;

    if (u >= 0x10000000) {
        if ((u >> 28) > 15) {
            return -1;
        }
        return POW_TAB[u >> 28] + 28;
    }
    for (sh = 24; sh >= 4; sh -= 4) {
        if (u >= ((int64_t)1 << sh)) {
            return POW_TAB[u >> sh] + sh;
        }
    }
    return POW_TAB[u];
}

static int64_t floordiv(int64_t a, int64_t b)
{
    int64_t q = a / b;
    if ((a % b != 0) && ((a < 0) != (b < 0))) {
        q--;
    }
    return q;
}

/* ------------------------------------------------------------------------ */
/* allocation                                                                */

static void *std_alloc(void *ctx, size_t n)
{
    (void)ctx;
    return malloc(n);
}

static void std_release(void *ctx, void *p)
{
    (void)ctx;
    free(p);
}

static const dwscan_allocator STD_ALLOCATOR = {std_alloc, std_release, NULL};

static void *mem_alloc(const dwscan_allocator *a, size_t n)
{
    return a->alloc(a->ctx, n ? n : 1);
}

static void mem_free(const dwscan_allocator *a, void *p)
{
    if (p) {
        a->release(a->ctx, p);
    }
}

/* Grow *buf (elements of size esz, *cap of them) to hold need elements. */
static int mem_grow(const dwscan_allocator *a, void **buf, size_t *cap, size_t need, size_t esz)
{
    size_t ncap;
    void *nb;

    if (need <= *cap) {
        return DWSCAN_OK;
    }
    ncap = *cap ? *cap * 2 : 64;
    while (ncap < need) {
        ncap *= 2;
    }
    nb = mem_alloc(a, ncap * esz);
    if (!nb) {
        return DWSCAN_E_NOMEM;
    }
    if (*buf) {
        memcpy(nb, *buf, *cap * esz);
        mem_free(a, *buf);
    }
    *buf = nb;
    *cap = ncap;
    return DWSCAN_OK;
}

#define TRY(expr)                    \
    do {                             \
        int rc_ = (expr);            \
        if (rc_ != DWSCAN_OK) {      \
            return rc_;              \
        }                            \
    } while (0)

/* ------------------------------------------------------------------------ */
/* scan state (the model's DWScan)                                        */

/* One crossing: list id (row/column and on/off), value, and the smart
 * dropout record current when it was made. */
typedef struct xing {
    int32_t list;
    int32_t v;
    int32_t rtype;
    int32_t ridx;
} xing;

typedef struct scan {
    const dwscan_allocator *a;
    int64_t xmin, xmax, ymin, ymax;
    int64_t w, h;
    int flags;
    int smart;
    int hsel, vsel;
    int64_t st[6];

    int64_t *px, *py; /* smart dropout element points */
    size_t np, pcap;
    int32_t rtype, ridx;

    xing *xs; /* every crossing, in recording order */
    size_t nx, xcap;

    xing *sorted;  /* crossings grouped by list, each list sorted by value */
    size_t *start; /* list k is sorted[start[k] .. start[k + 1]) */
    size_t nlists;

    uint8_t *bits; /* w * h, index (y - ymin) * w + (x - xmin) */
} scan;

/* List ids: rows (y - ymin) * 2 + sel, then columns 2h + (x - xmin) * 2 + sel. */
static int32_t row_list(const scan *s, int64_t y, int sel)
{
    return (int32_t)((y - s->ymin) * 2 + sel);
}

static int32_t col_list(const scan *s, int64_t x, int sel)
{
    return (int32_t)(2 * s->h + (x - s->xmin) * 2 + sel);
}

static int add_xing(scan *s, int32_t list, int64_t v)
{
    xing *e;

    TRY(mem_grow(s->a, (void **)&s->xs, &s->xcap, s->nx + 1, sizeof(xing)));
    e = &s->xs[s->nx++];
    e->list = list;
    e->v = (int32_t)v;
    e->rtype = s->rtype;
    e->ridx = s->ridx;
    return DWSCAN_OK;
}

static int push_pt(scan *s, int64_t x, int64_t y)
{
    size_t c = s->pcap;

    TRY(mem_grow(s->a, (void **)&s->px, &c, s->np + 1, sizeof(int64_t)));
    c = s->pcap;
    TRY(mem_grow(s->a, (void **)&s->py, &c, s->np + 1, sizeof(int64_t)));
    s->pcap = c;
    s->px[s->np] = x;
    s->py[s->np] = y;
    s->np++;
    return DWSCAN_OK;
}

/* AddHorizSimpleScan / AddVertSimpleScan */
static int horiz(scan *s, int64_t x, int64_t y)
{
    if (!(s->xmin <= x && x <= s->xmax && s->ymin <= y && y < s->ymax)) {
        return DWSCAN_E_ROW_BOUNDS;
    }
    return add_xing(s, row_list(s, y, s->hsel), x);
}

static int vert(scan *s, int64_t x, int64_t y)
{
    if (!(s->xmin <= x && x < s->xmax && s->ymin <= y && y <= s->ymax)) {
        return DWSCAN_E_COL_BOUNDS;
    }
    return add_xing(s, col_list(s, x, s->vsel), y);
}

/* fsc_BeginElement list choice: rows 1-2 on, 3-4 off; columns 2-3 on. */
static void select_quad(scan *s, int quad)
{
    s->hsel = (quad == 1 || quad == 2) ? 0 : 1;
    s->vsel = (quad == 2 || quad == 3) ? 0 : 1;
}

/* --- topology at vertices exactly on a scanline ------------------------ */

static void endpoint_rec(scan *s)
{
    if (s->smart) {
        s->rtype = REC_ENDPOINT;
        s->ridx = (int32_t)s->np - 1;
    }
}

static int add_h(scan *s, int on)
{
    endpoint_rec(s);
    select_quad(s, on ? 1 : 4);
    return horiz(s, asr(s->st[2] + (on ? 0x1f : 0x20), 6), asr(s->st[3], 6));
}

static int add_v(scan *s, int on)
{
    endpoint_rec(s);
    select_quad(s, on ? 2 : 1);
    return vert(s, asr(s->st[2], 6), asr(s->st[3] + (on ? 0x1f : 0x20), 6));
}

static int check_horiz(scan *s, int64_t nx, int64_t ny)
{
    int64_t s0 = s->st[0], s1 = s->st[1], s2 = s->st[2], s3 = s->st[3];

    if (s3 < ny) {
        if (s1 < s3) {
            return add_h(s, 1);
        }
        if (s1 == s3) {
            if (s0 <= s2) {
                return DWSCAN_OK;
            }
            return add_h(s, 1);
        }
        TRY(add_h(s, 1));
        return add_h(s, 0);
    }
    if (s3 == ny) {
        if (s3 <= s1) {
            if (s3 < s1 || s0 < s2) {
                if (s2 <= nx) {
                    return DWSCAN_OK;
                }
                return add_h(s, 0);
            }
            if (s0 <= s2) {
                return DWSCAN_OK;
            }
        }
        if (nx <= s2) {
            return DWSCAN_OK;
        }
        return add_h(s, 1);
    }
    if (s3 <= s1) {
        if (s1 == s3 && s2 <= s0) {
            return DWSCAN_OK;
        }
        return add_h(s, 0);
    }
    TRY(add_h(s, 1));
    return add_h(s, 0);
}

static int check_vert(scan *s, int64_t nx, int64_t ny)
{
    int64_t s0 = s->st[0], s1 = s->st[1], s2 = s->st[2], s3 = s->st[3];

    if (nx < s2) {
        if (s2 < s0) {
            return add_v(s, 1);
        }
        if (s2 == s0) {
            if (s1 <= s3) {
                return DWSCAN_OK;
            }
            return add_v(s, 1);
        }
        TRY(add_v(s, 1));
        return add_v(s, 0);
    }
    if (nx == s2) {
        if (s0 <= s2) {
            if (s0 < s2 || s1 < s3) {
                if (s3 <= ny) {
                    return DWSCAN_OK;
                }
                return add_v(s, 0);
            }
            if (s1 <= s3) {
                return DWSCAN_OK;
            }
        }
        if (ny <= s3) {
            return DWSCAN_OK;
        }
        return add_v(s, 1);
    }
    if (s0 < s2) {
        return add_v(s, 0);
    }
    if (s0 == s2) {
        if (s3 <= s1) {
            return DWSCAN_OK;
        }
        return add_v(s, 0);
    }
    TRY(add_v(s, 1));
    return add_v(s, 0);
}

/* Pre-element bookkeeping of fsc_FillGlyph / EvaluateSpline for the
 * element ending at (nx, ny). The early returns skip the state shift, as
 * in the model. */
static int vertex(scan *s, int64_t nx, int64_t ny)
{
    int64_t *st = s->st;

    if ((st[3] & 0x3f) == 0x20) {
        if (st[2] == nx && st[3] == ny) {
            return DWSCAN_OK;
        }
        if (st[0] == UNSET) {
            st[4] = nx;
            st[5] = ny;
        } else {
            TRY(check_horiz(s, nx, ny));
        }
    }
    if (!(s->flags & 2) && (st[2] & 0x3f) == 0x20) {
        if (st[2] == nx && st[3] == ny) {
            return DWSCAN_OK;
        }
        if (st[0] == UNSET) {
            st[4] = nx;
            st[5] = ny;
        } else {
            TRY(check_vert(s, nx, ny));
        }
    }
    st[0] = st[2];
    st[1] = st[3];
    st[2] = nx;
    st[3] = ny;
    return DWSCAN_OK;
}

static int end_contour(scan *s)
{
    int64_t *st = s->st;

    if ((st[3] & 0x3f) == 0x20) {
        TRY(check_horiz(s, st[4], st[5]));
    }
    if (!(s->flags & 2) && (st[2] & 0x3f) == 0x20) {
        TRY(check_vert(s, st[4], st[5]));
    }
    return DWSCAN_OK;
}

/* --- fsc_CalcLine ------------------------------------------------------ */

static int line(scan *s, int64_t x1, int64_t y1, int64_t x2, int64_t y2)
{
    const int64_t MASK = ~(int64_t)0x3f;
    int flags = s->flags;
    int quad;
    int64_t c, ty, ystep, row, dy, nrows, tx, dx, col, ncols, xstep, bias, ydown, xleft, err, i;

    if (y2 < y1) {
        quad = 4;
        c = ((y1 - 0x21) & MASK) + 0x20;
        ty = y1 - c;
        ystep = -1;
        row = asr(c, 6);
        dy = y1 - y2;
        nrows = row - asr(y2 + 0x20, 6) + 1;
    } else {
        quad = 1;
        c = ((y1 + 0x20) & MASK) + 0x20;
        ty = c - y1;
        row = asr(c, 6);
        dy = y2 - y1;
        ystep = 1;
        nrows = asr(y2 - 0x21, 6) - row + 1;
    }
    ydown = y2 < y1 ? 1 : 0;
    if (y2 == y1) {
        if (flags & 2) {
            return DWSCAN_OK;
        }
        row = asr((x2 < x1 ? y1 - 1 : y1) + 0x20, 6);
        nrows = 0;
    }
    if (x2 < x1) {
        bias = 1 - ydown;
        c = ((x1 - 0x21) & MASK) + 0x20;
        tx = x1 - c;
        dx = x1 - x2;
        col = asr(c, 6);
        quad = quad != 1 ? 3 : 2;
        ncols = col - asr(x2 + 0x20, 6) + 1;
        xstep = -1;
    } else {
        xstep = 1;
        c = ((x1 + 0x20) & MASK) + 0x20;
        dx = x2 - x1;
        tx = c - x1;
        col = asr(c, 6);
        ncols = asr(x2 - 0x21, 6) - col + 1;
        bias = ydown;
    }
    xleft = x2 < x1 ? 1 : 0;
    if (x2 == x1) {
        col = asr((y2 <= y1 ? x1 : x1 - 1) + 0x20, 6);
        ncols = 0;
    }
    select_quad(s, quad);

    if (!(flags & 2)) {
        if (s->smart) {
            s->rtype = REC_LINE;
            s->ridx = (int32_t)s->np - 1;
            TRY(push_pt(s, x2, y2));
        }
        if (y1 == y2) {
            for (i = 0; i < ncols; i++) {
                TRY(vert(s, col, row));
                col += xstep;
            }
        } else if (x1 == x2) {
            for (i = 0; i < nrows; i++) {
                TRY(horiz(s, col, row));
                row += ystep;
            }
        } else {
            err = w32(bias + (dx * ty - tx * dy));
            for (i = 0; i < nrows + ncols; i++) {
                if (err < 1) {
                    TRY(horiz(s, xleft + col, row));
                    row += ystep;
                    err = w32(err + shl(dx, 6));
                } else {
                    TRY(vert(s, col, ydown + row));
                    col += xstep;
                    err = w32(err - dy * 64);
                }
            }
        }
        return DWSCAN_OK;
    }
    if (x1 == x2) {
        for (i = 0; i < nrows; i++) {
            TRY(horiz(s, col, row));
            row += ystep;
        }
        return DWSCAN_OK;
    }
    col += xleft;
    err = w32(bias + (dx * ty - tx * dy));
    for (i = 0; i < nrows + ncols; i++) {
        if (err < 1) {
            TRY(horiz(s, col, row));
            row += ystep;
            err = w32(err + shl(dx, 6));
        } else {
            col += xstep;
            err = w32(err - dy * 64);
        }
    }
    return DWSCAN_OK;
}

/* --- fsc_CalcSpline ---------------------------------------------------- */

static int spline(scan *s, int64_t x1, int64_t y1, int64_t x2, int64_t y2, int64_t x3, int64_t y3)
{
    const int64_t MASK = ~(int64_t)0x3f;
    int flags = s->flags;
    int quad, bl, pw, sh, s6, s8, hstep;
    int64_t ystep, c, ty, rowend, ay, Dy, row, ydown, bias, tx, colend, Dx, ax, xstep, xleft, col;
    int64_t u19, u11, half, bx, m68, by, i24, by2, bx2, one, nbxy, t, A, B, P5, E, F, by2x2, err;

    if (y1 < y3) {
        ystep = 1;
        c = ((y1 + 0x20) & MASK) + 0x20;
        ty = c - y1;
        rowend = asr(y3 - 0x21, 6) + 1;
        ay = y2 - y1;
        quad = 1;
        Dy = y3 - y1;
    } else {
        ystep = -1;
        c = ((y1 - 0x21) & MASK) + 0x20;
        quad = 4;
        ty = y1 - c;
        ay = y1 - y2;
        rowend = asr(y3 + 0x20, 6) - 1;
        Dy = y1 - y3;
    }
    row = asr(c, 6);
    ydown = y1 >= y3 ? 1 : 0;
    if (x3 <= x1) {
        bias = 1 - ydown;
        c = ((x1 - 0x21) & MASK) + 0x20;
        tx = x1 - c;
        colend = asr(x3 + 0x20, 6) - 1;
        Dx = x1 - x3;
        quad = quad != 1 ? 3 : 2;
        ax = x1 - x2;
        xstep = -1;
    } else {
        xstep = 1;
        c = ((x1 + 0x20) & MASK) + 0x20;
        tx = c - x1;
        colend = asr(x3 - 0x21, 6) + 1;
        Dx = x3 - x1;
        ax = x2 - x1;
        bias = ydown;
    }
    xleft = x3 <= x1 ? 1 : 0;
    col = asr(c, 6);
    select_quad(s, quad);

    if (!(flags & 2)) {
        if (s->smart) {
            s->rtype = REC_SPLINE;
            s->ridx = (int32_t)s->np - 1;
            TRY(push_pt(s, x2, y2));
            TRY(push_pt(s, x3, y3));
        }
        if (col == colend) {
            while (row != rowend) {
                TRY(horiz(s, col + xleft, row));
                row += ystep;
            }
            return DWSCAN_OK;
        }
        if (row == rowend) {
            for (;;) {
                TRY(vert(s, col, row + ydown));
                col += xstep;
                if (col == colend) {
                    return DWSCAN_OK;
                }
            }
        }
    } else {
        if (row == rowend) {
            return DWSCAN_OK;
        }
        if (col == colend) {
            while (row != rowend) {
                TRY(horiz(s, col + xleft, row));
                row += ystep;
            }
            return DWSCAN_OK;
        }
    }

    u19 = w32(w32(ax * Dy - Dx * ay) * 2);
    u11 = iabs(u19) & 0xffffffffLL;
    bl = powerof2(u11);
    pw = powerof2(Dx > Dy ? Dx : Dy);
    if (bl < 0 || pw < 0 || pw > 12 || bl > 25) {
        return DWSCAN_E_SPLINE_LARGE;
    }
    sh = SHIFT_TAB[bl + pw];
    s6 = 6 - sh;
    if (sh > 0) {
        half = (int64_t)1 << (sh - 1);
        ay = asr(ay + half, sh);
        ax = asr(ax + half, sh);
        tx = asr(tx + half, sh);
        Dx = asr(Dx + half, sh);
        ty = asr(ty + half, sh);
        Dy = asr(Dy + half, sh);
        u19 = w32((ax * Dy - Dx * ay) * 2);
    }
    if (iabs(w32(u19 * Dx)) > SPLINE_OVERFLOW || iabs(w32(u19 * Dy)) > SPLINE_OVERFLOW) {
        return DWSCAN_E_SPLINE_OVERFLOW;
    }
    bx = Dx - 2 * ax;
    m68 = w32(u19 * ay);
    by = Dy - 2 * ay;
    i24 = w32(u19 * ax);
    by2 = w32(by * by);
    bx2 = w32(bx * bx);
    one = (int64_t)1 << s6;
    nbxy = w32(-(by * bx));
    if (pw < 8) {
        t = w32(-2 * by * bx);
        A = w32(shl(w32((one + tx * 2) * by2 + m68 * 2 + t * ty), s6));
        B = w32(shl(w32(t * tx + (one + ty * 2) * bx2 + i24 * -2), s6));
        s8 = 2 * s6;
        P5 = w32(shl(t, s8));
        E = w32(by2 * tx + m68 * 2 + t * ty);
        F = w32(bx2 * ty + i24 * -2);
    } else {
        P5 = w32(shl(nbxy, s6));
        s8 = 5 - sh;
        A = w32((tx + (one >> 1)) * by2 + nbxy * ty + m68);
        E = asr(w32(asr(by2, 1) * tx + nbxy * ty + m68), s6);
        B = w32(((ty + (one >> 1)) * bx2 + nbxy * tx) - i24);
        F = asr(w32(asr(bx2, 1) * ty - i24), s6);
    }
    by2 = w32(shl(by2, s8));
    bx2 = w32(shl(bx2, s8));
    by2x2 = w32(by2 * 2);
    err = w32(E * tx + F * ty + bias);

    if (flags & 2) {
        col += xleft;
        colend += xleft;
        if (col != colend) {
            for (;;) {
                if (row == rowend) {
                    return DWSCAN_OK;
                }
                if (u19 < 1) {
                    hstep = err < 0 || by2 < A;
                } else {
                    hstep = !(err < 0 || bx2 < B);
                }
                if (hstep) {
                    TRY(horiz(s, col, row));
                    row += ystep;
                    err = w32(err + B);
                    A = w32(A + P5);
                    B = w32(B + bx2 * 2);
                } else {
                    col += xstep;
                    err = w32(err + A);
                    A = w32(A + by2x2);
                    B = w32(B + P5);
                }
                if (col == colend) {
                    break;
                }
            }
        }
        while (row != rowend) {
            TRY(horiz(s, col, row));
            row += ystep;
        }
        return DWSCAN_OK;
    }

    for (;;) {
        if (row == rowend) {
            while (col != colend) {
                TRY(vert(s, col, ydown + row));
                col += xstep;
            }
            return DWSCAN_OK;
        }
        if (u19 < 1) {
            hstep = err < 0 || by2 < A;
        } else {
            hstep = !(err < 0 || bx2 < B);
        }
        if (hstep) {
            TRY(horiz(s, xleft + col, row));
            row += ystep;
            err = w32(err + B);
            A = w32(A + P5);
            B = w32(B + bx2 * 2);
        } else {
            TRY(vert(s, col, ydown + row));
            col += xstep;
            err = w32(err + A);
            A = w32(A + by2x2);
            B = w32(B + P5);
        }
        if (col == colend) {
            break;
        }
    }
    while (row != rowend) {
        TRY(horiz(s, col + xleft, row));
        row += ystep;
    }
    return DWSCAN_OK;
}

/* --- EvaluateSpline ---------------------------------------------------- */

static int eval_spline(scan *s, int64_t x1, int64_t y1, int64_t x2, int64_t y2, int64_t x3, int64_t y3)
{
    int64_t dx2, dx1, dy1, dy2, den, xa, ya, xo, yo, xm, ym;

    for (;;) {
        dx2 = x3 - x2;
        dx1 = x2 - x1;
        dy1 = y2 - y1;
        dy2 = y3 - y2;

        /* Split at a y extremum. */
        if ((dy1 > 0 && dy2 < 0) || (dy1 < 0 && dy2 > 0)) {
            den = dy1 - dy2;
            xa = x1 + compdiv(den, dx1 * dy1);
            x2 = compdiv(den, dx2 * dy1) + x2;
            xo = compdiv(den, (x2 - xa) * dy1);
            ym = compdiv(den, dy1 * dy1) + y1;
            TRY(eval_spline(s, x1, y1, xa, ym, xo + xa, ym));
            x1 = xo + xa;
            y1 = ym;
            y2 = ym;
            continue;
        }

        /* Split at an x extremum. */
        if ((dx1 > 0 && dx2 < 0) || (dx1 < 0 && dx2 > 0)) {
            den = dx1 - dx2;
            ya = y1 + compdiv(den, dy1 * dx1);
            y2 = compdiv(den, dy2 * dx1) + y2;
            yo = compdiv(den, (y2 - ya) * dx1);
            xm = compdiv(den, dx1 * dx1) + x1;
            TRY(eval_spline(s, x1, y1, xm, ya, xm, yo + ya));
            x1 = xm;
            y1 = yo + ya;
            x2 = xm;
            continue;
        }

        if (iabs(x3 - x1) < SPLINE_LEAF && iabs(y3 - y1) < SPLINE_LEAF) {
            TRY(vertex(s, x3, y3));
            if (dy2 * dx1 == dy1 * dx2) {
                return line(s, x1, y1, x3, y3);
            }
            return spline(s, x1, y1, x2, y2, x3, y3);
        }

        /* Halve (de Casteljau) and keep the second half in the loop. */
        ya = asr(y2 + y1, 1);
        xa = asr(x1 + x2, 1);
        y2 = asr(y2 + y3, 1);
        x2 = asr(x2 + x3, 1);
        ym = asr(y2 + ya, 1);
        xm = asr(x2 + xa, 1);
        TRY(eval_spline(s, x1, y1, xa, ya, xm, ym));
        x1 = xm;
        y1 = ym;
    }
}

/* --- fsc_FillGlyph contour walk ---------------------------------------- */

/* One contour, already through remove_dups. The model's `seq` is the
 * points with, when the last point is off-curve, that point prepended. */
static int contour(scan *s, const int64_t *xs, const int64_t *ys, const uint8_t *on, size_t n)
{
    size_t e, k, stop, kn;
    int lastoff;
    int64_t sx, sy, cx, cy, px, py, nx, ny, ex, ey;
    int pon, non;

#define SEQ_IDX(k_) (lastoff ? ((k_) == 0 ? e : (k_) - 1) : (k_))

    if (n < 2) {
        return DWSCAN_OK;
    }
    e = n - 1;
    lastoff = !on[e];
    if (lastoff) {
        sx = xs[e - 1];
        sy = ys[e - 1];
        if (!on[e - 1]) {
            sx = asr(sx + 1 + xs[e], 1);
            sy = asr(sy + 1 + ys[e], 1);
        }
        stop = n; /* len(seq) - 1 */
    } else {
        sx = xs[e];
        sy = ys[e];
        stop = n;
    }
    s->st[2] = sx;
    s->st[3] = sy;
    s->st[0] = UNSET;
    if (s->smart) { /* fsc_BeginContourScan */
        TRY(push_pt(s, sx, sy));
    }
    cx = sx;
    cy = sy;
    k = 0;
    while (k < stop) {
        px = xs[SEQ_IDX(k)];
        py = ys[SEQ_IDX(k)];
        pon = on[SEQ_IDX(k)];
        if (!pon) {
            kn = SEQ_IDX(k + 1);
            nx = xs[kn];
            ny = ys[kn];
            non = on[kn];
            if (!non) {
                ex = asr(nx + 1 + px, 1);
                ey = asr(ny + 1 + py, 1);
                k += 1;
            } else {
                ex = nx;
                ey = ny;
                k += 2;
            }
            TRY(eval_spline(s, cx, cy, px, py, ex, ey));
            cx = ex;
            cy = ey;
        } else {
            TRY(vertex(s, px, py));
            TRY(line(s, cx, cy, px, py));
            cx = px;
            cy = py;
            k += 1;
        }
    }
#undef SEQ_IDX
    return end_contour(s);
}

/* --- crossing lists ---------------------------------------------------- */

/* Group crossings by list (counting sort keeps recording order), then a
 * stable insertion sort by value inside each list: Python's sorted(). */
static int finish_lists(scan *s)
{
    size_t i, k, j;
    size_t *fillp;

    s->nlists = (size_t)(2 * s->h + 2 * s->w);
    s->start = (size_t *)mem_alloc(s->a, (s->nlists + 1) * sizeof(size_t));
    fillp = (size_t *)mem_alloc(s->a, (s->nlists + 1) * sizeof(size_t));
    s->sorted = (xing *)mem_alloc(s->a, (s->nx ? s->nx : 1) * sizeof(xing));
    if (!s->start || !fillp || !s->sorted) {
        mem_free(s->a, fillp);
        return DWSCAN_E_NOMEM;
    }
    memset(s->start, 0, (s->nlists + 1) * sizeof(size_t));
    for (i = 0; i < s->nx; i++) {
        s->start[s->xs[i].list + 1]++;
    }
    for (k = 0; k < s->nlists; k++) {
        s->start[k + 1] += s->start[k];
    }
    memcpy(fillp, s->start, (s->nlists + 1) * sizeof(size_t));
    for (i = 0; i < s->nx; i++) {
        s->sorted[fillp[s->xs[i].list]++] = s->xs[i];
    }
    mem_free(s->a, fillp);

    for (k = 0; k < s->nlists; k++) {
        for (i = s->start[k] + 1; i < s->start[k + 1]; i++) {
            xing cur = s->sorted[i];
            j = i;
            while (j > s->start[k] && s->sorted[j - 1].v > cur.v) {
                s->sorted[j] = s->sorted[j - 1];
                j--;
            }
            s->sorted[j] = cur;
        }
    }
    return DWSCAN_OK;
}

static const xing *list_at(const scan *s, int32_t list, size_t *n)
{
    *n = s->start[list + 1] - s->start[list];
    return s->sorted + s->start[list];
}

/* zip(on, off) of a row or column: pairs = min(len(on), len(off)). */
typedef struct pairs {
    const xing *on, *off;
    size_t n;
} pairs;

static pairs row_pairs(const scan *s, int64_t y)
{
    pairs p;
    size_t a, b;
    p.on = list_at(s, row_list(s, y, 0), &a);
    p.off = list_at(s, row_list(s, y, 1), &b);
    p.n = a < b ? a : b;
    return p;
}

static pairs col_pairs(const scan *s, int64_t x)
{
    pairs p;
    size_t a, b;
    p.on = list_at(s, col_list(s, x, 0), &a);
    p.off = list_at(s, col_list(s, x, 1), &b);
    p.n = a < b ? a : b;
    return p;
}

/* --- fsc_FillBitMap ---------------------------------------------------- */

static void fill(scan *s)
{
    int64_t y, x, a, b, lo, hi;
    size_t i;

    for (y = s->ymin; y < s->ymax; y++) {
        pairs p = row_pairs(s, y);
        for (i = 0; i < p.n; i++) {
            a = p.on[i].v;
            b = p.off[i].v;
            lo = a < b ? a : b;
            hi = a < b ? b : a;
            for (x = lo; x < hi; x++) {
                s->bits[(y - s->ymin) * s->w + (x - s->xmin)] = 1;
            }
        }
    }
}

/* --- smart dropout position callbacks ----------------------------------- */

static int rec_points(const scan *s, int32_t rtype, int32_t ridx, size_t need)
{
    if (ridx < 0 || (size_t)ridx + need > s->np) {
        return DWSCAN_E_RECORD;
    }
    (void)rtype;
    return DWSCAN_OK;
}

/* x (26.6) where the element of the record crosses row centre `row`. */
static int h_sub(const scan *s, const xing *r, int64_t row, int64_t *out)
{
    const int64_t *xs, *ys;
    int64_t tgt, cx, cy, xhi, yhi, ylo, xlo, mx, my;
    long steps;

    if (r->rtype == REC_ENDPOINT) { /* CalcHorizEpSubpix */
        TRY(rec_points(s, r->rtype, r->ridx, 1));
        *out = s->px[r->ridx];
        return DWSCAN_OK;
    }
    if (r->rtype == REC_LINE) { /* CalcHorizLineSubpix */
        TRY(rec_points(s, r->rtype, r->ridx, 2));
        xs = s->px + r->ridx;
        ys = s->py + r->ridx;
        *out = compdiv(ys[1] - ys[0], (row * 64 - ys[0] + 0x20) * (xs[1] - xs[0])) + xs[0];
        return DWSCAN_OK;
    }
    if (r->rtype != REC_SPLINE) {
        return DWSCAN_E_RECORD;
    }
    TRY(rec_points(s, r->rtype, r->ridx, 3)); /* CalcHorizSpSubpix */
    xs = s->px + r->ridx;
    ys = s->py + r->ridx;
    tgt = row * 64 + 0x20;
    cx = xs[1];
    cy = ys[1];
    if (ys[0] < ys[2]) {
        xhi = xs[2];
        yhi = ys[2];
        ylo = ys[0];
        xlo = xs[0];
    } else {
        xhi = xs[0];
        yhi = ys[0];
        ylo = ys[2];
        xlo = xs[2];
    }
    for (steps = 0; steps < SUBPIX_MAX_STEPS; steps++) {
        mx = asr(cx * 2 + 1 + xhi + xlo, 2);
        my = asr(ylo + 1 + yhi + cy * 2, 2);
        if (my > tgt) {
            cx = asr(cx + xlo, 1);
            cy = asr(cy + ylo, 1);
            yhi = my;
            xhi = mx;
        } else if (my < tgt) {
            cx = asr(cx + xhi, 1);
            cy = asr(cy + yhi, 1);
            ylo = my;
            xlo = mx;
        } else {
            *out = mx;
            return DWSCAN_OK;
        }
    }
    return DWSCAN_E_SUBPIX;
}

/* y (26.6) where the element of the record crosses column centre `col`. */
static int v_sub(const scan *s, const xing *r, int64_t col, int64_t *out)
{
    const int64_t *xs, *ys;
    int64_t tgt, cx, cy, xhi, yhi, ylo, xlo, mx, my;
    long steps;

    if (r->rtype == REC_ENDPOINT) { /* CalcVertEpSubpix */
        TRY(rec_points(s, r->rtype, r->ridx, 1));
        *out = s->py[r->ridx];
        return DWSCAN_OK;
    }
    if (r->rtype == REC_LINE) { /* CalcVertLineSubpix */
        TRY(rec_points(s, r->rtype, r->ridx, 2));
        xs = s->px + r->ridx;
        ys = s->py + r->ridx;
        *out = compdiv(xs[1] - xs[0], (col * 64 - xs[0] + 0x20) * (ys[1] - ys[0])) + ys[0];
        return DWSCAN_OK;
    }
    if (r->rtype != REC_SPLINE) {
        return DWSCAN_E_RECORD;
    }
    TRY(rec_points(s, r->rtype, r->ridx, 3)); /* CalcVertSpSubpix */
    xs = s->px + r->ridx;
    ys = s->py + r->ridx;
    tgt = col * 64 + 0x20;
    cx = xs[1];
    cy = ys[1];
    if (xs[0] < xs[2]) {
        yhi = ys[2];
        xlo = xs[0];
        xhi = xs[2];
        ylo = ys[0];
    } else {
        yhi = ys[0];
        xlo = xs[2];
        xhi = xs[0];
        ylo = ys[2];
    }
    for (steps = 0; steps < SUBPIX_MAX_STEPS; steps++) {
        mx = asr(cx * 2 + 1 + xhi + xlo, 2);
        my = asr(cy * 2 + 1 + yhi + ylo, 2);
        if (mx > tgt) {
            cx = asr(cx + xlo, 1);
            cy = asr(cy + ylo, 1);
            yhi = my;
            xhi = mx;
        } else if (mx < tgt) {
            cx = asr(cx + xhi, 1);
            cy = asr(cy + yhi, 1);
            xlo = mx;
            ylo = my;
        } else {
            *out = my;
            return DWSCAN_OK;
        }
    }
    return DWSCAN_E_SUBPIX;
}

/* --- LookForDropouts ---------------------------------------------------- */

static int hcross(const scan *s, int64_t x, int64_t y)
{
    pairs p;
    size_t i;
    int n = 0;

    if (!(s->ymin <= y && y < s->ymax)) {
        return 0;
    }
    p = row_pairs(s, y);
    for (i = 0; i < p.n; i++) {
        n += (p.on[i].v == x) + (p.off[i].v == x);
    }
    return n;
}

static int vcross(const scan *s, int64_t x, int64_t y)
{
    pairs p;
    size_t i;
    int n = 0;

    if (!(s->xmin <= x && x < s->xmax)) {
        return 0;
    }
    p = col_pairs(s, x);
    for (i = 0; i < p.n; i++) {
        n += (p.on[i].v == y) + (p.off[i].v == y);
    }
    return n;
}

static int bit_at(const scan *s, int64_t x, int64_t y)
{
    return s->bits[(y - s->ymin) * s->w + (x - s->xmin)];
}

static int dropouts(scan *s)
{
    int fl = s->flags;
    int64_t x, y, xs, ys, ha, hb;
    size_t i;

    for (y = s->ymax - 1; y >= s->ymin; y--) {
        pairs p = row_pairs(s, y);
        for (i = 0; i < p.n; i++) {
            if (p.on[i].v != p.off[i].v) {
                continue;
            }
            x = p.on[i].v;
            if (fl & 1) {
                if (hcross(s, x, y + 1) + vcross(s, x - 1, y + 1) + vcross(s, x, y + 1) < 2) {
                    continue;
                }
                if (hcross(s, x, y - 1) + vcross(s, x - 1, y) + vcross(s, x, y) < 2) {
                    continue;
                }
            }
            if ((s->xmin < x && bit_at(s, x - 1, y)) || (x < s->xmax && bit_at(s, x, y))) {
                continue;
            }
            xs = x - 1;
            if (fl & 4) {
                TRY(h_sub(s, &p.on[i], y, &ha));
                TRY(h_sub(s, &p.off[i], y, &hb));
                xs = asr(ha - 1 + hb, 7);
            }
            if (xs < s->xmin) {
                xs = s->xmin;
            }
            if (xs >= s->xmax) {
                xs = s->xmax - 1;
            }
            s->bits[(y - s->ymin) * s->w + (xs - s->xmin)] = 1;
        }
    }
    for (x = s->xmin; x < s->xmax; x++) {
        pairs p = col_pairs(s, x);
        for (i = p.n; i-- > 0;) {
            if (p.on[i].v != p.off[i].v) {
                continue;
            }
            y = p.on[i].v;
            if (y < s->ymin || y > s->ymax) {
                continue;
            }
            if (fl & 1) {
                if (vcross(s, x - 1, y) + hcross(s, x, y) + hcross(s, x, y - 1) < 2) {
                    continue;
                }
                if (vcross(s, x + 1, y) + hcross(s, x + 1, y) + hcross(s, x + 1, y - 1) < 2) {
                    continue;
                }
            }
            if ((y > s->ymin && bit_at(s, x, y - 1)) || (y < s->ymax && bit_at(s, x, y))) {
                continue;
            }
            ys = y - 1;
            if (fl & 4) {
                TRY(v_sub(s, &p.on[i], x, &ha));
                TRY(v_sub(s, &p.off[i], x, &hb));
                ys = asr(ha - 1 + hb, 7);
            }
            if (ys < s->ymin) {
                ys = s->ymin;
            }
            if (ys >= s->ymax) {
                ys = s->ymax - 1;
            }
            if (s->ymin <= ys && ys < s->ymax) {
                s->bits[(ys - s->ymin) * s->w + (x - s->xmin)] = 1;
            }
        }
    }
    return DWSCAN_OK;
}

/* ------------------------------------------------------------------------ */
/* outline preparation                                                       */

/* fsc_RemoveDups on one contour, in place over xs/ys/on (length *n): a
 * point equal to the next one is dropped and the survivor becomes
 * on-curve; then a last point equal to the (new) first drops the first and
 * becomes on-curve. */
static void remove_dups(int64_t *xs, int64_t *ys, uint8_t *on, size_t *n)
{
    size_t i, m = 0, cnt = *n;

    if (cnt == 0) {
        return;
    }
    for (i = 0; i + 1 < cnt; i++) {
        if (xs[i] == xs[i + 1] && ys[i] == ys[i + 1]) {
            on[i + 1] = 1;
            continue;
        }
        xs[m] = xs[i];
        ys[m] = ys[i];
        on[m] = on[i];
        m++;
    }
    xs[m] = xs[cnt - 1];
    ys[m] = ys[cnt - 1];
    on[m] = on[cnt - 1];
    m++;
    if (m > 1 && xs[m - 1] == xs[0] && ys[m - 1] == ys[0]) {
        on[m - 1] = 1;
        memmove(xs, xs + 1, (m - 1) * sizeof(int64_t));
        memmove(ys, ys + 1, (m - 1) * sizeof(int64_t));
        memmove(on, on + 1, (m - 1) * sizeof(uint8_t));
        m--;
    }
    *n = m;
}

/* CachedBitmapWriter::Pack emboldening of one row (the model's pack_embolden):
 * src has w samples, dst w + n, both one byte per sample. */
static void pack_row(const uint8_t *src, int64_t w, int64_t n, uint8_t *dst)
{
    int64_t pos = 0, z, o, c, end, i;

#define ONES(p_, res_)                                       \
    do {                                                     \
        int64_t q_ = (p_);                                   \
        (res_) = 0;                                          \
        while (q_ + (res_) < w && src[q_ + (res_)]) {        \
            (res_)++;                                        \
        }                                                    \
    } while (0)

    while (pos < w) {
        z = 0;
        while (pos + z < w && !src[pos + z]) {
            z++;
        }
        if (w - pos <= z) {
            break;
        }
        pos += z;
        ONES(pos, o);
        o += n;
        ONES(pos + o, c);
        while (c) {
            o += c + n;
            ONES(pos + o, c);
        }
        end = ((n - pos) + w <= o) ? w + n : pos + o;
        for (i = pos; i < end; i++) {
            dst[i] = 1;
        }
        if (end == w + n) {
            break;
        }
        pos += o;
    }
#undef ONES
}

/* ------------------------------------------------------------------------ */
/* public API                                                                */

static void scan_free(scan *s)
{
    mem_free(s->a, s->px);
    mem_free(s->a, s->py);
    mem_free(s->a, s->xs);
    mem_free(s->a, s->sorted);
    mem_free(s->a, s->start);
    mem_free(s->a, s->bits);
}

typedef struct outline {
    int64_t *xs, *ys;
    uint8_t *on;
    size_t *cstart, *clen; /* per contour, after remove_dups */
} outline;

static int render(const int32_t *x, const int32_t *y, const uint8_t *on, int n_points,
                  const int16_t *contour_ends, int n_contours, int sx, int sy, int scan_flags,
                  int embolden, const dwscan_allocator *a, outline *ol, scan *s, dwscan_bitmap *out)
{
    size_t start = 0, k, i, len, j;
    int64_t end, mnx = 0, mxx = 0, mny = 0, mxy = 0, x0, x1, y0, y1, ow, r, c;
    int any = 0;
    uint8_t *row_out;

    if (n_points < 0 || n_contours < 0 || sx < 1 || sy < 1 || embolden < 0 ||
        (n_points > 0 && (!x || !y || !on)) || (n_contours > 0 && !contour_ends)) {
        return DWSCAN_E_ARG;
    }

    /* Contours are Python slices pts[start:end + 1] with start = previous
     * end + 1. Decreasing ends can make later slices overlap earlier ones,
     * so size the copy by the sum of the slice lengths, not n_points. */
    j = 0;
    for (k = 0; k < (size_t)n_contours; k++) {
        size_t lo, hi;
        end = contour_ends[k];
        if (end < -1) {
            return DWSCAN_E_ARG;
        }
        lo = start < (size_t)n_points ? start : (size_t)n_points;
        hi = (size_t)(end + 1) < (size_t)n_points ? (size_t)(end + 1) : (size_t)n_points;
        j += hi > lo ? hi - lo : 0;
        start = (size_t)(end + 1);
    }
    ol->xs = (int64_t *)mem_alloc(a, j * sizeof(int64_t));
    ol->ys = (int64_t *)mem_alloc(a, j * sizeof(int64_t));
    ol->on = (uint8_t *)mem_alloc(a, j);
    ol->cstart = (size_t *)mem_alloc(a, (size_t)n_contours * sizeof(size_t));
    ol->clen = (size_t *)mem_alloc(a, (size_t)n_contours * sizeof(size_t));
    if (!ol->xs || !ol->ys || !ol->on || !ol->cstart || !ol->clen) {
        return DWSCAN_E_NOMEM;
    }

    /* Stretch, slice, remove_dups; contours are stored back to back. */
    j = 0;
    start = 0;
    for (k = 0; k < (size_t)n_contours; k++) {
        size_t lo, hi;
        end = contour_ends[k];
        lo = start < (size_t)n_points ? start : (size_t)n_points;
        hi = (size_t)(end + 1) < (size_t)n_points ? (size_t)(end + 1) : (size_t)n_points;
        len = hi > lo ? hi - lo : 0;
        ol->cstart[k] = j;
        for (i = 0; i < len; i++) {
            int64_t px = (int64_t)x[lo + i] * sx;
            int64_t py = (int64_t)y[lo + i] * sy;
            if (iabs(px) >= COORD_LIMIT || iabs(py) >= COORD_LIMIT) {
                return DWSCAN_E_RANGE;
            }
            ol->xs[j + i] = px;
            ol->ys[j + i] = py;
            ol->on[j + i] = on[lo + i] & 1;
        }
        remove_dups(ol->xs + j, ol->ys + j, ol->on + j, &len);
        ol->clen[k] = len;
        j += len;
        start = (size_t)(end + 1);
    }

    /* dw_bounds (fs_FindBitMapSize). */
    for (k = 0; k < (size_t)n_contours; k++) {
        if (ol->clen[k] <= 1) {
            continue;
        }
        for (i = 0; i < ol->clen[k]; i++) {
            int64_t px = ol->xs[ol->cstart[k] + i], py = ol->ys[ol->cstart[k] + i];
            if (!any) {
                mnx = mxx = px;
                mny = mxy = py;
                any = 1;
                continue;
            }
            mnx = px < mnx ? px : mnx;
            mxx = px > mxx ? px : mxx;
            mny = py < mny ? py : mny;
            mxy = py > mxy ? py : mxy;
        }
    }
    if (!any) {
        x0 = 0;
        x1 = 1;
        y0 = 0;
        y1 = 1;
    } else {
        x0 = asr(mnx + 31, 6);
        x1 = asr(mxx + 32, 6);
        y0 = asr(mny + 31, 6);
        y1 = asr(mxy + 32, 6);
        if (x0 == x1) {
            x1++;
        }
        if (y0 == y1) {
            y1++;
        }
    }

    s->a = a;
    s->xmin = x0;
    s->xmax = x1;
    s->ymin = y0;
    s->ymax = y1;
    s->w = x1 - x0;
    s->h = y1 - y0;
    if (s->w + embolden > DIM_LIMIT || s->h > DIM_LIMIT || (s->w + embolden) * s->h > AREA_LIMIT) {
        return DWSCAN_E_RANGE;
    }
    s->flags = scan_flags;
    s->smart = (scan_flags & 6) == 4;
    s->st[0] = UNSET;
    s->rtype = REC_LINE;
    s->ridx = 0;

    /* Scan every contour (render_dw). */
    for (k = 0; k < (size_t)n_contours; k++) {
        size_t o = ol->cstart[k];
        TRY(contour(s, ol->xs + o, ol->ys + o, ol->on + o, ol->clen[k]));
    }
    TRY(finish_lists(s));
    s->bits = (uint8_t *)mem_alloc(a, (size_t)(s->w * s->h));
    if (!s->bits) {
        return DWSCAN_E_NOMEM;
    }
    memset(s->bits, 0, (size_t)(s->w * s->h));
    fill(s);
    if (!(scan_flags & 2)) {
        TRY(dropouts(s));
    }

    /* pack_embolden, then the packed top-first output. */
    ow = s->w + embolden;
    out->x0 = (int32_t)x0;
    out->x1 = (int32_t)(x1 + embolden);
    out->y0 = (int32_t)y0;
    out->y1 = (int32_t)y1;
    out->width = (int32_t)ow;
    out->height = (int32_t)s->h;
    out->stride = (int32_t)((ow + 7) / 8);
    out->allocator = a;
    out->bits = (uint8_t *)mem_alloc(a, (size_t)(out->stride * out->height));
    row_out = (uint8_t *)mem_alloc(a, (size_t)ow);
    if (!out->bits || !row_out) {
        mem_free(a, row_out);
        return DWSCAN_E_NOMEM;
    }
    memset(out->bits, 0, (size_t)(out->stride * out->height));
    for (r = 0; r < s->h; r++) {
        const uint8_t *src = s->bits + (s->h - 1 - r) * s->w;
        uint8_t *dst = out->bits + r * out->stride;
        if (embolden) {
            memset(row_out, 0, (size_t)ow);
            pack_row(src, s->w, embolden, row_out);
        } else {
            memcpy(row_out, src, (size_t)s->w);
        }
        for (c = 0; c < ow; c++) {
            if (row_out[c]) {
                dst[c >> 3] |= (uint8_t)(1u << (c & 7));
            }
        }
    }
    mem_free(a, row_out);
    return DWSCAN_OK;
}

int dwscan_render_ex(const int32_t *x, const int32_t *y, const uint8_t *on, int n_points,
                     const int16_t *contour_ends, int n_contours, int sx, int sy,
                     int scan_flags, int embolden, const dwscan_allocator *allocator,
                     dwscan_bitmap *out)
{
    const dwscan_allocator *a = allocator ? allocator : &STD_ALLOCATOR;
    outline ol;
    scan s;
    int rc;

    if (!out) {
        return DWSCAN_E_ARG;
    }
    memset(out, 0, sizeof(*out));
    memset(&ol, 0, sizeof(ol));
    memset(&s, 0, sizeof(s));
    s.a = a;
    rc = render(x, y, on, n_points, contour_ends, n_contours, sx, sy, scan_flags, embolden, a,
                &ol, &s, out);
    scan_free(&s);
    mem_free(a, ol.xs);
    mem_free(a, ol.ys);
    mem_free(a, ol.on);
    mem_free(a, ol.cstart);
    mem_free(a, ol.clen);
    if (rc != DWSCAN_OK) {
        mem_free(a, out->bits);
        memset(out, 0, sizeof(*out));
    }
    if (rc == DWSCAN_OK && !allocator) {
        out->allocator = NULL;
    }
    return rc;
}

int dwscan_render(const int32_t *x, const int32_t *y, const uint8_t *on, int n_points,
                  const int16_t *contour_ends, int n_contours, int sx, int sy, int scan_flags,
                  int embolden, dwscan_bitmap *out)
{
    return dwscan_render_ex(x, y, on, n_points, contour_ends, n_contours, sx, sy, scan_flags,
                            embolden, NULL, out);
}

void dwscan_free(dwscan_bitmap *bm)
{
    const dwscan_allocator *a;

    if (!bm) {
        return;
    }
    a = bm->allocator ? bm->allocator : &STD_ALLOCATOR;
    mem_free(a, bm->bits);
    memset(bm, 0, sizeof(*bm));
}

int dwscan_sample(const dwscan_bitmap *bm, int32_t x, int32_t y)
{
    int32_t c, r;

    if (!bm || !bm->bits || x < bm->x0 || x >= bm->x1 || y < bm->y0 || y >= bm->y1) {
        return 0;
    }
    c = x - bm->x0;
    r = bm->y1 - 1 - y;
    return (bm->bits[r * bm->stride + (c >> 3)] >> (c & 7)) & 1;
}

void dwscan_pixel_box(const dwscan_bitmap *bm, int sx, int sy, int32_t *left, int32_t *top,
                      int32_t *w, int32_t *h)
{
    int64_t l = floordiv(bm->x0, sx);
    int64_t t = -floordiv(-(int64_t)bm->y1, sy);
    int64_t rgt = -floordiv(-(int64_t)bm->x1, sx);
    int64_t bot = floordiv(bm->y0, sy);

    *left = (int32_t)l;
    *top = (int32_t)t;
    *w = (int32_t)(rgt - l);
    *h = (int32_t)(t - bot);
}

int dwscan_coverage(const dwscan_bitmap *bm, int sx, int sy, uint16_t *counts)
{
    int32_t left, top, w, h, r, c, i, j;
    uint16_t n;

    if (!bm || !counts || sx < 1 || sy < 1) {
        return DWSCAN_E_ARG;
    }
    dwscan_pixel_box(bm, sx, sy, &left, &top, &w, &h);
    for (r = 0; r < h; r++) {
        for (c = 0; c < w; c++) {
            n = 0;
            for (j = 0; j < sy; j++) {
                for (i = 0; i < sx; i++) {
                    n = (uint16_t)(n + dwscan_sample(bm, left * sx + c * sx + i, top * sy - 1 - r * sy - j));
                }
            }
            counts[r * w + c] = n;
        }
    }
    return DWSCAN_OK;
}
