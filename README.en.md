# Penna-Nibbles

[简体中文](README.md)

An image backend plugin for [Penna](https://github.com/storyAura/Penna) that generates images with the models on [Nibbles](https://nibbles.deepghs.org/).

## Features

- Turn on "Generate with Nibbles" in the Nibbles panel of Penna's right sidebar to send image generation from the Workbench, Region Control, Manga Storyboard and the Agent to Nibbles.
- Nibbles jobs run in a separate Penna queue alongside the ComfyUI queue; stopping a running image also cancels the matching request on the site.
- The top of the panel shows the signed-in account, the model in use, remaining priority credits and the number of requests queued on the site.
- Model, size, priority generation, negative prompt, prompt enhancement (built into Nibbles), steps, CFG and seed are configurable; empty values use the site defaults.

## Installation

1. Requires Penna 1.0.5 or later and Python 3.
2. Requires a Nibbles account (registration by invite code).
3. In Penna, open Settings → Experimental, turn on Plugins, click "Install from GitHub" and enter `https://github.com/storyAura/Penna-Nibbles`.
4. Enter the username and password in the plugin card. The password is stored in Penna's encrypted `keys.dat`.
5. Open the Nibbles icon in the right sidebar and turn on "Generate with Nibbles".

## Development

`python server/check.py` runs a self-check against a simulated Nibbles site and prints `ok`.

## License

MIT
