#!/bin/sh
# Builds "dist/Plugin Migrator.app". Needs Rust (rustup), Xcode's command line tools and uv.
set -e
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
