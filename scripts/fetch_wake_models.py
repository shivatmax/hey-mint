# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Download openWakeWord's shared feature models (Apache-2.0) into the installed package.

The pip package ships without them, and the wake word needs them ("melspectrogram.onnx ... doesn't exist").
`make setup` and CI run this; install.sh and packaging/build_app.sh fetch them their own way.
"""
import os
import socket

import openwakeword
import openwakeword.utils as utils

socket.setdefaulttimeout(60)
target = os.path.join(os.path.dirname(openwakeword.__file__), "resources", "models")
os.makedirs(target, exist_ok=True)
for model in openwakeword.FEATURE_MODELS.values():
    url = model["download_url"].replace(".tflite", ".onnx")
    if not os.path.exists(os.path.join(target, url.split("/")[-1])):
        utils.download_file(url, target)
print(sorted(os.listdir(target)))
