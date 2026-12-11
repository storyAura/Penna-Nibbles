<div align="center">

<h1>Penna-Nibbles</h1>

An image backend plugin for [Penna](https://github.com/storyAura/Penna) that generates images with the models on [Nibbles](https://nibbles.deepghs.org/).

[![Version](https://img.shields.io/github/v/release/storyAura/Penna-Nibbles?label=version)](https://github.com/storyAura/Penna-Nibbles/releases)
[![Penna](https://img.shields.io/badge/Penna-%E2%89%A5%201.0.5-8a63d2)](https://github.com/storyAura/Penna)
[![Python](https://img.shields.io/badge/Python-3-3776ab)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[简体中文](README.md) | English

</div>

## Features

- **Takes over generation**: turn on "Generate with Nibbles" in the Nibbles panel of Penna's right sidebar to send image generation from the Workbench, Region Control, Manga Storyboard and the Agent to Nibbles.
- **Separate queue**: Nibbles jobs run in a separate Penna queue alongside the ComfyUI queue; stopping a running image also cancels the matching request on the site.
- **Status at a glance**: the top of the panel shows the signed-in account, the model in use, how busy the site is, queued images and users, the estimated wait for a new request and remaining priority credits; the "Check" button on the plugin card verifies the login.
- **Generate and edit**: image generation and image editing (main image, auxiliary image, longest output side, edit strength); generation models, edit models and parameter presets are read from the site and selectable.
- **Style reference**: upload up to 4 reference images with individual strengths, or use a style profile from the site.
- **Full parameters**: size, batch size, priority generation, negative prompt, prompt enhancement, steps, CFG, Rescale CFG, sampler, scheduler, denoise and seed.
- **Gallery**: topic, rating, model and sort filters plus your shares and favorites; R18 thumbnails are blurred according to your site preferences, and posts open full size with a copy-prompt button.

## Quick Start

### Requirements

- Penna 1.0.5 or later
- Python 3
- A Nibbles account (registration by invite code)

### Installation

1. In Penna, open Settings → Experimental and turn on Plugins.
2. Click "Install from GitHub" and enter `https://github.com/storyAura/Penna-Nibbles`.
3. Enter the username and password in the plugin card and click "Check" to verify the login. The password is stored in Penna's encrypted `keys.dat`.

### Usage

1. Open the Nibbles icon in the right sidebar and turn on "Generate with Nibbles".
2. Pick a mode (generate / edit image), a model and parameters, then generate in Penna as usual.

## Development

```bash
python server/check.py
```

Runs a self-check against a simulated Nibbles site and prints `ok`.

## Changelog

See [Releases](https://github.com/storyAura/Penna-Nibbles/releases).

## Feedback

Report problems or suggestions in [Issues](https://github.com/storyAura/Penna-Nibbles/issues).

## License

[MIT](LICENSE)
