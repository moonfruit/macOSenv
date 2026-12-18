# iTerm2 Profile 维护

`com.googlecode.iterm2.plist` 中的 `default` 是唯一的静态 Profile。配色、字体、光标、标签页和状态栏布局在这里统一维护。高级设置 `DynamicProfilesPath` 指向本仓库的 `preferences/iterm/profiles`。

- `profiles/local.json` 中的 `simple`、`btop`、`hotkey` 和 `tmux` 直接继承 `default`。Alfred 会按名称查找 `simple`，iTerm2 的 tmux 集成会查找 `tmux`。
- `profiles/ssh.json` 的第一项 `ssh` 继承 `default`，统一使用 SSH 模式并开启 SSH Integration，同时管理共用的徽标、按键和窗口设置。父级的 `Command` 留空，单独打开时会进入本地登录 Shell。
- 各主机继承 `ssh`，在 `Command` 里只填 SSH 参数，例如 `user@host` 或 `-t host jtop`，省略开头的 `ssh`。新增主机时复制一条主机配置，用 `uuidgen` 生成新的 `Guid`，将 `Dynamic Profile Parent GUID` 保持为 `ssh` 的 `Guid`。

「自动加载 Shell 集成」在 `default` 中统一开启。所有动态 Profile（包括 `jtop`）都继承此设置，新增时也省略 `Load Shell Integration Automatically` 字段。

某台主机不支持 SSH Integration 时，进入「设置 → 配置文件 → 对应主机 → 通用 → SSH → 配置…」关闭 SSH Integration。该主机会用普通 `ssh` 执行原有参数，iTerm2 不会自动向远端加载 Shell 集成。其它主机继续继承父级设置。

启用 SSH Integration 后，iTerm2 会通过 `it2ssh` 启动连接。`etc/zsh/tools.zsh` 检测到启动命令为 `it2ssh` 时，会跳过 `secret.env` 和 `telegram.env` 的解密。这个判断不会清除从父进程继承的环境变量，也不会在已打开的 Shell 中手动运行 `it2ssh` 时重新执行。

父配置排在子配置之前。未指定的字段跟随父级，数组和字典按整个字段覆盖。例如 `"Triggers": []` 会关闭父级触发器，`hotkey` 的 `Keyboard Map` 需要同时列出通用按键和专用的 ⌘T。

所有动态 Profile 都显式设置了 `"Rewritable": true`。在 iTerm2 的「设置 → 配置文件」中修改动态 Profile 时，iTerm2 会将差异写回对应的 JSON，可能重排同一文件内的字段。新增动态 Profile 时保留此项。直接编辑 JSON 也会触发重载，避免在两处同时编辑同一文件。

修改 `default` 后，如果现有子配置还没刷新，可对任一 JSON 执行 `touch` 触发重新加载。子级显式覆盖的字段会继续使用自己的值。

## 首次加载与验证

首次从自定义设置目录导入配置或更换动态目录时，iTerm2 可能只显示 `default`。用 `defaults read com.googlecode.iterm2 DynamicProfilesPath` 核对本机已读入上面的目录，再按 ⌘Q 完全退出并重新打开 iTerm2。新建窗口不会重新读取启动设置。

运行中可用以下命令比较实际加载数量和两份 JSON 中的定义数量加上一个静态父级。两者应相等。

```bash
/Applications/iTerm.app/Contents/Resources/utilities/it2 profile list --json | jq length
jq -s '1 + (map(.Profiles | length) | add)' "$ENV"/preferences/iterm/profiles/*.json
```

主 plist 的自动保存与 JSON 的 `Rewritable` 各自独立。iTerm2 可能把展开后的动态配置写回主 plist 的 `New Bookmarks`。带有 `Is Dynamic Profile = true` 的项由 JSON 生成，无需单独维护。主 plist 里只有一项也可能是正常状态，实际加载数量以运行中的 iTerm2 为准。手动编辑主 plist 前请先退出 iTerm2，避免被自动保存覆盖。

## Git 过滤

每次新克隆仓库后，在配置好 `$ENV` 的终端里运行一次 `"$ENV/etc/git/setup.sh"`。过滤器的命令保存在本地 Git 配置中，依赖 Homebrew Python 3 和 macOS 自带的 `plutil`。

`strip-iterm-dynamic` 只作用于主 plist。Git 比较和暂存时会去掉标记为动态的副本，保留静态 Profile 和全局设置。工作区里的文件仍由 iTerm2 管理。修改动态 Profile 后，记得将对应的 `profiles/*.json` 一起提交。

自动保存改变文件大小后，`git status` 偶尔仍会显示主 plist 有改动。以下命令在仓库根目录执行，仅当过滤后没有内容差异时刷新该文件的索引记录。

```bash
plist=preferences/iterm/com.googlecode.iterm2.plist
git diff --quiet -- "$plist" && git add -- "$plist"
```

参考 [iTerm2 Dynamic Profiles](https://iterm2.com/documentation-dynamic-profiles.html)。
