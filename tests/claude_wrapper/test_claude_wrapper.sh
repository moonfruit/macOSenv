#!/usr/bin/env bash
# 验证 bin/claude 在不同入参/环境下的 profile 解析与 cmux 握手分支。
# 关键回归:cmux 回环到 env/bin/claude 时 basename 退化为 "claude",
# 必须靠 CLAUDE_PROFILE 透传保留原链接名(profile 名),不被默认改写覆盖。
set -euo pipefail

ENV_REPO=$(cd "$(dirname "$0")/../.." && pwd)
TESTDIR=$(mktemp -d "${TMPDIR:-/tmp}/claude-wrapper.XXXXXXXX")
trap 'rm -rf "$TESTDIR"' EXIT
unset CLAUDE CLAUDE_PROFILE CLAUDE_CODE_ENTRYPOINT CMUX_SURFACE_ID CCFIXER_URL CCFIXER_UPSTREAM
unset CMUX_PRESERVE_CLAUDE_AUTH_SELECTION_ENV CMUX_CLAUDE_WRAPPER_SHIM _CMUX_CLAUDE_WRAPPER

# ---- fixture: secrets ----
SECRETS=$TESTDIR/etc/secrets
mkdir -p "$SECRETS"
cat >"$SECRETS/claude.env" <<'EOF'
ANTHROPIC_API_KEY=default-key
EOF
cat >"$SECRETS/claude-mini.env" <<'EOF'
ANTHROPIC_API_KEY=mini-key
EOF
cat >"$SECRETS/claude-xiaomi.env" <<'EOF'
ANTHROPIC_API_KEY=xiaomi-key
EOF

# ---- fixture: stub sops(把 decrypt 当 cat,避免真实 sops 调用)----
BINS=$TESTDIR/bin
mkdir -p "$BINS"
cat >"$BINS/sops" <<'EOF'
#!/usr/bin/env bash
[[ "$1" == "decrypt" ]] && shift
exec cat "$@"
EOF
chmod +x "$BINS/sops"

# ---- fixture: 记录启动参数和测试用的 Profile ----
HB=$TESTDIR/opt/homebrew/bin
mkdir -p "$HB"
cat >"$HB/claude" <<'EOF'
#!/usr/bin/env bash
echo "API_KEY=${ANTHROPIC_API_KEY:-}"
echo "PROFILE=${CLAUDE_PROFILE:-}"
printf '%s\n' "$@" > "$ENV/arguments"
EOF
chmod +x "$HB/claude"

# ---- fixture: cmux wrapper 替身(看 CLAUDE_PROFILE 是不是带过来了)----
CMUX_STUB=$TESTDIR/cmux-stub
cat >"$CMUX_STUB" <<'EOF'
#!/usr/bin/env bash
# 不再 exec 下一跳,只看 CLAUDE_PROFILE 是不是对的
echo "CMUX_STUB_PROFILE=${CLAUDE_PROFILE:-}"
EOF
chmod +x "$CMUX_STUB"

# ---- fixture: 测试用的 bin/claude(复制后替换真实 Claude 路径)----
TEST_BIN=$BINS/claude
cp "$ENV_REPO/bin/claude" "$TEST_BIN"
chmod +x "$TEST_BIN"
sed -i.bak "s|/opt/homebrew/bin/claude|$HB/claude|g" "$TEST_BIN"
rm -f "$TEST_BIN.bak"

# 创建不同名字的链接供 basename 测试
ln -sf "$TEST_BIN" "$BINS/claude-mini"
ln -sf "$TEST_BIN" "$BINS/claude-xiaomi"

ln -s "$ENV_REPO/lib" "$TESTDIR/lib"
ln -s "$ENV_REPO/etc/claude" "$TESTDIR/etc/claude"
ln -s /usr/bin/true "$BINS/it2"
export PATH="$BINS:$PATH"
export ENV=$TESTDIR

PASS=0
FAIL=0
fail() {
    echo "  FAIL: $1"
    FAIL=$((FAIL + 1))
}
pass() {
    echo "  ok:   $1"
    PASS=$((PASS + 1))
}

# ---- 断言工具:验证 OUT 里 API_KEY 是期望值,PROFILE 是期望值 ----
assert_api_key() {
    local name="$1" out="$2" want="$3"
    if rg -Fxq "API_KEY=$want" <<<"$out"; then
        pass "$name: API_KEY=$want"
    else
        fail "$name: 期望 API_KEY=$want,实际:"
        printf '%s\n' "$out"
    fi
}
assert_profile() {
    local name="$1" out="$2" want="$3"
    # want 是 "(unset)" 表示 CLAUDE_PROFILE 应为空
    local want_pat
    if [[ $want == "(unset)" ]]; then
        want_pat='^PROFILE=$'
    else
        want_pat="^PROFILE=${want}$"
    fi
    if rg -q "$want_pat" <<<"$out"; then
        pass "$name: PROFILE=$want"
    else
        fail "$name: 期望 PROFILE=$want,实际:"
        printf '%s\n' "$out"
    fi
}

