#!/usr/bin/env bash
# 只在临时前缀中模拟 Homebrew，使用真实的软链接和 macOS 隔离属性。
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
tmp=$(cd "$tmp" && pwd -P)
export prefix="$tmp/homebrew" PROXY_ENABLED=1
mkdir -p "$prefix/bin" "$tmp/bin" "$tmp/Applications"
ln -s "$repo/lib" "$tmp/lib"
wrapper="$tmp/bin/brew"
sed -e "s|readonly PREFIX=/opt/homebrew|readonly PREFIX=$prefix|" \
    -e "/^readonly -A AUTO_APPROVE_CASKS=(/a\
    ['moonfruit/tap/demo']=app" "$repo/bin/brew" >"$wrapper"

cat >"$prefix/bin/brew" <<'EOF'
#!/usr/bin/env bash
set -eu
if [[ $1 == info ]]; then
    [[ $2 == --cask && $3 == --json=v2 ]]
    jq -s '{casks: .}' "$prefix"/info-*.json
    exit
fi
printf '%s\n' "$*"
for token in ${INSTALL_TOKENS:-}; do
    metadata="$prefix/Caskroom/$token/.metadata"
    mkdir -p "$metadata/1.0/$STAMP/Casks"
    echo '{}' > "$metadata/1.0/$STAMP/Casks/$token.json"
    cp "$prefix/receipt-$token.json" "$metadata/INSTALL_RECEIPT.json"
done
exit "${BREW_EXIT:-0}"
EOF
chmod +x "$wrapper" "$prefix/bin/brew"

pending='0181;6b24d705;Homebrew Cask;12345678-1234-5678-9ABC-123456789ABC'
approved='01c1;6b24d705;Homebrew Cask;12345678-1234-5678-9ABC-123456789ABC'
quarantine() {
    /usr/bin/xattr -w com.apple.quarantine "$pending" "$@"
}
expect() {
    local actual
    [[ -e $2 ]] || {
        echo "missing $2"; exit 1
    }
    actual=$(/usr/bin/xattr -p com.apple.quarantine "$2" 2>/dev/null) || actual=absent
    [[ $actual == "$1" ]] || {
        echo "$2 expected $1, got $actual"; exit 1
    }
}
fixture() {
    local token=$1 artifacts=$2
    jq -n --arg token "$token" --argjson artifacts "$artifacts" '{
        tap:"moonfruit/tap", token:$token, version:"1.0", installed:"1.0",
        sha256:("a"*64), artifacts:$artifacts
    }' >"$prefix/info-$token.json"
    jq '{source:{tap,version}, uninstall_artifacts:[.artifacts[]|del(.target)]}' \
        "$prefix/info-$token.json" >"$prefix/receipt-$token.json"
}
for token in rar gmcurl hclient-cli lemminx other demo; do mkdir -p "$prefix/Caskroom/$token/1.0"; done
bin="$prefix/bin"
rar="$prefix/Caskroom/rar/1.0/rar"
mkdir -p "$rar"
for name in rar unrar; do
    touch "$rar/$name"
    ln -s "$rar/$name" "$bin/$name"
done
fixture rar '[{"binary":["rar/rar"],"target":"'"$bin"'/rar"},{"binary":["rar/unrar"],"target":"'"$bin"'/unrar"}]'
for name in gmcurl hclient-cli lemminx other; do
    touch "$prefix/Caskroom/$name/1.0/$name-arm64"
    ln -s "$prefix/Caskroom/$name/1.0/$name-arm64" "$bin/$name"
    fixture "$name" "[{\"binary\":[\"$name-arm64\",{\"target\":\"$name\"}],\"target\":\"$bin/$name\"}]"
done
chmod +x "$bin"/{rar,unrar,gmcurl,hclient-cli,lemminx,other}
quarantine "$bin"/{rar,unrar,gmcurl,hclient-cli,lemminx,other}
/usr/bin/xattr -w com.apple.quarantine '0381;12345678;;' "$bin/unrar"
/usr/bin/xattr -w test.preserved yes "$bin/rar"
STAMP=001 INSTALL_TOKENS=gmcurl "$prefix/bin/brew" install gmcurl >/dev/null

