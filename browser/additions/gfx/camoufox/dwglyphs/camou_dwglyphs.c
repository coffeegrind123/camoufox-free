/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/*
 * A private FreeType (the tree's modules/freetype2 with its DirectWrite
 * interpreter mode) compiled as ONE translation unit in which every
 * FreeType function and table is static, plus the camou_dw_* functions
 * (camou_dwglyphs.h), the only symbols this object exports.
 *
 * Why not link modules/freetype2 normally: on Linux the process already
 * uses the system FreeType (fontconfig, cairo, GTK, Skia). A second copy
 * with the same symbol names would bind libxul's own FT_* calls to it.
 * Static linkage keeps the two apart without renaming anything.
 *
 * Order matters: the FreeType macros are redefined after their headers
 * are read (the headers are guarded, so the new definitions stay), and
 * ftinit.c comes last, because its `extern` module declarations must
 * follow the static definitions they refer to.
 */

#define FT2_BUILD_LIBRARY
#define FT_MAKE_OPTION_SINGLE_OBJECT
#define FT_CONFIG_OPTIONS_H "camou_ftoption.h"
#define FT_CONFIG_MODULES_H "camou_ftmodule.h"

#include <ft2build.h>
#include FT_CONFIG_CONFIG_H
#include <freetype/config/public-macros.h>
#include <freetype/internal/compiler-macros.h>

#undef FT_EXPORT
#undef FT_EXPORT_DEF
#undef FT_EXPORT_VAR
#undef FT_BASE
#undef FT_BASE_DEF
#undef FT_BASE_CALLBACK
#undef FT_BASE_CALLBACK_DEF
#undef FT_LOCAL
#undef FT_LOCAL_DEF
#undef FT_LOCAL_ARRAY
#undef FT_LOCAL_ARRAY_DEF
#undef FT_CALLBACK_DEF
#undef FT_CALLBACK_TABLE
#undef FT_CALLBACK_TABLE_DEF

#define FT_EXPORT( x )             static x
#define FT_EXPORT_DEF( x )         static x
#define FT_EXPORT_VAR( x )         static x
#define FT_BASE( x )               static x
#define FT_BASE_DEF( x )           static x
#define FT_BASE_CALLBACK( x )      static x
#define FT_BASE_CALLBACK_DEF( x )  static x
#define FT_LOCAL( x )              static x
#define FT_LOCAL_DEF( x )          static x
#define FT_LOCAL_ARRAY( x )        static const x
#define FT_LOCAL_ARRAY_DEF( x )    static const x
#define FT_CALLBACK_DEF( x )       static x
#define FT_CALLBACK_TABLE          static
#define FT_CALLBACK_TABLE_DEF      static

#include "base/ftsystem.c"
#include "base/ftdebug.c"
#include "base/ftbase.c"
#include "base/ftmm.c"
#include "sfnt/sfnt.c"
#include "truetype/truetype.c"
#include "base/ftinit.c"

#include FT_FREETYPE_H
#include FT_MODULE_H
#include FT_DRIVER_H
#include FT_TRUETYPE_TABLES_H
#include FT_TRUETYPE_TAGS_H

#include "camou_dwglyphs.h"
#include "dwscan.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

/* Overscale of DirectWrite's B/W scan converter per rendering mode. */
#define NATURAL_SX 8
#define NATURAL_SY 1
#define SYMMETRIC_SX 4
#define SYMMETRIC_SY 4

/* SkScalerContext_DW renders NATURAL_SYMMETRIC above this size whatever
 * the gasp table says (matching GetRecommendedRenderingMode). */
#define SYMMETRIC_ABOVE_PX 20.0

/* gasp range flag GASP_SYMMETRIC_SMOOTHING. */
#define GASP_SYMMETRIC_SMOOTHING 0x0008

#define MAX_EM_PX 2048.0

/* DirectWrite's TrueType interpreter is FreeType's v35 plus the rules
 * the "camoufox-dwrite-flags" property switches on. */
#define INTERPRETER_VERSION TT_INTERPRETER_VERSION_35

/* Families DirectWrite emboldens by one subpixel per stroke run
 * (OpenTypeFontFaceBuilder::ReadFontFace's hard-coded list). */
