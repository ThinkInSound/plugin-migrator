#!/bin/sh
# Builds "dist/Plugin Migrator.app" and "dist/Plugin-Migrator-<version>-macos-<arch>.zip". Needs Rust (rustup), Xcode's command line tools and uv.
set -e
version=${1:-0.1.0-beta}
cd "$(dirname "$0")"
rustup target add aarch64-apple-darwin x86_64-apple-darwin
# Rust's standard library records its source paths; keep the builder's user name out of the helper.
(cd probe && CARGO_ENCODED_RUSTFLAGS="--remap-path-prefix=$HOME=~" cargo mac)
mkdir -p build/helpers
cp probe/target/aarch64-apple-darwin/release/vst3probe build/helpers/vst3probe-arm64
cp probe/target/x86_64-apple-darwin/release/vst3probe build/helpers/vst3probe-x86_64
# uv's Python brings its own current Tk; the one in macOS is outdated and Homebrew's has none.
uv run --no-project --python 3.13 --managed-python --with pyinstaller pyinstaller --noconfirm --clean --windowed \
    --name "Plugin Migrator" --osx-bundle-identifier local.pluginmigrator \
    --specpath build --workpath build/work --distpath dist \
    --add-binary "$PWD/build/helpers/vst3probe-arm64:." --add-binary "$PWD/build/helpers/vst3probe-x86_64:." \
    "Plugin Migrator.pyw"
rm -rf "dist/Plugin Migrator"  # the same app without its bundle
# ditto keeps the app's symlinks and signature intact.
stage="build/zip/Plugin Migrator"
rm -rf build/zip
mkdir -p "$stage"
ditto "dist/Plugin Migrator.app" "$stage/Plugin Migrator.app"
cp LICENSE "$stage/"
cp "docs/Read me first (Mac).txt" "$stage/Read me first.txt"
ditto -c -k --norsrc --noextattr --keepParent "$stage" "dist/Plugin-Migrator-$version-macos-$(uname -m).zip"