# 全量升级只处理新安装的白名单目标，保留其他扩展属性和 brew 的标准输出。
out=$(STAMP=002 INSTALL_TOKENS='rar hclient-cli lemminx other' "$wrapper" upgrade --yes)
[[ $out == 'upgrade --yes' ]]
expect "$approved" "$bin/rar"
expect '03c1;12345678;;' "$bin/unrar"
expect "$approved" "$bin/hclient-cli"
expect "$approved" "$bin/lemminx"
expect "$pending" "$bin/gmcurl"
expect "$pending" "$bin/other"
[[ $(/usr/bin/xattr -p test.preserved "$bin/rar") == yes ]]

out=$(STAMP=003 INSTALL_TOKENS=gmcurl "$wrapper" reinstall --cask gmcurl, and '✔')
[[ $out == 'reinstall --cask gmcurl' ]]
expect "$approved" "$bin/gmcurl"

# 不改写已批准的值，不为没有隔离属性的文件添加标记，遇到格式异常保留原值。
/usr/bin/xattr -w com.apple.quarantine '01C1;12345678;Already Approved;' "$bin/rar"
/usr/bin/xattr -d com.apple.quarantine "$bin/unrar"
/usr/bin/xattr -w com.apple.quarantine 'invalid;12345678;unknown;' "$bin/hclient-cli"
STAMP=003a INSTALL_TOKENS='rar hclient-cli' "$wrapper" reinstall --cask rar hclient-cli
expect '01C1;12345678;Already Approved;' "$bin/rar"
expect absent "$bin/unrar"
expect 'invalid;12345678;unknown;' "$bin/hclient-cli"

# 失败、预览、收编已有文件、校验缺失及同名其他 tap 都不能放行。
quarantine "$bin/gmcurl"
status=0
STAMP=004 INSTALL_TOKENS=gmcurl BREW_EXIT=17 "$wrapper" install gmcurl || status=$?
[[ $status == 17 ]]
expect "$pending" "$bin/gmcurl"
for flag in --dry-run --adopt; do
    STAMP="005$flag" INSTALL_TOKENS=gmcurl "$wrapper" install "$flag" gmcurl
    expect "$pending" "$bin/gmcurl"
done
sed -i.bak 's/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/no_check/' "$prefix/info-gmcurl.json"
STAMP=006 INSTALL_TOKENS=gmcurl "$wrapper" install gmcurl
expect "$pending" "$bin/gmcurl"
mv "$prefix/info-gmcurl.json.bak" "$prefix/info-gmcurl.json"
sed -i.bak 's|moonfruit/tap|other/tap|' "$prefix/receipt-gmcurl.json"
STAMP=007 INSTALL_TOKENS=gmcurl "$wrapper" upgrade gmcurl
expect "$pending" "$bin/gmcurl"

# 一项链接异常时整个 Cask 都跳过，不能先放行第一项。
touch "$tmp/outside"
quarantine "$tmp/outside" "$bin/rar"
ln -sfn "$tmp/outside" "$bin/unrar"
STAMP=008 INSTALL_TOKENS=rar "$wrapper" install rar
expect "$pending" "$tmp/outside"
expect "$pending" "$bin/rar"

# 仅测试中启用带空格且重命名的 .app。
app="$tmp/Applications/Demo App.app"
mkdir -p "$app/Contents"
touch "$app/Contents/inner"
ln -s "$tmp/outside" "$app/Contents/link"
ln "$tmp/outside" "$app/Contents/hard link"
ln -s "$app" "$prefix/Caskroom/demo/1.0/Demo.app"
quarantine "$app"
/usr/bin/xattr -w com.apple.quarantine '00000081;12345678;Helper;' "$app/Contents/inner"
fixture demo "[{\"app\":[\"Demo.app\",{\"target\":\"Demo App.app\"}],\"target\":\"$app\"}]"
STAMP=009 INSTALL_TOKENS=demo "$wrapper" install --cask demo
expect "$approved" "$app"
expect '000000c1;12345678;Helper;' "$app/Contents/inner"
expect absent "$app/Contents"
expect "$pending" "$tmp/outside"
echo 'brew wrapper tests passed'
