#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${1:-https://moons-macbook-m2.local:8773}"
CERT_URL="${BASE_URL%/}/ca/root.crt"

tmpdir="$(mktemp -d /tmp/moonfruit-root-ca.XXXXXX)"
trap 'rm -rf "$tmpdir"' EXIT
cert_file="$tmpdir/root.crt"

echo "==> 正在下载根证书: $CERT_URL"
curl -fsSLk "$CERT_URL" -o "$cert_file"

echo "==> 证书信息:"
openssl x509 -in "$cert_file" -noout -subject -dates -fingerprint -sha256

echo "==> 正在导入到 macOS 系统钥匙串（需要管理员密码）..."
sudo security add-trusted-cert \
	-d -r trustRoot \
	-k /Library/Keychains/System.keychain \
	"$cert_file"

echo "==> 导入完成，现在可以无告警访问 $BASE_URL"
