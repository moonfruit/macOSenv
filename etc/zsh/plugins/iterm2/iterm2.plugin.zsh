[[ $TERM_PROGRAM == iTerm.app ]] || return 0

source "/Applications/iTerm.app/Contents/Resources/iterm2_shell_integration.zsh"
export PATH="${0:A:h}/bin:$PATH"

iterm2_print_user_vars() {
    iterm2_set_user_var prettyPath "${(%):-%~}"
}

# 语法高亮会让 ZLE 回退光标再重写行尾。zsh-autosuggestions 在 widget 内
# 就调用了 zle -R，等到 zle-line-pre-redraw 再开始同步已经太晚。
[[ -o interactive && ! -v ZSH_EXECUTION_STRING && -z ${TMUX-} && -z ${STY-} ]] || return 0
(( $+functions[_zsh_autosuggest_widget_modify] && $+functions[_zsh_autosuggest_widget_suggest] )) || return 0

if (( ! $+functions[_yy_iterm2_orig_modify] )); then
    functions -c _zsh_autosuggest_widget_modify _yy_iterm2_orig_modify
    functions -c _zsh_autosuggest_widget_suggest _yy_iterm2_orig_suggest
fi

_yy_iterm2_sync_redraw() {
    # Powerlevel10k instant prompt 在启动时会临时重定向 stderr。
    if [[ ! -t 2 || -n ${_yy_iterm2_sync_active-} ]]; then
        "$@"
        return
    fi
    local _yy_iterm2_sync_active=1
    {
        print -rn -u2 -- $'\e[?2026h'
        "$@"
    } always {
        print -rn -u2 -- $'\e[?2026l'
    }
}

_zsh_autosuggest_widget_modify() {
    if [[ $WIDGET == (self-insert|backward-delete-char) ]]; then
        _yy_iterm2_sync_redraw _yy_iterm2_orig_modify "$@"
    else
        _yy_iterm2_orig_modify "$@"
    fi
}

# 异步建议在按键处理结束后到达。只有显示或清除建议时才需同步。
_zsh_autosuggest_widget_suggest() {
    if [[ -n $1 || -n $POSTDISPLAY ]]; then
        _yy_iterm2_sync_redraw _yy_iterm2_orig_suggest "$@"
    else
        _yy_iterm2_orig_suggest "$@"
    fi
}
