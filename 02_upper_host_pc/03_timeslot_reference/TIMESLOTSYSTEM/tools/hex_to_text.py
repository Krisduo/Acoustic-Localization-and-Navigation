#!/usr/bin/env python3
"""Convert hexadecimal bytes saved in a text file to readable characters."""

import argparse
import re
import struct
from pathlib import Path
from typing import Optional, Sequence


_BYTE_LIST = re.compile(
    r"(?:0x)?[0-9a-fA-F]{2}(?:[\s,;:-]+(?:0x)?[0-9a-fA-F]{2})*"
)
_CONTIGUOUS = re.compile(r"[0-9a-fA-F]+")
_TERMINAL_LINE = re.compile(r"^(.*?\[(?:接收|发送)\]\s*)(.*)$")
_LENGTH_SUFFIX = re.compile(r"^(.*?)(\s+\(len=\d+\))$")


def _parse_hex(value: str) -> Optional[bytes]:
    value = value.strip()
    if not value:
        return None

    if _BYTE_LIST.fullmatch(value):
        tokens = re.findall(r"(?:0x)?([0-9a-fA-F]{2})", value)
        return bytes(int(token, 16) for token in tokens)

    if _CONTIGUOUS.fullmatch(value) and len(value) % 2 == 0:
        return bytes.fromhex(value)

    return None


def _render_text(value: str) -> str:
    rendered = []
    for char in value:
        code = ord(char)
        if char.isprintable() or char == " ":
            rendered.append(char)
        elif code <= 0xFF:
            rendered.append(f"\\x{code:02X}")
        else:
            rendered.append(f"\\u{code:04X}")
    return "".join(rendered)


def _render_raw(data: bytes) -> str:
    return "".join(
        chr(byte) if 0x20 <= byte <= 0x7E else f"\\x{byte:02X}"
        for byte in data
    )


def decode_hex(value: str) -> str:
    """Decode one complete hexadecimal byte sequence."""
    data = _parse_hex(value)
    if data is None:
        raise ValueError("内容不是有效的十六进制字节序列")

    for encoding in ("utf-8", "gbk"):
        try:
            return _render_text(data.decode(encoding))
        except UnicodeDecodeError:
            pass
    return _render_raw(data)


def _format_float(value: float) -> str:
    result = f"{value:.6f}".rstrip("0").rstrip(".")
    return "0" if result == "-0" else result


def _decode_protocol_frame(data: bytes) -> Optional[str]:
    if len(data) != 41 or data[4] != 0x0F:
        return None

    destination, source = struct.unpack_from("<HH", data, 0)
    ts_ms = struct.unpack_from("<I", data, 5)[0]
    values = struct.unpack_from("<8f", data, 9)
    field_names = ("ax", "ay", "az", "gx", "gy", "gz", "vx", "vy")
    value_text = " ".join(
        f"{name}={_format_float(value)}"
        for name, value in zip(field_names, values)
    )
    return (
        f"dst=0x{destination:04X} src=0x{source:04X} type=0x{data[4]:02X} "
        f"ts_ms={ts_ms} {value_text}"
    )


def transform_line(line: str) -> str:
    """Decode a pure hex line or the byte portion of a terminal send/receive line."""
    newline = ""
    content = line
    if content.endswith("\r\n"):
        content, newline = content[:-2], "\n"
    elif content.endswith(("\r", "\n")):
        content, newline = content[:-1], "\n"

    match = _TERMINAL_LINE.match(content)
    if match:
        prefix, candidate = match.groups()
    else:
        prefix, candidate = "", content

    suffix = ""
    length_match = _LENGTH_SUFFIX.match(candidate)
    if length_match:
        candidate, suffix = length_match.groups()

    data = _parse_hex(candidate)
    if data is None:
        return content + newline

    if len(data) >= 41 and len(data) % 41 == 0:
        decoded_frames = [
            _decode_protocol_frame(data[offset:offset + 41])
            for offset in range(0, len(data), 41)
        ]
        if all(decoded_frames):
            if len(decoded_frames) == 1:
                return prefix + decoded_frames[0] + suffix + newline

            frame_count = len(decoded_frames)
            return "".join(
                prefix + decoded + f" (frame={index}/{frame_count} len=41)" +
                ("\n" if index < frame_count else newline)
                for index, decoded in enumerate(decoded_frames, start=1)
            )

    decoded = decode_hex(candidate)
    return prefix + decoded + suffix + newline


def _read_saved_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace")


def convert_file(source: Path, target: Optional[Path] = None) -> Path:
    source = Path(source)
    if target is None:
        target = source.with_name(f"{source.stem}_decoded{source.suffix or '.txt'}")
    else:
        target = Path(target)

    if source.resolve() == target.resolve():
        raise ValueError("输出文件不能覆盖输入文件")

    converted = "".join(transform_line(line) for line in _read_saved_text(source).splitlines(keepends=True))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(converted, encoding="utf-8")
    return target


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="把 TXT 文件中的十六进制字节转换为字符")
    parser.add_argument("input", type=Path, help="保存终端数据的 TXT 文件")
    parser.add_argument("output", type=Path, nargs="?", help="输出文件（默认：原文件名_decoded.txt）")
    args = parser.parse_args(argv)

    try:
        written = convert_file(args.input, args.output)
    except (OSError, ValueError) as error:
        parser.exit(1, f"错误：{error}\n")

    print(f"Done: {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