static const char* const kEmboldenFamilies[] = {
    "Courier New",     "Fixed Miriam Transparent", "Miriam Fixed",
    "Rod",             "Rod Transparent",          "Simplified Arabic Fixed",
};

/* ... and only below this weight. */
#define EMBOLDEN_MAX_WEIGHT 501

struct camou_dw_face {
  FT_Library library;
  FT_Face face;
  int mode;
  int sx, sy;
  int embolden;
};

static int ascii_ieq(const char* a, const char* b) {
  for (; *a && *b; a++, b++) {
    char ca = (*a >= 'A' && *a <= 'Z') ? (char)(*a + 32) : *a;
    char cb = (*b >= 'A' && *b <= 'Z') ? (char)(*b + 32) : *b;
    if (ca != cb) {
      return 0;
    }
  }
  return *a == *b;
}

static FT_Byte* load_table(FT_Face face, FT_ULong tag, FT_ULong* length) {
  FT_ULong len = 0;
  if (FT_Load_Sfnt_Table(face, tag, 0, NULL, &len) || !len) {
    return NULL;
  }
  FT_Byte* buf = (FT_Byte*)malloc(len);
  if (!buf) {
    return NULL;
  }
  if (FT_Load_Sfnt_Table(face, tag, 0, buf, &len)) {
    free(buf);
    return NULL;
  }
  *length = len;
  return buf;
}

static int has_table(FT_Face face, FT_ULong tag) {
  FT_ULong len = 0;
  return !FT_Load_Sfnt_Table(face, tag, 0, NULL, &len) && len > 0;
}

static unsigned be16(const FT_Byte* p) { return ((unsigned)p[0] << 8) | p[1]; }

/*
 * The English family name (name ID 1: Windows platform, US English, else
 * Macintosh Roman English, as fontTools' getDebugName prefers them) as
 * ASCII into out; non-ASCII characters become '?', so they never match
 * the emboldening list.
 */
static void family_name(FT_Face face, char* out, size_t out_size) {
  out[0] = 0;
  FT_ULong len = 0;
  FT_Byte* name = load_table(face, TTAG_name, &len);
  if (!name) {
    return;
  }
  if (len < 6) {
    free(name);
    return;
  }
  unsigned count = be16(name + 2);
  unsigned strings = be16(name + 4);
  for (unsigned i = 0; i < count; i++) {
    const FT_Byte* rec = name + 6 + 12 * (size_t)i;
    if ((size_t)(rec - name) + 12 > len) {
      break;
    }
    unsigned platform = be16(rec), encoding = be16(rec + 2),
             lang = be16(rec + 4), id = be16(rec + 6),
             slen = be16(rec + 8), soff = be16(rec + 10);
    if (id != 1 || (size_t)strings + soff + slen > len) {
      continue;
    }
    const FT_Byte* s = name + strings + soff;
    size_t n = 0;
    if (platform == 3 && (encoding == 1 || encoding == 0) && lang == 0x409) {
      for (unsigned k = 0; k + 1 < slen && n + 1 < out_size; k += 2) {
        unsigned c = be16(s + k);
        out[n++] = c < 0x80 ? (char)c : '?';
      }
    } else if (platform == 1 && encoding == 0 && lang == 0) {
      for (unsigned k = 0; k < slen && n + 1 < out_size; k++) {
        out[n++] = s[k] < 0x80 ? (char)s[k] : '?';
      }
    } else {
      continue;
    }
    out[n] = 0;
    break;
  }
  free(name);
}

static int embolden_for(FT_Face face, int sx) {
  if (sx <= 1) {
    return 0;
  }
  const TT_OS2* os2 = (const TT_OS2*)FT_Get_Sfnt_Table(face, FT_SFNT_OS2);
  if (!os2 || os2->version == 0xFFFF ||
      os2->usWeightClass >= EMBOLDEN_MAX_WEIGHT) {
    return 0;
  }
  char family[128];
  family_name(face, family, sizeof(family));
  for (size_t i = 0; i < sizeof(kEmboldenFamilies) / sizeof(*kEmboldenFamilies);
       i++) {
    if (ascii_ieq(family, kEmboldenFamilies[i])) {
      return 1;
    }
  }
  return 0;
}

/* SkScalerContext_DW's get_gasp_range: the flags of the range holding
 * ppem in a version 0/1 gasp table; -1 without one. */