echo "=== A: 直接调用 claude 使用默认 Profile ==="
OUT=$("$TEST_BIN" -h 2>/dev/null)
assert_api_key "A" "$OUT" "default-key"
assert_profile "A" "$OUT" "(unset)"

echo
echo "=== B:非 cmux 内直接调 claude,父 shell 已 CLAUDE_PROFILE=claude-mini → 透传 ==="
OUT=$(CLAUDE_PROFILE=claude-mini "$TEST_BIN" -h 2>/dev/null)
assert_api_key "B" "$OUT" "mini-key"
assert_profile "B" "$OUT" "(unset)" # 直连分支主动 unset

echo
echo "=== C:非 cmux 内直接调 claude-xiaomi(链接名)→ 加载 xiaomi.env ==="
OUT=$("$BINS/claude-xiaomi" -h 2>/dev/null)
assert_api_key "C" "$OUT" "xiaomi-key"
assert_profile "C" "$OUT" "(unset)"

echo
echo "=== D:cmux 内调 claude-mini,第一跳(命中 cmux 握手,应回指 cmux stub) ==="
# stub 不再 exec 下一跳,只看 CLAUDE_PROFILE 是否透传(secrets 加载发生在第 1 跳之前)
OUT=$(CMUX_SURFACE_ID=surf-1 CMUX_CLAUDE_WRAPPER_SHIM="$CMUX_STUB" "$BINS/claude-mini" -h 2>/dev/null)
if rg -Fxq 'CMUX_STUB_PROFILE=claude-mini' <<<"$OUT"; then
    pass "D: 回指 cmux stub 时 CLAUDE_PROFILE=claude-mini 已透传"
else
    fail "D: 第一跳没把 CLAUDE_PROFILE 传给 cmux stub"
    printf '%s\n' "$OUT"
fi

echo
echo "=== E(关键回归):cmux 回环到 env/bin/claude(basename=claude,CLAUDE_PROFILE=claude-mini 已透传) ==="
# 模拟跳 3:被绝对路径调用 + 父进程已 export CLAUDE_PROFILE
OUT=$(CLAUDE_PROFILE=claude-mini "$TEST_BIN" -h 2>/dev/null)
assert_api_key "E" "$OUT" "mini-key" # 必须不被默认改写覆盖
assert_profile "E" "$OUT" "(unset)"  # 走直连分支,主动 unset

echo
echo "=== F: cmux 内调用默认 claude 无需回环 ==="
OUT=$(CMUX_SURFACE_ID=surf-1 CMUX_CLAUDE_WRAPPER_SHIM="$CMUX_STUB" "$TEST_BIN" -h 2>/dev/null)
assert_api_key "F" "$OUT" "default-key"
assert_profile "F" "$OUT" "(unset)"

echo
echo "=== 终端 Hook 只在交互模式注入，保留原有参数 ==="
assert_claude_args() {
    local name=$1
    shift
    if diff -u <(printf '%s\n' "$@") "$TESTDIR/arguments"; then
        pass "$name"
    else
        fail "$name"
    fi
}
run_terminal_claude() {
    # macOS script 给包装器提供真正的 PTY，参数由替身直接写入文件。
    : >"$TESTDIR/arguments"
    /usr/bin/script -q /dev/null "$TEST_BIN" "$@" </dev/null >/dev/null
}
ITERM=$ENV/etc/claude/plugins/iterm2-status
jq -e '.hooks | length == 10 and all(.[]; . == [{"hooks":[{"type":"command","command":"it2 handle-agent-hook"}]}])' "$ITERM/hooks/hooks.json" >/dev/null
jq -e '[.hooks[]?[]?.hooks[]?.command | select(test("handle-agent-hook|notification\\.sh"))] == []' "$ENV/etc/claude/settings.json" >/dev/null
REVIEW_ARGS=("检查当前修改" --append-system-prompt-file "review prompt" --settings "review settings.json")
TERM_PROGRAM=iTerm.app run_terminal_claude "${REVIEW_ARGS[@]}"
assert_claude_args "iTerm 代码审查只加载状态 Hook" --plugin-dir "$ITERM" "${REVIEW_ARGS[@]}"
TERM_PROGRAM=ghostty run_terminal_claude --resume
assert_claude_args "Ghostty 不加载终端 Hook" --resume
TERM_PROGRAM=vscode run_terminal_claude --resume
assert_claude_args "VS Code 不加载通知" --resume
TERM_PROGRAM=iTerm.app run_terminal_claude -p "非交互"
assert_claude_args "显式 -p" -p "非交互"
TERM_PROGRAM=iTerm.app CLAUDE_CODE_ENTRYPOINT=sdk-ts run_terminal_claude --resume
assert_claude_args "SDK 即使带有终端也不加载" --resume
TERM_PROGRAM=iTerm.app "$TEST_BIN" --resume </dev/null >/dev/null
assert_claude_args "无终端" --resume

echo
echo "--- 结果 ---"
echo "通过: $PASS"
echo "失败: $FAIL"
[[ $FAIL -eq 0 ]]
