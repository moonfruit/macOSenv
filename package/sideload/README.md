# iPhone 侧载更新

根目录的 `./update.sh` 会自动调用本目录的 [update.sh](update.sh)。只处理已配对的
`Moons-iPhone`，通过 Swipt 随附的 `swipt-driver` 发现真机，不依赖手机端应用正在运行。
重试后仍未发现手机就跳过。三个应用分别处理，单个应用失败会打印警告，其余更新仍会继续。

- Swipt 交给 `swipt sideload update -d Moons-iPhone` 处理，沿用它的默认发布渠道。
- Playboy2 从相邻的 `xcode/Playboy2/release.conf` 读取 `BASE_URL`，请求其下的
  `source.json`，匹配原始 Bundle ID `com.github.moonfruit.Playboy2`。
- Screen Sharing 使用 [Open Screen Sharing 发布源](https://github.com/nekohasekai/open-screen-sharing/releases/latest/download/altstore.json)，
  匹配原始 Bundle ID `io.nekohasekai.screensharing`。

Playboy2 和 Screen Sharing 各自按源中从新到旧的顺序选择兼容的更新，版本号相同也会比较
`buildVersion`。没有新版或新版下载、校验失败时，描述文件剩余有效期不足一半或缺失才续签。
优先使用本地 `ipa/` 中匹配版本和 build 的原包，缺失时从源的历史版本补齐。
下载包校验 Bundle ID、版本、build 和源中提供的大小及 SHA-256，安装后核对真机版本和描述文件。
已验证安装的下载包按 `<原始 Bundle ID>-<版本>-<build>.ipa` 缓存，本地缓存不提交。

## 日常操作

在 env 仓库根目录执行。需要 Homebrew Python 3.13+、带有同目录驱动的 Swipt CLI，以及已登录对应团队的 Xcode。

```bash
# 只读预览。检查真机、描述文件和源，不运行 Swipt 更新命令或下载 IPA。
./package/sideload/update.sh --dry-run

# 只执行三个应用的更新
./package/sideload/update.sh

# 只用缓存的同版 IPA 强制续签、覆盖安装并验证 Playboy2，跳过 Swipt 和源检查
./package/sideload/sideload.py -d Moons-iPhone --app com.github.moonfruit.Playboy2 --force

# 本次环境更新跳过侧载
./update.sh --skip sideload
```

终端输出按设备和应用分段，重签时单独显示进度和验证结果。重定向输出或设置
`NO_COLOR=1` 会关闭颜色。批量更新时，各应用共用首次读取的应用列表和描述文件。
重试提示显示在发起查询的应用标题下，预览时显示在设备段。

- 发现目标设备或读取应用列表、描述文件时，设备暂时不可见或查询超时，分别等待
  1 秒、2 秒后最多重试两次。
- Swipt 保留默认配对行为。只有进度记录全是已知的只读步骤，且错误明确指向设备未发现时，
  才按同样的间隔重试。命令超时、进度无法识别或已经开始签名、安装、配对时均不重跑。
- 每个 IPA 只安装一次。安装后的验证若遇到设备断连，只重试读取真机信息。

## 其他应用

[sideload.py](sideload.py) 可以单独使用。它会匹配已安装的 `<原始 Bundle ID>.<团队 ID>`，
保留实际安装标识。首次签名从其他侧载应用及其描述文件中推断团队，无法唯一确定时用
`--team` 指定。只有显式传入 `--install` 才允许首次安装本地 IPA 或源中的指定应用。
日常更新使用可重复的 `--target 名称 原始标识 源地址`，不会自动装回已卸载的应用。

```bash
# 首次安装 Screen Sharing。加 --dry-run 可先查看将使用的版本和签名团队
./package/sideload/sideload.py -d Moons-iPhone --install --app io.nekohasekai.screensharing \
    --source https://github.com/nekohasekai/open-screen-sharing/releases/latest/download/altstore.json

# 续签已安装的同版应用。加 --force 可立即重签。
./package/sideload/sideload.py -d Moons-iPhone /path/to/App.ipa

# 指定其他可信的 SideStore 源，先检查更新
./package/sideload/sideload.py -d Moons-iPhone --app com.example.App \
    --source https://example.org/source.json --dry-run

# 仅输出签名包，或明确安装一个新应用
./package/sideload/sideload.py -d Moons-iPhone --sign-only /tmp/App-signed.ipa /path/to/App.ipa
./package/sideload/sideload.py -d Moons-iPhone --install /path/to/App.ipa
```

只使用可信、可重签的 IPA 和 HTTPS 源。版本比较支持数字和点分数字。普通 Framework、
dylib 和扩展按从内到外的顺序签名，扩展会单独申请描述文件。嵌套 Watch 应用、App Clip、
自定义钥匙串组和符号链接不支持，其他能力受签名团队限制。签名时会让 Xcode 自动管理描述文件，
如果复用了临期文件，只临时移开匹配的缓存并在重试后恢复。Swipt 的内部驱动接口若有变化，
可对照 Swipt 源码的 `internal/cli/driver.go`。

离线测试使用 `/opt/homebrew/bin/python3 -m unittest discover -s package/sideload`。
