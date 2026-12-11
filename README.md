# Penna-Nibbles

[English](README.en.md)

[Penna 羽毛笔](https://github.com/storyAura/Penna) 的出图插件:用 [Nibbles](https://nibbles.deepghs.org/) 的模型替 Penna 出图。

## 功能

- 在 Penna 右侧栏的 Nibbles 面板里打开「用 Nibbles 出图」,工作台、区域控制、漫画分镜的出图和 Agent 出图都交给 Nibbles。
- Nibbles 的出图排在 Penna 单独的一条队列里,与 ComfyUI 的队列同时进行;停止正在出的一张时,网站上对应的单子一并撤销。
- 面板顶部显示登录的账号、所用模型、剩余的优先次数和网站上排队的单数。
- 可设置模型、尺寸、优先出图、负面提示词、提示词增强(Nibbles 自带)、步数、CFG 和种子;留空的参数沿用网站的默认值。

## 安装

1. 需要 Penna 1.0.5 及以上版本,以及 Python 3。
2. 需要 Nibbles 账号(凭邀请码注册)。
3. 在 Penna 的「设置 → 实验性功能」打开「插件」,点「从 GitHub 安装」,填入 `https://github.com/storyAura/Penna-Nibbles`。
4. 在插件卡片里填写用户名和密码。密码存入 Penna 加密的 `keys.dat`。
5. 在右侧栏点开 Nibbles 图标,打开「用 Nibbles 出图」。

## 开发

`python server/check.py` 以模拟的 Nibbles 网站运行自检,最后打印 `ok`。

## 许可

MIT
