#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
CADDYFILE_SRC="$SCRIPT_DIR/Caddyfile"
WWW_SRC="$SCRIPT_DIR/www"
LOCAL_WWW_SRC="$ENV_DIR/var/www"
CERT_DIR="$SCRIPT_DIR/cert"

BREW_PREFIX="${BREW_PREFIX:-$(brew --prefix 2>/dev/null || echo /opt/homebrew)}"
CADDYFILE_DST="$BREW_PREFIX/etc/Caddyfile"
WWW_DST="$BREW_PREFIX/etc/caddy/www"
LOCAL_WWW_DST="$BREW_PREFIX/etc/caddy/local"
CADDY_DATA_DIR="${CADDY_DATA_DIR:-$BREW_PREFIX/var/lib/caddy}"
PKI_DIR="$CADDY_DATA_DIR/pki/authorities/local"

usage() {
	cat <<EOF
Usage: $(basename "$0") [command] [options]

Commands:
  install (default)  创建 Caddyfile 与站点目录软链接并导入 Root CA 到 Caddy 运行时目录
  link               仅创建 Caddyfile 与站点目录的 Homebrew 软链接
  import             仅将 $CERT_DIR 下的 Root CA 解密并导入到 Caddy 运行时目录
  export             从 Caddy 运行时目录导出 Root CA 并用 sops 加密私钥到 $CERT_DIR
  trust              将 Root CA ($CERT_DIR/root.crt) 导入 macOS 系统钥匙串（需 sudo）

Options (仅 install 有效):
  --trust            同时导入 Root CA 到 macOS 系统钥匙串
  --restart          完成后通过 brew services restart caddy 重启服务
  -h, --help         显示帮助信息
EOF
}

link_path() {
	local src="$1"
	local dst="$2"

	if [[ ! -e "$src" ]]; then
		echo "missing source: $src" >&2
		exit 1
	fi

	mkdir -p "$(dirname "$dst")"

	if [[ -L "$dst" && "$(readlink "$dst")" == "$src" ]]; then
		echo "symlink ok: $dst -> $src"
		return
	fi

	if [[ -e "$dst" || -L "$dst" ]]; then
		local backup
		backup="${dst}.bak.$(date +%Y%m%d%H%M%S)"
		mv "$dst" "$backup"
		echo "backed up existing path to: $backup"
	fi

	ln -s "$src" "$dst"
	echo "linked: $dst -> $src"
}

cmd_link() {
	link_path "$CADDYFILE_SRC" "$CADDYFILE_DST"
	link_path "$WWW_SRC" "$WWW_DST"
	link_path "$LOCAL_WWW_SRC" "$LOCAL_WWW_DST"
}

cmd_import() {
	if [[ ! -f "$CERT_DIR/root.crt" || ! -f "$CERT_DIR/root.key" ]]; then
		echo "missing Root CA files in $CERT_DIR" >&2
		exit 1
	fi

	mkdir -p "$PKI_DIR"
	chmod 700 "$CADDY_DATA_DIR" "$CADDY_DATA_DIR/pki" "$CADDY_DATA_DIR/pki/authorities" "$PKI_DIR"

	cp "$CERT_DIR/root.crt" "$PKI_DIR/root.crt"
	chmod 600 "$PKI_DIR/root.crt"

	local tmp
	tmp="$(mktemp "$PKI_DIR/root.key.tmp.XXXXXX")"
	trap 'rm -f "$tmp"' RETURN
	sops decrypt --input-type binary --output-type binary "$CERT_DIR/root.key" > "$tmp"
	chmod 600 "$tmp"
	mv "$tmp" "$PKI_DIR/root.key"
	trap - RETURN

	echo "imported Root CA to: $PKI_DIR"
}

cmd_export() {
	if [[ ! -f "$PKI_DIR/root.crt" || ! -f "$PKI_DIR/root.key" ]]; then
		echo "missing runtime Root CA in $PKI_DIR" >&2
		exit 1
	fi

	mkdir -p "$CERT_DIR"
	cp "$PKI_DIR/root.crt" "$CERT_DIR/root.crt"
	chmod 644 "$CERT_DIR/root.crt"
	echo "exported: $CERT_DIR/root.crt"

	local dst="$CERT_DIR/root.key"
	local tmp
	tmp="$(mktemp "${dst}.tmp.XXXXXX")"
	trap 'rm -f "$tmp"' RETURN
	sops encrypt \
		--input-type binary \
		--output-type binary \
		--filename-override "$dst" \
		"$PKI_DIR/root.key" > "$tmp"
	chmod 600 "$tmp"
	mv "$tmp" "$dst"
	trap - RETURN
	echo "encrypted (sops): $dst"
}

cmd_trust() {
	if [[ ! -f "$CERT_DIR/root.crt" ]]; then
		echo "missing Root CA cert: $CERT_DIR/root.crt" >&2
		exit 1
	fi

	sudo security add-trusted-cert \
		-d -r trustRoot \
		-k /Library/Keychains/System.keychain \
		"$CERT_DIR/root.crt"
	echo "trusted Root CA in macOS System Keychain: $CERT_DIR/root.crt"
}

cmd_install() {
	local do_trust=false
	local do_restart=false

	while [[ $# -gt 0 ]]; do
		case "$1" in
			--trust) do_trust=true ;;
			--restart) do_restart=true ;;
			-h|--help) usage; exit 0 ;;
			*)
				echo "unknown option: $1" >&2
				usage >&2
				exit 1
				;;
		esac
		shift
	done

	cmd_link
	cmd_import

	if [[ "$do_trust" == true ]]; then
		cmd_trust
	else
		echo "hint: 如需让本机信任该 CA，请运行: $0 trust"
	fi

	if [[ "$do_restart" == true ]]; then
		brew services restart caddy
	else
		echo "hint: 启动或重启服务请运行: brew services restart caddy"
	fi
}

case "${1:-install}" in
	install)
		shift || true
		cmd_install "$@"
		;;
	--trust|--restart)
		cmd_install "$@"
		;;
	link) cmd_link ;;
	import) cmd_import ;;
	export) cmd_export ;;
	trust) cmd_trust ;;
	-h|--help) usage ;;
	*)
		echo "unknown command: $1" >&2
		usage >&2
		exit 1
		;;
esac
