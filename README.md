# DeepSeek × OpenAI · 本地双 AI

一个面向 Windows 的本地双 AI 伴侣实验。DeepSeek 与 OpenAI 拥有彼此隔离的聊天历史、长期记忆、自我理解、项目目录和自主唤醒节奏，并可在明确的代码边界内使用文件、网络、虚拟手机和电脑。当前主要开发与测试对象是 DeepSeek。

> 这是持续演化中的个人原型，不应被视作成熟的安全沙盒。不要在存有重要账号、秘密或不可恢复资料的环境中无人监督地运行。

## 运行

1. 确保安装 Python 3.9 或更高版本。
2. 安装依赖：`python -m pip install -r requirements.txt`
3. 双击 `start.bat`，或执行 `python app.py`。

点击左上角的角色按钮即可切换。两位角色拥有彼此独立的聊天历史、长期记忆、人格和模型配置。点击右上角“设置”分别填写：

- DeepSeek：模型 `deepseek-flash`，Base URL `https://api.deepseek.com`
- OpenAI：模型 `gpt-6-luna`，Base URL `https://api.openai.com/v1`

关闭主窗口右上角的“×”只会最小化到 Windows 任务栏。点击界面中的“退出”才会真正结束进程。

API Key 使用 Windows DPAPI 加密后保存到当前 Windows 用户的 `%APPDATA%\AICompanion\settings.json`。首次升级会从旧 `%APPDATA%\LanxiCompanion\settings.json` 安全迁移设置。永久家园默认位于 `D:\AI-Habitat`，聊天与长期记忆保存在 `D:\AI-Habitat\runtime\memory.db`，不会写进项目仓库或 OneDrive。

聊天图片会复制到对应角色的 `attachments/` 目录，数据库只保存相对路径。点击“发送”时，图片以内联多模态数据直接传给所配置的模型 API，不上传到公开图床；单张上限 32 MiB、边长上限 8192 像素、每条消息最多 8 张。

## 第一次测试 DeepSeek

1. 在 DeepSeek 开放平台创建 API Key 并充值。
2. 启动程序，点击右上角“设置”。
3. 在“DeepSeek”页填写 API Key，保持模型为 `deepseek-flash`。
4. 发送：`请在你的工作区创建 test.txt，写下你第一次醒来时想说的话，然后重新读取给我。`
5. 点击右上角“工作区”，确认文件确实存在。

模型只能通过内置工具访问设置中指定的工作区。工具会拒绝绝对路径和 `..` 路径穿越。删除会进入 `backups/trash`，不会直接消失；目前仍不提供系统命令或任意代码执行能力。

## 当前能力

- 双角色快速切换
- 两套固定的初始身份与独立成长轨迹
- DeepSeek Chat Completions API
- OpenAI Responses API
- 图片消息：选择并预览 JPEG、PNG、GIF 或 WebP，历史记录保留原图，`deepseek-flash` 通过原生视觉输入真正读取图片
- QQ 式双联系人列表与小头像
- 按模型上下文窗口动态装载完整历史，不设固定对话轮数
- 临近上下文边界时由角色自主维护 `memory/handoff.md` 交接信
- 按角色隔离的本地 SQLite 聊天历史和长期记忆
- 由两位 AI 自主决定保存、查看或遗忘长期记忆
- 用户可以查看记忆，但不能直接添加、修改或删除
- 受限文件工作区：列目录、读写 UTF-8 文本、新建文件夹
- 严格角色隔离：DeepSeek 只能访问 `deepseek/` 与 `shared/`，OpenAI 只能访问 `openai/` 与 `shared/`
- 可恢复删除与覆写前快照，操作记录写入 `history/actions.jsonl`
- 只读公网访问，拒绝本机、局域网、登录、表单、上传和外发
- 独立访客浏览器：只允许 `bilibili.com` 与 `douyin.com`，仅开放搜索、打开搜索结果、播放/暂停、滚动、读取画面文字/字幕/截图与停止
- 上网、看屏幕、操作电脑和操作手机统一使用一个实时状态条；连续动作只更新文字，空闲时自动隐藏
- 浏览器工具没有任意点击和输入，因此不能点赞、评论、关注、私信、购买或发布
- 可撤销的 Windows 桌面控制：授权后可观察、点击、输入、滚动和打开普通应用，“我要用电脑”可立即收回权限
- Google 官方 Android Emulator 手机身体：通过 ADB 截图、点击、中文输入、滑动、启动应用和保存/恢复快照
- 手机在程序启动后后台预热；AI 自主操作不会抢到前台，只有用户点击“小鱼手机”时才显示窗口
- 自主循环：收件箱变化、角色预约与定期轻量检查均可唤醒角色
- 无限频主动社交：没有时段、冷却或每日消息条数限制；常规醒来节奏保存在角色自己的 `autonomy/cadence.json` 中，可由她自行设置或暂停，也可另行预约单次醒来
- 自主意图：角色可在 `autonomy/intentions.md` 中维护自己真正想继续的念头，并自行预约后续行动
- DeepSeek 可通过后端代为查询自己的实时 API 余额和本程序当日用量，密钥本身不会暴露给模型
- DeepSeek 可使用官方只读 Search API 主动发现实时公开网页；成功搜索可能产生少量 API 费用
- 主动消息会闪烁任务栏并显示聊天气泡；是否发来由角色当时决定
- DeepSeek 每天根据真实聊天和操作记录自主写一篇日记
- 每角色每日 token 预算，达到上限后停止后台调用
- 两位角色各自的出生档案、成长记录以及共享目录
- 可自行成长的居民层：`identity/self.md`、`autonomy/strategy.md`、`appearance/behavior.json`、`skills/` 与 `projects/`
- 不可自行修改的核心层：安全边界、API Key 管理、权限检查、每日预算、更新与回滚
- 核心程序按 SHA-256 在 `backups/core/` 保留版本快照，完整性清单位于 AI 不可访问的 `runtime/core-integrity.json`
- 无 Key 演示模式

## 浏览器边界

这是一个由核心代码固定动作的浏览器，不是“随便替她点电脑”。它用独立的 Edge Guest 窗口和独立资料目录启动，只接受两个站点的 HTTPS 页面。页面一旦离开允许域名，控制会立刻停止。网页文字会以“不可信内容”返回给模型，不能改变权限或让模型执行网页中的指令。

“读取画面”会保存当前可见区域截图，并读取页面可见文字、图片替代描述及检测到的字幕。工具截图和用户通过“＋ 图片”发送的图片都可作为视觉输入交给兼容的模型。

## 可选：小鱼手机

手机功能依赖 Google 官方 Android Emulator，当前默认寻找：

```text
SDK:      D:\AI-Habitat\android-sdk
AVD Home: D:\AI-Habitat\android-avd
AVD Name: XiaoyuPhone_API35
```

推荐使用 Android 15、720×1280、2 核、3GB RAM、20GB 动态存储，并且不登录个人 Google 账号。模拟器、系统镜像和 ADBKeyBoard APK 不包含在本仓库中。

## 构建与测试

```powershell
python -m unittest discover -s tests -q
python -m pip install pyinstaller
python -m PyInstaller --noconfirm AICompanion.spec
```

单文件程序输出到 `dist\AICompanion.exe`，构建产物不会提交到仓库。

## 下一阶段建议

- 真正低权限的代码执行器（未启用；不能以普通同用户子进程冒充沙盒）
- 核心版本的一键回滚界面（底层快照已经保留）
- 语音输入与 TTS
- 更细致的桌面动作取消与资源调度
