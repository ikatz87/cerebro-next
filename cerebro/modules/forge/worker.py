"""Isolated CPython worker entry point. Only the host starts this file."""

import base64
import ctypes
import errno
import importlib
import io
import json
import os
from pathlib import Path
import resource
import sys

from PIL import Image, ImageDraw, ImageFont


MAX_MESSAGE = 12 * 1024 * 1024
MAX_PIXELS = 4_000_000


def isolate():
    """Install an x86_64 syscall allowlist before parsing or compiling user data."""

    class Instruction(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("yes", ctypes.c_ubyte),
                    ("no", ctypes.c_ubyte), ("value", ctypes.c_uint32)]

    class Program(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ushort),
                    ("instructions", ctypes.POINTER(Instruction))]

    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
                           ctypes.c_ulong, ctypes.c_ulong]
    instructions = [
        (0x20, 0, 0, 4),  # seccomp_data.arch
        (0x15, 1, 0, 0xc000003e),  # AUDIT_ARCH_X86_64
        (0x06, 0, 0, 0x80000000),  # SECCOMP_RET_KILL_PROCESS
        (0x20, 0, 0, 0),  # seccomp_data.nr
    ]
    # write, mmap, mprotect, munmap, brk, rt_sigreturn, mremap, clock_gettime, exit_group
    for number in (1, 9, 10, 11, 12, 15, 25, 228, 231):
        instructions.extend(((0x15, 0, 1, number), (0x06, 0, 0, 0x7fff0000)))
    instructions.append((0x06, 0, 0, 0x00050000 | errno.EPERM))
    array = (Instruction * len(instructions))(*(Instruction(*item) for item in instructions))
    program = Program(len(array), array)
    if libc.prctl(38, 1, 0, 0, 0) or libc.prctl(22, 2, ctypes.addressof(program), 0, 0):
        raise OSError(ctypes.get_errno(), "Cannot activate Forge isolation")


def main():
    try:
        font_bytes = Path(__file__).with_name("DejaVuSans.ttf").read_bytes()
        Image.MAX_IMAGE_PIXELS = MAX_PIXELS
        Image.init()
        importlib.import_module("socket")
        encoded = sys.stdin.buffer.read(MAX_MESSAGE + 1)
        os.close(0)
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
        resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_MESSAGE, MAX_MESSAGE))
        isolate()
    except Exception:
        return 70

    def decode_image(content):
        image = Image.open(io.BytesIO(base64.b64decode(content, validate=True)),
                           formats=["PNG", "JPEG", "WEBP"])
        if image.width * image.height > MAX_PIXELS or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Unsupported image dimensions or frame count")
        image.load()
        return image

    def encode_image(image):
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        return base64.b64encode(buffer.getvalue()).decode("ascii")

    def draw_text(image, position, text, *, size=24, fill="white"):
        font = ImageFont.truetype(io.BytesIO(font_bytes), size)
        ImageDraw.Draw(image).text(position, text, font=font, fill=fill)

    try:
        if len(encoded) > MAX_MESSAGE:
            return 1
        request = json.loads(encoded)
        if request["mode"] == "inspect-image":
            image = decode_image(request["inputs"]["image"])
            result = {"width": image.width, "height": image.height, "format": image.format}
        else:
            code = compile(request["source"], "<forge-script>", "exec")
            result = {}
            if request["mode"] != "validate":
                namespace = {"decode_image": decode_image, "encode_image": encode_image,
                             "draw_text": draw_text}
                exec(code, namespace)
                result = namespace["run"](request["inputs"])
        payload = json.dumps(result, ensure_ascii=True, allow_nan=False).encode()
        if len(payload) > MAX_MESSAGE:
            return 71
        sys.stdout.buffer.write(payload)
        sys.stdout.buffer.flush()
    except MemoryError:
        return 71
    except OSError as exc:
        return 71 if exc.errno == errno.EFBIG else 1
    except BaseException:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
