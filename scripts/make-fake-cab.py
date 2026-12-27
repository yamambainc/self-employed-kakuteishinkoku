"""架空の内容の CAB ファイルを、標準出力に書く。スキーマの取込の確認に使う。

国税庁の CAB と同じく、日本語のフォルダーの下にファイルを置く。圧縮はしない。
"""

import struct
import sys

FILES = {
    "19XMLスキーマ\\general\\General.xsd": b"<fictional/>",
    "19XMLスキーマ\\shotoku\\RKO0010-260.xsd": b"<fictional/>",
}


def main() -> None:
    data = b"".join(FILES.values())
    entries, offset = b"", 0
    for name, content in FILES.items():
        # 大きさ、位置、フォルダーの番号、日付、時刻、属性、名前
        entries += struct.pack("<IIHHHH", len(content), offset, 0, 0x5D9B, 0, 0x20)
        entries += name.encode("cp932") + b"\0"
        offset += len(content)
    header, folder = 36, 8
    first_data = header + folder + len(entries)
    block = struct.pack("<IHH", 0, len(data), len(data)) + data
    total = first_data + len(block)
    sys.stdout.buffer.write(
        struct.pack(
            "<4sIIIIIBBHHHHH",
            *(b"MSCF", 0, total, 0, header + folder, 0, 3, 1, 1, len(FILES), 0, 0, 0),
        )
        + struct.pack("<IHH", first_data, 1, 0)
        + entries
        + block
    )


if __name__ == "__main__":
    main()
