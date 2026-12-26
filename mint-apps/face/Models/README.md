# The three networks of Mint Face ID

| File | What it says | From | Licence |
|---|---|---|---|
| `who.mlpackage` | A face as 512 numbers: the same person points the same way | [GhostFaceNets](https://github.com/HamadYA/GhostFaceNets) by Mohamad Alansari and others, release v1.2, `GhostFaceNet_W1.3_S1_ArcFace.h5` | MIT |
| `real27.mlpackage` | Real face or picture, from 2.7 times the face | [Silent-Face-Anti-Spoofing](https://github.com/minivision-ai/Silent-Face-Anti-Spoofing) by MiniVision, `2.7_80x80_MiniFASNetV2.pth` | Apache 2.0 |
| `real40.mlpackage` | The same, from 4 times the face | the same, `4_0_0_80x80_MiniFASNetV1SE.pth` | Apache 2.0 |

`convert.py` made them from those files (it holds their sha256 sums and refuses others). What was changed: the format (Core ML instead
of Keras and PyTorch) and the size of the numbers (8 bits). Together 5.3 MB. The first one was trained by its authors on MS1MV3, a
collection of pictures of public people that was made for research. No picture of it is in here.

## Measured

On an M5 MacBook, with the program's own code. The pictures and videos were used to measure only; none is in this repository.

**Speed.** Finding a face 13 to 15 ms, whose it is 2.5 to 4 ms, whether it is real 1.3 ms, on the Neural Engine. macOS prepares a network for
it the first time, which took between one second and, on a very busy Mac, more than ten. Until then the processor does it: ready within
0.3 s the first time and a few hundredths after that, and 12 ms for each picture instead of 4.

**Whose face** (6,171 pictures of Labeled Faces in the Wild). 96 people were taught with 8 pictures each; every other picture was a try.

| | |
|---|---|
| The owner is known (0.60 and more) | 99.9 % of 2,641 tries |
| A stranger is taken for the owner | 0 of 583,535 tries, the closest 0.48 |

A twin or a close relative comes nearer than a stranger (two famous sisters: 0.48), and wasn't measured well enough to promise anything.

**A picture instead of a person** (70 videos of attacks on a webcam, UniqueData's web-camera-face-liveness-detection). The attacker has a
perfect picture of the owner and tries again and again; a video counts as let in if one of the tries was.

| | Waits for a blink (as it comes) | Without |
|---|---|---|
| A telephone or a monitor with the owner on it | 0 of 10 | 1 of 10 |
| The owner printed on paper, also cut out and worn as a mask | 1 of 40 | 21 of 40 |
| A silicone mask | 2 of 10 | 5 of 10 |

Of 18 videos of real people, 15 are taken for real, half of them within 0.5 s. The other three were taken with poor webcams or in poor
light: such a person has to turn on a lamp or use the password.

So a blink matters. A silicone mask with holes for the eyes, or a very good print worn over living eyes, can still get in: that is why
the app says that Touch ID is safer, and why it wants the password after five looks at a stranger, three at a picture, or eight at a face it
could not be sure of.