static int gasp_flags(FT_Face face, int ppem, int* version) {
  FT_ULong len = 0;
  FT_Byte* gasp = load_table(face, TTAG_gasp, &len);
  if (!gasp) {
    return -1;
  }
  int flags = -1;
  if (len >= 4) {
    unsigned v = be16(gasp), n = be16(gasp + 2);
    if ((v == 0 || v == 1) && n <= 1024 && len >= 4 + 4 * (size_t)n) {
      int min_ppem = -1;
      for (unsigned i = 0; i < n; i++) {
        int max_ppem = (int)be16(gasp + 4 + 4 * i);
        if (min_ppem < ppem && ppem <= max_ppem) {
          flags = (int)be16(gasp + 6 + 4 * i);
          *version = (int)v;
          break;
        }
        min_ppem = max_ppem;
      }
    }
  }
  free(gasp);
  return flags;
}

/* OS/2 ulCodePageRange1 bits of the CJK code pages (932, 936, 949, 950,
 * 1361): gfxDWriteFontEntry::IsCJKFont. */
#define CJK_CODEPAGE_BITS 0x003E0000UL

/*
 * gfxDWriteFont::GetScaledFont asks DirectWrite for embedded bitmaps only
 * for a CJK font with a strike at the rounded size (HasBitmapStrikeForSize:
 * EBLC 2.0, a square strike of at least 4 glyphs; Courier New's and
 * Calibri's few shading-glyph bitmaps do not count). Those glyphs are drawn
 * from bitmaps there, so this path does not apply.
 */
static int uses_embedded_bitmaps(FT_Face face, double em_px) {
  const TT_OS2* os2 = (const TT_OS2*)FT_Get_Sfnt_Table(face, FT_SFNT_OS2);
  if (!os2 || os2->version == 0xFFFF ||
      !(os2->ulCodePageRange1 & CJK_CODEPAGE_BITS)) {
    return 0;
  }
  FT_ULong len = 0;
  FT_Byte* eblc = load_table(face, TTAG_EBLC, &len);
  if (!eblc) {
    return 0;
  }
  const unsigned ppem = (unsigned)floor(em_px + 0.5);
  int found = 0;
  if (len >= 8 && be16(eblc) == 2 && be16(eblc + 2) == 0) {
    unsigned long n = ((unsigned long)be16(eblc + 4) << 16) | be16(eblc + 6);
    /* BitmapSizeTable: 48 bytes; startGlyphIndex at 40, endGlyphIndex at
     * 42, ppemX at 44, ppemY at 45. */
    if (n <= 0xffff && len >= 8 + 48 * (size_t)n) {
      for (unsigned long i = 0; i < n && !found; i++) {
        const FT_Byte* t = eblc + 8 + 48 * i;
        found = t[44] == ppem && t[45] == ppem &&
                be16(t + 42) >= be16(t + 40) + 3;
      }
    }
  }
  free(eblc);
  return found;
}

/* SkScalerContext_DW's is_hinted: maxp 1.0 with instructions. */
static int is_hinted(FT_Face face) {
  const TT_MaxProfile* maxp =
      (const TT_MaxProfile*)FT_Get_Sfnt_Table(face, FT_SFNT_MAXP);
  return maxp && maxp->version == 0x10000L && maxp->maxSizeOfInstructions;
}

/*
 * SkScalerContext_DW's choice for grayscale text with the typeface's
 * rendering mode left at DEFAULT and no bitmap strike: NATURAL_SYMMETRIC
 * above 20 px; else by the gasp range's symmetric smoothing flag (gasp
 * version 1); else NATURAL for hinted fonts at the 1/64-rounded size and
 * NATURAL_SYMMETRIC for unhinted ones. Writes the size to render at.
 */
