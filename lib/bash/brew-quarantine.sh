#!/usr/bin/env bash
# 由 bin/brew 加载，沿用其 PREFIX、brew 和 NOQUARANTINE。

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
            # .app 的链接方向相反。-s 避免递归时跟随包内的外部链接。
            [[ -L $source && -d $target && $target == /*.app &&
                $(/bin/realpath "$source") == "$target" ]] || return 1
            printf '%s\n' "$target"
            ;;
        *) return 1 ;;
        esac
    done <<<"$targets"
}

brew-approve-cask() {
    local name=$1 kind=$2 paths path flags=-ds
    # 所有产物都核对通过后再修改，避免多命令 Cask 只验证一部分。
    paths=$(brew-cask-targets "$name" "$kind") || return 1
    [[ $kind == app ]] && flags=-drs
    while IFS= read -r path; do
        /usr/bin/xattr -p com.apple.quarantine "$path" &>/dev/null || continue
        /usr/bin/xattr "$flags" com.apple.quarantine "$path" || return 1
        echo "==> Removed quarantine for $name ($path)" >&2
    done <<<"$paths"
}

brew-with-cask-approval() {
    local name current
    local -A before=()
    for name in "${!NOQUARANTINE[@]}"; do
        before[$name]=$(brew-cask-install-id "$name")
    done

    # shellcheck disable=SC2154 # bin/brew 已选定是否使用代理。
    "${brew[@]}" "$@" || return $?

    for name in "${!NOQUARANTINE[@]}"; do
        current=$(brew-cask-install-id "$name")
        [[ -n $current && $current != "${before[$name]}" ]] || continue
        brew-approve-cask "$name" "${NOQUARANTINE[$name]}" ||
            echo "Warning: Could not verify or remove quarantine for $name" >&2
    done
    return 0
}
