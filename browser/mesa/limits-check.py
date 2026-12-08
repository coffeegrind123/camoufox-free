"""The bundled llvmpipe reports the viewport and point limits recorded devices
take, with surfaces still at its 16K.

    LD_LIBRARY_PATH=<bundle>/lib LIBGL_DRIVERS_PATH=<bundle>/lib/dri \
        python3 browser/mesa/limits-check.py

Firefox on Linux x86_64 renders WebGL through desktop GL on EGL, so the values
are read the same way: a surfaceless desktop GL 3 context, software forced
(as egl-headless-check.py sets it up). Stock llvmpipe reads 16384 and [1, 256]
here; llvmpipe-viewport-point-limits.patch raises them to 32768 and [1, 8191].
"""

import ctypes
import os
import sys

EGL_SURFACE_TYPE, EGL_PBUFFER_BIT = 0x3033, 0x0001
EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT = 0x3040, 0x0008
EGL_NONE = 0x3038
EGL_OPENGL_API = 0x30A2
EGL_CONTEXT_MAJOR_VERSION = 0x3098
GL_RENDERER = 0x1F01

# name: (GL enum, values read, expected)
EXPECTED = {
    "GL_MAX_VIEWPORT_DIMS": (0x0D3A, 2, [32768, 32768]),
    "GL_ALIASED_POINT_SIZE_RANGE": (0x846D, 2, [1.0, 8191.0]),
    "GL_POINT_SIZE_RANGE": (0x0B12, 2, [1.0, 8191.0]),
    "GL_MAX_TEXTURE_SIZE": (0x0D33, 1, [16384]),
    "GL_MAX_RENDERBUFFER_SIZE": (0x84E8, 1, [16384]),
    "GL_MAX_FRAMEBUFFER_WIDTH": (0x9315, 1, [16384]),
    "GL_MAX_FRAMEBUFFER_HEIGHT": (0x9316, 1, [16384]),
}
FLOATS = {"GL_ALIASED_POINT_SIZE_RANGE", "GL_POINT_SIZE_RANGE"}


def main():
    os.environ.pop("DISPLAY", None)
    os.environ.pop("WAYLAND_DISPLAY", None)
    os.environ["EGL_PLATFORM"] = "surfaceless"
    os.environ["LIBGL_ALWAYS_SOFTWARE"] = "1"
    os.environ.pop("GALLIUM_DRIVER", None)

    egl = ctypes.CDLL("libEGL.so.1")
    ptr = ctypes.c_void_p
    egl.eglGetDisplay.restype = ptr
    egl.eglCreateContext.restype = ptr
    egl.eglGetProcAddress.restype = ptr
    egl.eglGetProcAddress.argtypes = [ctypes.c_char_p]

    display = egl.eglGetDisplay(ptr(0))
    if not display or not egl.eglInitialize(ptr(display), None, None):
        print(f"FAIL eglInitialize on surfaceless: error {egl.eglGetError():#x}")
        return 1
    attribs = (ctypes.c_int * 5)(EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_NONE)
    config, count = ptr(), ctypes.c_int()
    egl.eglChooseConfig(ptr(display), attribs, ctypes.byref(config), 1, ctypes.byref(count))
    egl.eglBindAPI(EGL_OPENGL_API)
    context = egl.eglCreateContext(ptr(display), config, ptr(0), (ctypes.c_int * 3)(EGL_CONTEXT_MAJOR_VERSION, 3, EGL_NONE))
    if count.value < 1 or not context or not egl.eglMakeCurrent(ptr(display), ptr(0), ptr(0), ptr(context)):
        print(f"FAIL no current desktop GL 3 context: error {egl.eglGetError():#x}")
        return 1

    def gl(name, restype, *argtypes):
        address = egl.eglGetProcAddress(name.encode())
        return ctypes.CFUNCTYPE(restype, *argtypes)(address)

    get_string = gl("glGetString", ctypes.c_char_p, ctypes.c_uint)
    get_integerv = gl("glGetIntegerv", None, ctypes.c_uint, ctypes.POINTER(ctypes.c_int))
    get_floatv = gl("glGetFloatv", None, ctypes.c_uint, ctypes.POINTER(ctypes.c_float))
    get_error = gl("glGetError", ctypes.c_uint)
    print("renderer:", get_string(GL_RENDERER))

    failures = []
    for name, (pname, n, want) in EXPECTED.items():
        if name in FLOATS:
            buf = (ctypes.c_float * 2)()
            get_floatv(pname, buf)
        else:
            buf = (ctypes.c_int * 2)()
            get_integerv(pname, buf)
        got = list(buf)[:n]
        error = get_error()
        ok = got == want and error == 0
        print(f"  [{'ok  ' if ok else 'FAIL'}] {name}: {got}" + ("" if ok else f" (expected {want}, GL error {error:#x})"))
        if not ok:
            failures.append(name)
    egl.eglTerminate(ptr(display))

    print("FAIL" if failures else "PASS")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