static int choose_mode(FT_Face face, double real_px, double* render_px) {
  double gdi_px = floor(real_px * 64.0 + 0.5) / 64.0;
  if (gdi_px == 0.0) {
    gdi_px = 1.0;
  }
  *render_px = real_px;
  if (real_px > SYMMETRIC_ABOVE_PX) {
    return CAMOU_DW_NATURAL_SYMMETRIC;
  }
  int version = 0;
  int flags = gasp_flags(face, (int)floor(gdi_px + 0.5), &version);
  if (flags >= 0 && version >= 1) {
    return (flags & GASP_SYMMETRIC_SMOOTHING) ? CAMOU_DW_NATURAL_SYMMETRIC
                                              : CAMOU_DW_NATURAL;
  }
  if (is_hinted(face)) {
    *render_px = gdi_px;
    return CAMOU_DW_NATURAL;
  }
  return CAMOU_DW_NATURAL_SYMMETRIC;
}

camou_dw_face* camou_dw_open(const void* data, size_t size, long face_index,
                             double em_px) {
  if (!data || !size || !(em_px >= 1.0 && em_px <= MAX_EM_PX)) {
    return NULL;
  }
  camou_dw_face* f = (camou_dw_face*)calloc(1, sizeof(*f));
  if (!f) {
    return NULL;
  }
  if (FT_Init_FreeType(&f->library)) {
    free(f);
    return NULL;
  }

  FT_UInt version = INTERPRETER_VERSION;
  if (FT_Property_Set(f->library, "truetype", "interpreter-version",
                      &version) ||
      FT_New_Memory_Face(f->library, (const FT_Byte*)data, (FT_Long)size,
                         face_index, &f->face)) {
    camou_dw_close(f);
    return NULL;
  }

  FT_Face face = f->face;
  /* TrueType outlines only; anything DirectWrite draws from bitmaps,
   * color layers or SVG goes another way there. */
  if (!FT_IS_SFNT(face) || !FT_IS_SCALABLE(face) ||
      !has_table(face, TTAG_glyf) || has_table(face, TTAG_CBLC) ||
      has_table(face, TTAG_sbix) || has_table(face, TTAG_COLR) ||
      has_table(face, TTAG_SVG) || !face->units_per_EM ||
      uses_embedded_bitmaps(face, em_px)) {
    camou_dw_close(f);
    return NULL;
  }

  double render_px = em_px;
  f->mode = choose_mode(face, em_px, &render_px);
  if (f->mode == CAMOU_DW_NATURAL) {
    f->sx = NATURAL_SX;
    f->sy = NATURAL_SY;
  } else {
    f->sx = SYMMETRIC_SX;
    f->sy = SYMMETRIC_SY;
  }

  FT_UInt flags = (FT_UInt)f->mode;
  FT_F26Dot6 char_size = (FT_F26Dot6)(render_px * 64.0 + 0.5);
  if (FT_Property_Set(f->library, "truetype", "camoufox-dwrite-flags",
                      &flags) ||
      FT_Set_Char_Size(face, 0, char_size, 72, 72)) {
    camou_dw_close(f);
    return NULL;
  }

  f->embolden = embolden_for(face, f->sx);
  return f;
}

void camou_dw_close(camou_dw_face* f) {
  if (!f) {
    return;
  }
  if (f->face) {
    FT_Done_Face(f->face);
  }
  if (f->library) {
    FT_Done_FreeType(f->library);
  }
  free(f);
}

int camou_dw_mode(const camou_dw_face* f) { return f ? f->mode : 0; }

/* The DirectWrite scan flags of the loaded outline: 2 = no dropout pass,
 * else bit 0 = stubs excluded, bit 2 = smart dropout. */
static int scan_flags(const FT_Outline* o) {
  if (o->flags & FT_OUTLINE_IGNORE_DROPOUTS) {
    return DWSCAN_NO_DROPOUT;
  }
  return ((o->flags & FT_OUTLINE_SMART_DROPOUTS) ? DWSCAN_SMART : 0) |
         ((o->flags & FT_OUTLINE_INCLUDE_STUBS) ? 0 : DWSCAN_STUBS_EXCLUDED);
}

/* Loads and hints gid, then scan converts it shifted by dx. *empty is set
 * for a glyph without contours (bm then owns nothing). */
