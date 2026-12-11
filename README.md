<div align="center">

<h1>Penna-Nibbles</h1>

[Penna 羽毛笔](https://github.com/storyAura/Penna) 的出图插件:用 [Nibbles](https://nibbles.deepghs.org/) 的模型替 Penna 出图。

[![版本](https://img.shields.io/github/v/release/storyAura/Penna-Nibbles?label=%E7%89%88%E6%9C%AC)](https://github.com/storyAura/Penna-Nibbles/releases)
[![Penna](https://img.shields.io/badge/Penna-%E2%89%A5%201.0.5-8a63d2)](https://github.com/storyAura/Penna)
[![Python](https://img.shields.io/badge/Python-3-3776ab)](https://www.python.org/)
[![许可](https://img.shields.io/badge/%E8%AE%B8%E5%8F%AF-MIT-green)](LICENSE)

简体中文 | [English](README.en.md)

</div>

## 功能

- **接管出图**:在 Penna 右侧栏的 Nibbles 面板里打开「用 Nibbles 出图」,工作台、区域控制、漫画分镜的出图和 Agent 出图都交给 Nibbles。
- **单独队列**:Nibbles 的出图排在 Penna 单独的一条队列里,与 ComfyUI 的队列同时进行;停止正在出的一张时,网站上对应的单子一并撤销。
- **状态一目了然**:面板顶部显示登录的账号、所用模型、网站的繁忙程度、排队的图片数和人数、现在提交约需的时间和剩余的优先次数;插件卡片上的「检测」可确认账号能否登录。
- **生成与编辑**:支持生成图像和图像编辑(主图、辅助图、输出最长边、编辑强度)两种方式;生成模型、编辑模型和参数预设从网站读取,可直接选择。
- **画风参考**:上传最多 4 张参考图并分别设置强度,或选用网站上的画风档案。
- **参数齐全**:尺寸、每批张数、优先出图、负面提示词、提示词增强,以及步数、CFG、Rescale CFG、采样器、调度器、降噪和种子。
- **画廊**:按题材、分级、模型和排序筛选,查看我的分享和收藏;R18 缩略图按网站的偏好设置模糊显示,点开可看大图、复制提示词。

## 快速开始

### 准备

- Penna 1.0.5 及以上版本
- Python 3
- Nibbles 账号(凭邀请码注册)

### 安装

1. 在 Penna 的「设置 → 实验性功能」打开「插件」。
2. 点「从 GitHub 安装」,填入 `https://github.com/storyAura/Penna-Nibbles`。
3. 在插件卡片里填写用户名和密码,点「检测」确认能登录。密码存入 Penna 加密的 `keys.dat`。

### 使用

1. 在右侧栏点开 Nibbles 图标,打开「用 Nibbles 出图」。
2. 选好方式(生成图像 / 图像编辑)、模型和参数,照常在 Penna 里出图即可。

## 开发

```bash
python server/check.py
```

以模拟的 Nibbles 网站运行自检,最后打印 `ok`。

## 更新日志

见 [Releases](https://github.com/storyAura/Penna-Nibbles/releases)。

## 反馈

遇到问题或有建议,请提 [Issue](https://github.com/storyAura/Penna-Nibbles/issues)。

## 许可

[MIT](LICENSE)
