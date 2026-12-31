# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Writes a network that convert.py made as the plain file Sources/Net.swift reads: who.mlpackage -> who.net.

    python -I plain.py PACKAGES OUT        needs coremltools, numpy

The weights stay the same 8-bit numbers. A .net file is one line of JSON (the size of the picture and the steps, one after the other; `at` says
where a step's numbers begin after that line) and then the numbers: a kernel as 8 bits with a factor (32 bits) for each channel that comes out of
it, or as 32 bits; then what is added to each channel.
"""
import json
import struct
import sys
from pathlib import Path

import numpy as np
from coremltools.proto import MIL_pb2, Model_pb2

KINDS = {MIL_pb2.FLOAT16: np.float16, MIL_pb2.FLOAT32: np.float32, MIL_pb2.INT8: np.int8, MIL_pb2.UINT8: np.uint8, MIL_pb2.INT32: np.int32,
         MIL_pb2.BOOL: np.bool_}


def read(package: Path):
    """-> (the picture, the operations as (kind, what goes in, name of what comes out, its shape), the name of the answer)"""
    data = package / "Data" / "com.apple.CoreML"
    model = Model_pb2.Model()
    model.ParseFromString((data / "model.mlmodel").read_bytes())
    weights = (data / "weights" / "weight.bin").read_bytes()

    def value(it):
        kind, shape = it.type.tensorType.dataType, [d.constant.size for d in it.type.tensorType.dimensions]
        if it.WhichOneof("value") == "blobFileValue":
            mark, _, _, at = struct.unpack_from("<IIQQ", weights, it.blobFileValue.offset)
            assert mark == 0xDEADBEEF
            return np.frombuffer(weights, KINDS[kind], int(np.prod(shape)), at).reshape(shape)
        tensor = it.immediateValue.tensor
        which = tensor.WhichOneof("value")
        if which == "bytes":
            return np.frombuffer(tensor.bytes.values, KINDS[kind]).reshape(shape)
        values = list(getattr(tensor, which).values)
        return values[0] if which == "strings" else np.array(values, KINDS[kind]).reshape(shape)

    main = model.mlProgram.functions["main"]
    block, known, found = main.block_specializations[main.opset], {}, []
    for one in block.operations:
        given = {}
        for key, those in one.inputs.items():
            all_ = [known.get(a.name, a.name) if a.WhichOneof("binding") == "name" else value(a.value) for a in those.arguments]
            given[key] = all_ if key == "values" else all_[0]
        for key, it in one.attributes.items():
            given.setdefault(key, value(it))
        name = one.outputs[0].name
        if one.type == "const":
            known[name] = given["val"]
        elif one.type == "constexpr_affine_dequantize":
            assert int(given["axis"]) == 0 and not np.any(given["zero_point"])
            known[name] = (given["quantized_data"], given["scale"])
        else:
            found.append((one.type, given, name, [d.constant.size for d in one.outputs[0].type.tensorType.dimensions]))
    return model.description.input[0].type.imageType, found, block.outputs[0]


def write(package: Path, out: Path) -> None:
    picture, todo, answer = read(package)
    side = picture.width
    steps, numbers = [], bytearray()
    where, shapes, edges = {"image": 0}, {0: [3, side, side]}, {}       # each name as the number of the step it comes from; 0 is the picture
    scale, shift = 1.0, 0.0

    def step(kind, came, name, shape, **more):
        steps.append({"do": kind, "from": [where[one] for one in came], "shape": shape, **more})
        where[name] = len(steps)
        shapes[len(steps)] = shape

    def convolve(x, name, weight, add, shape, stride, pad, groups):
        whole = not isinstance(weight, tuple)
        kernel, factors = (weight, None) if whole else weight
        assert kernel.shape[2] == kernel.shape[3] and groups in (1, kernel.shape[0]) and (groups == 1 or kernel.shape[1] == 1) and stride[0] == stride[1]
        at = len(numbers)
        numbers.extend(kernel.astype("<f4" if whole else "i1").tobytes())
        numbers.extend(bytes(-len(numbers) % 4))
        if not whole:
            numbers.extend(np.broadcast_to(factors.astype("<f4").reshape(-1), (kernel.shape[0],)).tobytes())
        numbers.extend(add.astype("<f4").tobytes())
        step("deep" if groups > 1 else "conv", [x], name, shape, kernel=kernel.shape[2], stride=int(stride[0]), pad=[int(n) for n in pad], bits=32 if whole else 8, at=at)

    k = 0
    while k < len(todo):
        kind, has, name, shape = todo[k]
        k += 1
        if kind in ("cast", "reshape", "expand_dims", "squeeze"):
            where[name] = where[has["x"]]
        elif kind == "sub" and where[has["x"]] == 0:
            shift = shift - float(has["y"])
            where[name] = 0
        elif kind == "mul" and not isinstance(has["y"], str):
            assert where[has["x"]] == 0
            scale, shift = scale * float(has["y"]), shift * float(has["y"])
            where[name] = 0
        elif kind == "pad":
            assert not has["pad"][:4].any() and float(has["constant_val"]) == 0
            where[name], edges[name] = where[has["x"]], has["pad"][4:]
        elif kind == "conv":
            assert has["dilations"].tolist() == [1, 1]
            convolve(has["x"], name, has["weight"], has["bias"], shape[1:], has["strides"], edges.get(has["x"], np.zeros(4, int)) + has["pad"], int(has["groups"]))
        elif kind == "linear":
            weight, add = has["weight"], has["bias"].astype(np.float32)
            weight = (weight[0][..., None, None], weight[1]) if isinstance(weight, tuple) else weight[..., None, None]
            if k + 2 < len(todo) and todo[k + 1][0] == "batch_norm":            # it only scales and shifts what comes out: in one go
                norm, name = todo[k + 1][1], todo[k + 2][2]
                factor = norm["gamma"].astype(np.float32) / np.sqrt(norm["variance"].astype(np.float32) + float(norm["epsilon"]))
                add = (add - norm["mean"].astype(np.float32)) * factor + norm["beta"].astype(np.float32)
                weight = (weight[0], weight[1].astype(np.float32) * factor) if isinstance(weight, tuple) else weight * factor[:, None, None, None]
                k += 3
            convolve(has["x"], name, weight, add, [shape[1], 1, 1], [1, 1], [0] * 4, 1)
        elif kind == "prelu":
            at = len(numbers)
            numbers.extend(has["alpha"].astype("<f4").tobytes())
            step("prelu", [has["x"]], name, shape[1:], at=at)
        elif kind == "relu":
            step("clip", [has["x"]], name, shape[1:], low=0.0, high=1e30)
        elif kind == "clip":
            step("clip", [has["x"]], name, shape[1:], low=float(has["alpha"]), high=float(has["beta"]))
        elif kind == "sigmoid":
            step("sigmoid", [has["x"]], name, shape[1:])
        elif kind in ("add", "mul"):
            a, b = has["x"], has["y"]
            one = shapes[where[b]][1:] == [1, 1] and shape[2:] != [1, 1]        # (one factor for a whole channel)
            assert shapes[where[a]] == shape[1:] and (shapes[where[b]] == shape[1:] or (one and kind == "mul"))
            step("scale" if one else kind, [a, b], name, shape[1:])
        elif kind == "concat":
            step("join", has["values"], name, shape[1:])
        elif kind == "reduce_mean":
            assert sorted(n % 4 for n in has["axes"].tolist()) == [2, 3]
            step("mean", [has["x"]], name, shape[1:])
        elif kind == "softmax":
            step("softmax", [has["x"]], name, [shape[1], 1, 1])
        elif kind == "reduce_l2_norm":                                          # (x / max(|x|, tiny) is all that follows)
            assert [one[0] for one in todo[k:]] == ["maximum", "tile", "real_div"]
            step("unit", [has["x"]], answer, [int(np.prod(shapes[where[has["x"]]])), 1, 1])
            break
        else:
            raise SystemExit(f"{package.name}: {kind} is not known here")
    assert where[answer] == len(steps)
    order = "BGR" if picture.colorSpace == picture.BGR else "RGB"
    head = json.dumps({"side": side, "order": order, "scale": scale, "shift": shift, "steps": steps}, separators=(",", ":")).encode()
    out.write_bytes(head + b" " * (-(len(head) + 1) % 4) + b"\n" + numbers)


def main(packages: Path, out: Path) -> None:
    for package in sorted(packages.glob("*.mlpackage")):
        write(package, out / f"{package.stem}.net")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
