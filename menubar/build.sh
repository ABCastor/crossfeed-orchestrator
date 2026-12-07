#!/usr/bin/env bash
# Build Crossfeed: an ad-hoc signed Crossfeed.app (Swift, SwiftPM, no Xcode project) on macOS, or the
# static Go tray and an optional GTK4/WebKitGTK panel helper on Linux. Everything goes under the one
# absolute output directory, including SwiftPM's scratch and cache folders.
set -euo pipefail
if [[ $# != 1 || $1 != /* ]]; then
  echo 'Usage: bash menubar/build.sh /absolute/output-directory' >&2; exit 2
fi
out=$1
platform=$(uname -s)
here=$(cd -- "$(dirname -- "$0")" && pwd)
mkdir -p -- "$out"
case "$platform" in
  Linux)
    cd -- "$here"
    CGO_ENABLED=0 GOTOOLCHAIN=local go build -trimpath -mod=readonly -o "$out/Crossfeed" .
    ln -sfn Crossfeed "$out/crossfeed-panel-widget"
    printf '%s\n' "$out/Crossfeed" "$out/crossfeed-panel-widget"
    if [[ ${BUILD_WIDGET:-0} == 1 ]]; then
      make -C linux-widget OUT="$out/crossfeed-widget" >&2
      printf '%s\n' "$out/crossfeed-widget"
    fi
    ;;
  Darwin)
    app="$out/Crossfeed.app"
    export CLANG_MODULE_CACHE_PATH="$out/cache/clang"
    scratch=(--scratch-path "$out/swiftpm" --cache-path "$out/cache/swiftpm" --disable-sandbox)
    cd -- "$here/mac"
    swift build -c release --product Crossfeed "${scratch[@]}" >&2
    bin=$(swift build -c release --product Crossfeed "${scratch[@]}" --show-bin-path)/Crossfeed
    [[ -x $bin ]] || { echo "SwiftPM did not produce $bin" >&2; exit 1; }
    staged="$out/Crossfeed.staging.app"
    rm -rf -- "$staged"
    mkdir -p -- "$staged/Contents/MacOS" "$staged/Contents/Resources/Fonts" "$staged/Contents/Resources/ProviderLogos"
    cp -- "$bin" "$staged/Contents/MacOS/Crossfeed"
    cp -- "$here/Info.plist" "$staged/Contents/Info.plist"
    cp -- Resources/Fonts/*.ttf Resources/Fonts/OFL-*.txt "$staged/Contents/Resources/Fonts/"
    cp -- Resources/ProviderLogos/*.svg Resources/ProviderLogos/antigravity-color.png Resources/ProviderLogos/LICENSE-lobe-icons.txt "$staged/Contents/Resources/ProviderLogos/"
    cp -- THIRD_PARTY_NOTICES.md "$staged/Contents/Resources/"
    cp -- Resources/AppIcon.icns "$staged/Contents/Resources/CrossfeedGauge.icns"
    /usr/bin/plutil -lint "$staged/Contents/Info.plist" >&2
    /usr/bin/codesign --force --sign - --identifier org.crossfeed.tray "$staged" >&2
    /usr/bin/codesign --verify --strict "$staged" >&2
    rm -rf -- "$app"
    mv -- "$staged" "$app"
    /usr/bin/codesign --verify --strict "$app" >&2
    printf '%s\n' "$app/Contents/MacOS/Crossfeed"
    ;;
  *) echo 'Crossfeed requires macOS or Linux.' >&2; exit 2 ;;
esac
