#!/usr/bin/env bash
# 在 DSM7.1 的旧 glibc 容器内编译 AVIF 扩展，保持 Pillow 与上游锁定版本一致。
set -euo pipefail
python=/opt/python/cp314-cp314/bin/python
export PATH="$(dirname "$python"):$PATH"
version="$(/work/venv/bin/python -c 'from importlib.metadata import version; print(version("pillow"))')"
work=/work/pillow-avif-build
mkdir -p "$work/source" "$work/wheels" "$work/repaired" /work/pillow-avif-overlay
"$python" -m pip install --disable-pip-version-check cmake ninja
curl -fsSL --retry 3 https://github.com/AOMediaCodec/libavif/archive/refs/tags/v1.3.0.tar.gz \
  | tar -xz -C "$work/source" --strip-components=1
cmake -S "$work/source" -B "$work/build" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$work/prefix" \
  -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_SHARED_LIBS=ON \
  -DAVIF_CODEC_AOM=LOCAL -DAVIF_LIBYUV=OFF -DAVIF_LIBSHARPYUV=OFF \
  -DAVIF_BUILD_APPS=OFF -DAVIF_BUILD_TESTS=OFF
cmake --build "$work/build" --parallel 2
cmake --install "$work/build"
export PKG_CONFIG_PATH="$work/prefix/lib64/pkgconfig:$work/prefix/lib/pkgconfig:${PKG_CONFIG_PATH:-}"
export CFLAGS="-I$work/prefix/include ${CFLAGS:-}"
export LDFLAGS="-L$work/prefix/lib64 -L$work/prefix/lib ${LDFLAGS:-}"
export LD_LIBRARY_PATH="$work/prefix/lib64:$work/prefix/lib:${LD_LIBRARY_PATH:-}"
"$python" -m pip wheel --no-deps --no-binary pillow --wheel-dir "$work/wheels" \
  --config-settings avif=enable "pillow==$version"
auditwheel repair --plat "manylinux_2_17_$(uname -m)" \
  --wheel-dir "$work/repaired" "$work/wheels/"*.whl
# 仅补充同版本的 AVIF 扩展和其私有依赖，不覆盖群晖工具链生成的其它 Pillow 模块。
"$python" - "$work/repaired" /work/pillow-avif-overlay <<'PY'
import sys, zipfile
from pathlib import Path
wheel, = Path(sys.argv[1]).glob('*.whl')
output = Path(sys.argv[2])
with zipfile.ZipFile(wheel) as archive:
    selected = [name for name in archive.namelist()
                if (name.startswith('PIL/_avif.') and name.endswith('.so'))
                or (name.startswith('pillow.libs/') and '.so' in name)]
    assert any(name.startswith('PIL/_avif.') for name in selected), 'AVIF 扩展未生成'
    for name in selected:
        archive.extract(name, output)
PY
cp -a /work/pillow-avif-overlay/. /work/venv/lib/python3.14/site-packages/
/work/venv/bin/python -c 'import io; from PIL import Image, _avif; b=io.BytesIO(); Image.new("RGB", (16,16), "red").save(b, format="AVIF"); b.seek(0); im=Image.open(b); im.load(); assert im.size==(16,16); print("Pillow AVIF encode/decode OK")'
