# Bundled OCR components

The original Tesseract executable and its runtime DLLs are distributed unchanged.
The installer and 7-Zip build tools are not shipped. Tesseract is invoked as a
separate local process, using the three bundled tessdata_fast language models.
This software is based in part on the work of the Independent JPEG Group.

Upstream binary source: https://github.com/tesseract-ocr/tesseract/releases/tag/5.5.3
Build packaging and dependency recipes: https://github.com/msys2/MINGW-packages
Model source: https://github.com/tesseract-ocr/tessdata_fast/tree/87416418657359cb625c412a48b6e1d6d41c29bd

The complete shipped binary list and hashes are in `tools/ocr/SOURCES.json`.
`dependencies/SOURCES.json` records the upstream URLs and hashes of the retained
license texts. These licenses cover Leptonica, libarchive, libb2, Brotli, bzip2,
curl, libdeflate, Expat, GCC runtimes (including the runtime exception), giflib,
libiconv, libidn2, gettext/libintl, JBIG-KIT, libjpeg-turbo, Lerc, LZ4, XZ,
OpenJPEG, libpng, libpsl, libssh2, libtiff, libunistring, libwebp,
MinGW-w64/winpthreads, Zstandard and zlib. Each component remains under its
respective upstream license; Tesseract's Apache-2.0 does not replace DLL licenses.
