#!/usr/bin/env bash
# shellcheck disable=SC1090

# it2ssh 会把环境变量带到远端。按 Zsh 语法分词并去掉引号，只检查启动命令名。
local -a _startup_cmd=( "${(@Q)${(z)ZSH_EXECUTION_STRING}}" )
if [[ ${_startup_cmd[1]:t} != it2ssh ]]; then
	for _secret in secrets telegram; do
		eval "$(sops decrypt "$ENV/etc/secrets/${_secret}.env" |
			sed -E 's/^([[:space:]]*[[:alnum:]_]+=)/export \1/')"
	done
	unset _secret
fi
unset _startup_cmd

# for minimax
export MINIMAX_API_HOST="https://api.minimaxi.com"
export MINIMAX_MCP_BASE_PATH="$HOME/Downloads/MiniMax"
export MINIMAX_API_RESOURCE_MODE="local"

# for dmalloc
if (($+commands[dmalloc])); then
	function dmalloc {
		eval "$(command dmalloc -b "$@")"
	}
fi

# for di
export DI_ARGS="-f sMbuvpt"

# for thefuck
# eval $(thefuck --alias)

# for direnv
# eval "$(direnv hook zsh)"

# for fzf
# if (($+commands[fzf])); then
# 	export FZF_DEFAULT_OPTS=--cycle
# fi

# for zmv
autoload -U zmv
alias mmv='noglob zmv -W'

# for sing-box
export BOX_API_URL=http://127.0.0.1:9999

# q 默认使用本机 DNS。TCP 53 无法连接时，仅本次查询回退到系统 DNS。
export Q_DEFAULT_SERVER=127.0.0.1
function q {
	setopt localoptions extendedglob
	# -s 可紧跟地址，也可放在一组无参数的短选项末尾（如 -Ss）。
	local server_arg=${argv[(I)(@?*|--server|--server=*|-s*|-[xdnNcSwrRiv]##s)]}
	if (( ! server_arg )) && [[ ${Q_DEFAULT_SERVER:-} == 127.0.0.1 ]] &&
		! tcping -q -u 100000 127.0.0.1 53; then
		env -u Q_DEFAULT_SERVER q "$@"
	else
		command q "$@"
	fi
}
alias dog=q

# for seqcli
export SEQCLI_STORAGE_PATH="$ENV/etc/seqcli"

# for homebrew
export HOMEBREW_BAT=true
export HOMEBREW_CLEANUP_MAX_AGE_DAYS=7
export HOMEBREW_CLEANUP_PERIODIC_FULL_DAYS=7

local script=$BREW_PREFIX/Library/Homebrew/command-not-found/handler.sh
[[ -f "$script" ]] && . "$script"
unset script

# for maven
export MAVEN_OPTS="-Duser.language=en_us"
#export MAVEN_OPTS="$MAVEN_OPTS -Dstyle.debug=bold -Dstyle.info=blue -Dstyle.warning=yellow -Dstyle.error=red -Dstyle.success=green"
alias mvncc='mvn clean compile'
alias mvnccp='mvn clean compile -T1C'

# for java
export GINGKOO_ENV=dev

# for liquibase
local dir=$BREW_PREFIX/opt/liquibase/libexec
[[ -d "$dir" ]] && export LIQUIBASE_HOME=$dir
unset dir

# for ibmcloud cli（动态补全，由 ibmcloud 二进制驱动；bashcompinit 已由 oh-my-zsh 加载）
local script=/usr/local/ibmcloud/autocomplete/zsh_autocomplete
[[ -f "$script" ]] && . "$script"
unset script

# for neovim
ulimit -n 8192
