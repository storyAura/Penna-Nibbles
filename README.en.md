# Penna-Nibbles

[简体中文](README.md)

An image backend plugin for [Penna](https://github.com/storyAura/Penna) that generates images with the models on [Nibbles](https://nibbles.deepghs.org/).

## Features

- Turn on "Generate with Nibbles" in the Nibbles panel of Penna's right sidebar to send image generation from the Workbench, Region Control, Manga Storyboard and the Agent to Nibbles.
- Nibbles jobs run in a separate Penna queue alongside the ComfyUI queue; stopping a running image also cancels the matching request on the site.
- The top of the panel shows the signed-in account, the model in use, how busy the site is, queued images and users, the estimated wait for a new request and remaining priority credits; the "Check" button on the plugin card verifies the login.
- Supports image generation and image editing (main image, auxiliary image, longest output side, edit strength); generation models, edit models and parameter presets are read from the site and selectable.
- Supports style reference: upload up to 4 reference images with individual strengths, or use a style profile from the site.
- Size, batch size, priority generation, negative prompt, prompt enhancement, steps, CFG, Rescale CFG, sampler, scheduler, denoise and seed are configurable.
- The "Gallery" button opens the Nibbles gallery with topic, rating, model and sort filters plus your shares and favorites; R18 thumbnails are blurred according to your site preferences, and posts open full size with a copy-prompt button.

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
