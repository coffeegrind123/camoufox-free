"""The bundled Mesa serves a display-less headless browser's WebGL.

    LD_LIBRARY_PATH=<bundle>/lib LIBGL_DRIVERS_PATH=<bundle>/lib/dri \
        python3 browser/mesa/egl-headless-check.py

Replays what `gfxtest glx -e` (headless-software-webgl.patch) asks of EGL:
the surfaceless platform with software forced, eglChooseConfig for 8-bit RGB
pbuffers with no EGL_RENDERABLE_TYPE (so EGL's default, the OpenGL ES 1 bit),
then a desktop GL 3 context made current without a surface. A bundle built
without GLES1 offered no config matching that default: gfxtest then passed an
unset config, eglCreateContext failed, and headless WebGL was blocked
("Exhausted GL driver options").
"""

import ctypes
import os
import sys

EGL_RED_SIZE, EGL_GREEN_SIZE, EGL_BLUE_SIZE = 0x3024, 0x3023, 0x3022
EGL_SURFACE_TYPE, EGL_PBUFFER_BIT = 0x3033, 0x0001
EGL_NONE = 0x3038
EGL_OPENGL_API = 0x30A2
EGL_CONTEXT_MAJOR_VERSION = 0x3098
EGL_VENDOR = 0x3053


def main():
    os.environ.pop("DISPLAY", None)
    os.environ.pop("WAYLAND_DISPLAY", None)
    # gfxtest's own settings for a display-less probe. A host's GALLIUM_DRIVER
    # (d3d12 under WSL) names a driver the bundle does not have.
    os.environ["EGL_PLATFORM"] = "surfaceless"
    os.environ["LIBGL_ALWAYS_SOFTWARE"] = "1"
    os.environ.pop("GALLIUM_DRIVER", None)

    egl = ctypes.CDLL("libEGL.so.1")
    ptr = ctypes.c_void_p
    egl.eglGetDisplay.restype = ptr
    egl.eglCreateContext.restype = ptr
    egl.eglQueryString.restype = ctypes.c_char_p

    failures = []
    display = egl.eglGetDisplay(ptr(0))
    if not display or not egl.eglInitialize(ptr(display), None, None):
        print(f"FAIL eglInitialize on surfaceless: error {egl.eglGetError():#x}")
        return 1
    print("vendor:", egl.eglQueryString(ptr(display), EGL_VENDOR))

    attribs = (ctypes.c_int * 9)(EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8,
                                 EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_NONE)
    config, count = ptr(), ctypes.c_int()
    egl.eglChooseConfig(ptr(display), attribs, ctypes.byref(config), 1, ctypes.byref(count))
    print("RGB8 pbuffer configs with the default renderable type:", count.value)
    if count.value < 1:
        failures.append("no RGB8 pbuffer config for EGL's default renderable type (GLES1 not built?)")
    else:
        egl.eglBindAPI(EGL_OPENGL_API)
        context_attribs = (ctypes.c_int * 3)(EGL_CONTEXT_MAJOR_VERSION, 3, EGL_NONE)
        context = egl.eglCreateContext(ptr(display), config, ptr(0), context_attribs)
        if not context:
            failures.append(f"eglCreateContext (desktop GL 3): error {egl.eglGetError():#x}")
        elif not egl.eglMakeCurrent(ptr(display), ptr(0), ptr(0), ptr(context)):
            failures.append(f"eglMakeCurrent without a surface: error {egl.eglGetError():#x}")
    egl.eglTerminate(ptr(display))

    for failure in failures:
        print("FAIL", failure)
    print("FAIL" if failures else "PASS")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
