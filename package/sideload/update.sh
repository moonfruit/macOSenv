#!/usr/bin/env bash
set -euo pipefail

dir=$(cd "$(dirname "$0")" && pwd)
config="$dir/../../../xcode/Playboy2/release.conf"
options=(-d Moons-iPhone --swipt)
base=
playboy_source=
# 只取发布配置中的公网地址，不执行配置文件，也不将私人源地址提交到仓库。
if [[ -r $config ]]; then
    base=$(sed -n 's/^BASE_URL=//p' "$config")
fi
if [[ $base == https://* ]]; then
    playboy_source="${base%/}/source.json"
else
    echo "警告：未配置 Playboy2 发布源，仅使用本地 IPA 续签。" >&2
fi
options+=(
    --target Playboy2 com.github.moonfruit.Playboy2 "$playboy_source"
    --target "Screen Sharing" io.nekohasekai.screensharing "https://github.com/nekohasekai/open-screen-sharing/releases/latest/download/altstore.json"
)

# 根 update.sh 在子脚本失败时会退出。侧载失败需明确告警，继续其余更新。
if ! /opt/homebrew/bin/python3 "$dir/sideload.py" "${options[@]}" "$@"; then
    echo "警告：iPhone 侧载更新未全部完成，请检查上面的错误。" >&2
fi
echo
