# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Makes the three networks of this folder from their originals (README.md says where those are and what their sums are), as Core ML
packages; plain.py then writes those as the .net files that are used.

    python -I convert.py DOWNLOADS OUT        needs torch, coremltools, h5py, numpy

DOWNLOADS holds the .h5 file, the two .pth files and MiniFASNet.py (src/model_lib of Silent-Face-Anti-Spoofing). The weights are
read as data only: no Keras, no pickled code. They become 8-bit numbers: a quarter of the size, and the same results.
"""
import hashlib
import importlib.util
import json
import math
import sys
from pathlib import Path

import coremltools as ct
import coremltools.optimize.coreml as smaller
import h5py
import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

WHO = ("GhostFaceNet_W1.3_S1_ArcFace.h5", "e4182ca2470dac3eb79974f4d5d54f2abdf66d7e231c6f3df4059a90bded1271")
REAL = (("real27", "2.7_80x80_MiniFASNetV2.pth", "MiniFASNetV2", "a5eb02e1843f19b5386b953cc4c9f011c3f985d0ee2bb9819eea9a142099bec0"),
        ("real40", "4_0_0_80x80_MiniFASNetV1SE.pth", "MiniFASNetV1SE", "84ee1d37d96894d5e82de5a57df044ef80a58be2b218b5ed7cdfd875ec2f5990"))

CODE = ("MiniFASNet.py", "e498c4ec5e1ddfaba62b941a126c19d65aa564999f3309661fe43ee8bf38acd7")


def right(path: Path, total: str) -> Path:
    if hashlib.sha256(path.read_bytes()).hexdigest() != total:
        raise SystemExit(f"{path.name} is not the file this was made from")
    return path


class Ghost(nn.Module):
    """The Keras model, layer by layer as its own description says."""

    def __init__(self, path: Path):
        super().__init__()
        file = h5py.File(path, "r")
        self.steps = json.loads(file.attrs["model_config"])["config"]["layers"]
        self.parts = nn.ModuleDict()
        for step in self.steps:
            name = step["name"]
            weights = {}
            if name in file["model_weights"]:
                group = file["model_weights"][name]
                for key in group.attrs["weight_names"]:
                    key = key.decode() if isinstance(key, bytes) else key
                    weights[key.split("/")[-1].split(":")[0]] = torch.tensor(np.array(group[key]), dtype=torch.float32)
            part = self.part(step["class_name"], step["config"], weights)
            if part is not None:
                self.parts[name] = part

    @staticmethod
    def part(kind: str, has: dict, weights: dict):
        def fixed(value):
            return nn.Parameter(value.contiguous(), requires_grad=False)
        if kind in ("Conv2D", "DepthwiseConv2D"):
            assert has["activation"] == "linear" and has["dilation_rate"] == [1, 1] and has["groups"] == 1
            deep = kind == "DepthwiseConv2D"
            kernel = weights["depthwise_kernel"].permute(2, 3, 0, 1) if deep else weights["kernel"].permute(3, 2, 0, 1)
            made = nn.Conv2d(kernel.shape[0] if deep else kernel.shape[1], kernel.shape[0], tuple(kernel.shape[2:]), tuple(has["strides"]),
                             groups=kernel.shape[0] if deep else 1, bias="bias" in weights)
            made.weight = fixed(kernel)
            if "bias" in weights:
                made.bias = fixed(weights["bias"])
            return made
        if kind == "BatchNormalization":
            count = len(weights["moving_mean"])
            made = nn.BatchNorm2d(count, eps=has["epsilon"])
            made.weight, made.bias = fixed(weights.get("gamma", torch.ones(count))), fixed(weights.get("beta", torch.zeros(count)))
            made.running_mean, made.running_var = weights["moving_mean"], weights["moving_variance"]
            return made
        if kind == "PReLU":
            slope = weights["alpha"].reshape(-1)
            made = nn.PReLU(len(slope))
            made.weight = fixed(slope)
            return made
        return None

    def forward(self, x):
        x = (x - 127.5) * 0.0078125
        out = {}
        for step in self.steps:
            kind, has, name = step["class_name"], step["config"], step["name"]
            came = [out[node[0]] for node in step["inbound_nodes"][0]] if step["inbound_nodes"] else [x]
            value = came[0]
            if kind in ("Conv2D", "DepthwiseConv2D"):
                if has["padding"] == "same":            # (Keras puts the odd pixel at the end)
                    edges = []
                    for size, kernel, stride in zip(reversed(value.shape[2:]), reversed(has["kernel_size"]), reversed(has["strides"])):
                        more = max((math.ceil(int(size) / stride) - 1) * stride + kernel - int(size), 0)
                        edges += [more // 2, more - more // 2]
                    value = F.pad(value, edges) if any(edges) else value
                value = self.parts[name](value)
            elif kind in ("BatchNormalization", "PReLU"):
                value = self.parts[name](value)
            elif kind == "Concatenate":
                value = torch.cat(came, 1)
            elif kind == "Add":
                value = came[0] + came[1]
            elif kind == "Multiply":
                value = came[0] * came[1]
            elif kind == "GlobalAveragePooling2D":
                value = value.mean((2, 3), keepdim=True)
            elif kind == "Activation" and has["activation"] == "hard_sigmoid":
                value = torch.clamp(value * 0.2 + 0.5, 0, 1)
            else:
                assert kind in ("InputLayer", "Reshape", "Flatten") or has.get("activation") == "linear", kind
            out[name] = value
        return F.normalize(value.flatten(1), dim=1)


class Real(nn.Module):
    def __init__(self, net):
        super().__init__()
        self.net = net

    def forward(self, x):
        return F.softmax(self.net(x), 1)


def save(module, side: int, order, out: Path, answer: str) -> None:
    module.eval()
    trace = torch.jit.trace(module, torch.rand(1, 3, side, side) * 255)
    model = ct.convert(trace, inputs=[ct.ImageType("image", (1, 3, side, side), color_layout=order)], outputs=[ct.TensorType(answer)],
                       convert_to="mlprogram", minimum_deployment_target=ct.target.macOS14, compute_precision=ct.precision.FLOAT16)
    how = smaller.OpLinearQuantizerConfig(mode="linear_symmetric", weight_threshold=512)
    smaller.linear_quantize_weights(model, smaller.OptimizationConfig(global_config=how)).save(str(out))


def main(src: Path, dst: Path) -> None:
    dst.mkdir(exist_ok=True)
    save(Ghost(right(src / WHO[0], WHO[1])), 112, ct.colorlayout.RGB, dst / "who.mlpackage", "face")
    spec = importlib.util.spec_from_file_location("MiniFASNet", right(src / CODE[0], CODE[1]))
    code = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(code)
    for name, file, kind, total in REAL:
        net = getattr(code, kind)(conv6_kernel=(5, 5))
        state = torch.load(right(src / file, total), map_location="cpu", weights_only=True)
        net.load_state_dict({key.removeprefix("module."): value for key, value in state.items()})
        save(Real(net), 80, ct.colorlayout.BGR, dst / f"{name}.mlpackage", "real")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
