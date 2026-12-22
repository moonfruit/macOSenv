#!/usr/bin/env bash
# 由 bin/brew 加载，沿用其 PREFIX、brew 和 AUTO_APPROVE_CASKS。

brew-cask-install-id() {
    # 同版本 reinstall 也会重建 .metadata/<version>/<timestamp>/Casks。
    local token=${1##*/} file
    for file in "$PREFIX/Caskroom/$token/.metadata/"*/*/Casks/"$token".{json,rb}; do
        if [[ -f $file ]]; then printf '%s\n' "$file"; fi
    done
}

brew-cask-targets() {
    local name=$1 kind=$2 root="$PREFIX/Caskroom/${1##*/}"
    local receipt="$root/.metadata/INSTALL_RECEIPT.json" info targets
    [[ -f $receipt ]] || return 1
    info=$(HOMEBREW_NO_AUTO_UPDATE=1 "$PREFIX/bin/brew" info --cask --json=v2 "$name") || return 1

    # 安装收据记录实际的 tap、版本和产物，但不含 SHA256。仅接受具有固定
    # 校验和且与收据一致的定义，借助 brew 解析重命名和自定义安装位置。
    targets=$(jq -er --arg name "$name" --arg kind "$kind" --slurpfile receipt "$receipt" '
        $receipt[0] as $r | .casks[]
        | select(.tap + "/" + .token == $name and .tap == $r.source.tap)
        | select(.version == $r.source.version and .installed == .version)
        | select(.sha256 | strings | test("^[0-9a-fA-F]{64}$"))
        | select([.artifacts[] | .[$kind] // empty] == [$r.uninstall_artifacts[] | .[$kind] // empty])
        | .version as $version | .artifacts[] | select(.[$kind])
        | [$version, .[$kind][0], .target] | @tsv
    ' <<<"$info") || return 1

    local version relative target source
    while IFS=$'\t' read -r version relative target; do
        [[ -n $version && $version != */* && $version != . && $version != .. &&
            -n $relative && $relative != /* && /$relative/ != */../* ]] || return 1
        source="$root/$version/$relative"
        case $kind in
        binary)
            # bin 中的链接必须仍然指向本次安装的普通文件。
            [[ $target == "$PREFIX/bin/"* && -L $target && -f $source && -x $source &&
                $(/bin/realpath "$target") == "$source" && $(/usr/bin/stat -f %l "$source") == 1 ]] || return 1
            printf '%s\n' "$source"
            ;;
        app)
            # .app 的链接方向相反，Caskroom 中的链接指向安装位置。
            [[ -L $source && -d $target && $target == /*.app &&
                $(/bin/realpath "$source") == "$target" ]] || return 1
            printf '%s\n' "$target"
            ;;
        *) return 1 ;;
        esac
    done <<<"$targets"
}

brew-approve-file() {
    # 与 Homebrew Cask::Quarantine 一致，只修改首字段中的用户批准位。
    local -r USER_APPROVED_FLAG=0x0040
    local path=$1 value flags approved
    value=$(/usr/bin/xattr -ps com.apple.quarantine "$path" 2>/dev/null) || return 0
    flags=${value%%;*}
    [[ $value == *';'* && $flags =~ ^[[:xdigit:]]{1,8}$ ]] || return 1
    ((16#$flags & USER_APPROVED_FLAG)) && return 0

    printf -v approved '%0*x' "${#flags}" "$((16#$flags | USER_APPROVED_FLAG))"
    /usr/bin/xattr -ws com.apple.quarantine "$approved;${value#*;}" "$path" || return 1
    if [[ -n ${2:-} ]]; then echo "==> Approved $2 ($path)" >&2; fi
}

brew-approve-cask() {
    local name=$1 kind=$2 paths path child
    # 所有产物都核对通过后再修改，避免多命令 Cask 只验证一部分。
    paths=$(brew-cask-targets "$name" "$kind") || return 1
    while IFS= read -r path; do
        brew-approve-file "$path" "$name" || return 1
        [[ $kind == app ]] || continue
        # 包内文件可能各自带有不同的来源信息，跳过符号链接和多重硬链接。
        while IFS= read -r -d '' child; do
            brew-approve-file "$child" || return 1
        done < <(/usr/bin/find -P "$path" -mindepth 1 \( -type d -o -type f -links 1 \) -print0)
    done <<<"$paths"
}

brew-with-cask-approval() {
    local name current
    local -A before=()
    for name in "${!AUTO_APPROVE_CASKS[@]}"; do
        before[$name]=$(brew-cask-install-id "$name")
    done

    # shellcheck disable=SC2154 # bin/brew 已选定是否使用代理。
    "${brew[@]}" "$@" || return $?

    for name in "${!AUTO_APPROVE_CASKS[@]}"; do
        current=$(brew-cask-install-id "$name")
        [[ -n $current && $current != "${before[$name]}" ]] || continue
        brew-approve-cask "$name" "${AUTO_APPROVE_CASKS[$name]}" ||
            echo "Warning: Could not verify or approve $name" >&2
    done
    return 0
}