static int render(camou_dw_face* f, uint32_t gid, int32_t dx,
                  dwscan_bitmap* bm, int* empty, int32_t* advance) {
  memset(bm, 0, sizeof(*bm));
  *empty = 0;
  if (!f || dx < 0 || dx > 63 || gid >= (uint32_t)f->face->num_glyphs) {
    return -1;
  }
  if (FT_Load_Glyph(f->face, gid, FT_LOAD_NO_BITMAP | FT_LOAD_TARGET_NORMAL)) {
    return -1;
  }
  FT_GlyphSlot slot = f->face->glyph;
  if (advance) {
    *advance = (int32_t)slot->linearHoriAdvance;
  }
  if (slot->format != FT_GLYPH_FORMAT_OUTLINE) {
    return -1;
  }
  const FT_Outline* o = &slot->outline;
  if (!o->n_contours || !o->n_points) {
    *empty = 1;
    return 0;
  }

  int n = o->n_points;
  int32_t* xs = (int32_t*)malloc(sizeof(int32_t) * (size_t)n);
  int32_t* ys = (int32_t*)malloc(sizeof(int32_t) * (size_t)n);
  uint8_t* on = (uint8_t*)malloc((size_t)n);
  int16_t* ends = (int16_t*)malloc(sizeof(int16_t) * o->n_contours);
  int err = -1;
  if (xs && ys && on && ends) {
    for (int i = 0; i < n; i++) {
      xs[i] = (int32_t)(o->points[i].x + dx);
      ys[i] = (int32_t)o->points[i].y;
      on[i] = (uint8_t)(o->tags[i] & 1);
    }
    for (int i = 0; i < o->n_contours; i++) {
      ends[i] = (int16_t)o->contours[i];
    }
    err = dwscan_render(xs, ys, on, n, ends, o->n_contours, f->sx, f->sy,
                        scan_flags(o), f->embolden, bm);
  }
  free(xs);
  free(ys);
  free(on);
  free(ends);
  return err;
}

int camou_dw_glyph_box(camou_dw_face* f, uint32_t gid, int32_t dx,
                       camou_dw_box* box, int32_t* advance) {
  dwscan_bitmap bm;
  int empty = 0;
  int err = render(f, gid, dx, &bm, &empty, advance);
  if (err) {
    return err;
  }
  memset(box, 0, sizeof(*box));
  if (empty) {
    return 0;
  }
  int32_t left, top, w, h;
  dwscan_pixel_box(&bm, f->sx, f->sy, &left, &top, &w, &h);
  dwscan_free(&bm);
  box->left = left;
  box->top = -top;
  box->width = w;
  box->height = h;
  return 0;
}

int camou_dw_glyph_alpha(camou_dw_face* f, uint32_t gid, int32_t dx,
                         const camou_dw_box* box, uint8_t* dst,
                         size_t row_bytes) {
  if (!box || box->width < 0 || box->height < 0 ||
      (size_t)box->width > row_bytes) {
    return -1;
  }
  dwscan_bitmap bm;
  int empty = 0;
  int err = render(f, gid, dx, &bm, &empty, NULL);
  if (err) {
    return err;
  }
  for (int32_t r = 0; r < box->height; r++) {
    memset(dst + (size_t)r * row_bytes, 0, (size_t)box->width);
  }
  if (empty) {
    return 0;
  }

  int32_t left, top, w, h;
  dwscan_pixel_box(&bm, f->sx, f->sy, &left, &top, &w, &h);
  uint16_t* counts = (uint16_t*)malloc(sizeof(uint16_t) * (size_t)w * (size_t)h);
  if (!counts) {
    dwscan_free(&bm);
    return -1;
  }
  err = dwscan_coverage(&bm, f->sx, f->sy, counts);
  dwscan_free(&bm);
  if (err) {
    free(counts);
    return err;
  }

  /* The alpha texture holds round(255 * samples on / samples per pixel),
   * halves up: 16 samples give 0 16 32 .. 128 143 .. 239 255. */
  const int samples = f->sx * f->sy;
  for (int32_t r = 0; r < h; r++) {
    int32_t y = -top + r - box->top;
    if (y < 0 || y >= box->height) {
      continue;
    }
    for (int32_t c = 0; c < w; c++) {
      int32_t x = left + c - box->left;
      if (x < 0 || x >= box->width) {
        continue;
      }
      unsigned n = counts[(size_t)r * (size_t)w + (size_t)c];
      dst[(size_t)y * row_bytes + (size_t)x] =
          (uint8_t)((n * 255u + (unsigned)samples / 2) / (unsigned)samples);
    }
  }
  free(counts);
  return 0;
}
