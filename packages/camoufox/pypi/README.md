# camoufox: Camoucat under its old name

Camoufox was renamed Camoucat. This package keeps `import camoufox` and the
`camoufox` command working, as the same launcher (`camoucore.camoufox`), with
no warning. New code should use `camoucat`.

This fork publishes no packages. Install the `camoucat` wrapper first, then
this package, both from the same commit:

```sh
pip install "camoucat[geoip] @ git+https://github.com/coffeegrind123/camoucat-pro-free.git@<commit>"
pip install "camoufox @ git+https://github.com/coffeegrind123/camoucat-pro-free.git@<commit>#subdirectory=camoufox"
```

It depends on `camoucat` at a version only this fork's wrapper carries, so
without the wrapper installed pip stops rather than fetching upstream's.

Source: [coffeegrind123/camoucat-pro-free](https://github.com/coffeegrind123/camoucat-pro-free)
