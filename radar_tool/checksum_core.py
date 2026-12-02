"""校验计算核心：多算法校验、多进制编解码、方案保存与重算。

面向工程常用校验（累加和 / 异或 / CRC 系列 / 摘要类），支持：

* 数据按十六进制、十进制、八进制、二进制、文本(UTF-8) 输入
* 校验结果按多种进制与字节序输出
* 校验字节数自由设置（对可变宽算法直接生效；固定宽算法按请求宽度截断/补零）
* 方案（算法、数据、进制、宽度等）JSON 保存 / 载入 / 覆盖，改一部分后一键重算
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .errors import ExportError, ValidationError
from .runtime_paths import get_user_data_dir

# ---------------------------------------------------------------------------
# 进制与字节序
# ---------------------------------------------------------------------------

INPUT_BASES = ("hex", "dec", "oct", "bin", "text")
OUTPUT_BASES = ("hex", "dec", "oct", "bin")
ENDIANNESS = ("big", "little")

_BASE_LABELS = {
    "hex": "十六进制",
    "dec": "十进制",
    "oct": "八进制",
    "bin": "二进制",
    "text": "文本 UTF-8",
}

_TOKEN_SPLIT = re.compile(r"[\s,;:]+")
_HEX_PREFIX = re.compile(r"^(?:0x|#)", re.IGNORECASE)


def base_label(base: str) -> str:
    return _BASE_LABELS.get(base, base)


def _normalize_base(base: str, allowed: Sequence[str], kind: str) -> str:
    value = str(base or "").strip().lower()
    if value not in allowed:
        raise ValidationError(
            f"不支持的{kind}「{base}」，可选：" + "、".join(base_label(item) for item in allowed)
        )
    return value


def parse_input_bytes(text: str, base: str) -> bytes:
    """把用户输入按指定进制解析为字节串。"""
    base = _normalize_base(base, INPUT_BASES, "输入进制")
    raw = text if text is not None else ""
    if base == "text":
        if raw == "":
            return b""
        return raw.encode("utf-8")

    cleaned = raw.strip()
    if not cleaned:
        return b""

    if base == "hex":
        cleaned = _HEX_PREFIX.sub("", cleaned)
        # 允许连续 hex 串与分隔 token 两种写法
        if _TOKEN_SPLIT.search(cleaned):
            tokens = [t for t in _TOKEN_SPLIT.split(cleaned) if t]
            values = []
            for token in tokens:
                token = _HEX_PREFIX.sub("", token)
                if not re.fullmatch(r"[0-9a-fA-F]+", token):
                    raise ValidationError(f"十六进制片段无法解析：{token}")
                if len(token) % 2 != 0:
                    token = "0" + token
                for i in range(0, len(token), 2):
                    values.append(int(token[i : i + 2], 16))
            return bytes(values)
        compact = re.sub(r"\s+", "", cleaned)
        if not re.fullmatch(r"[0-9a-fA-F]+", compact):
            raise ValidationError("十六进制输入只允许 0-9 / a-f 与空白分隔")
        if len(compact) % 2 != 0:
            compact = "0" + compact
        return bytes.fromhex(compact)

    if base == "dec":
        tokens = [t for t in _TOKEN_SPLIT.split(cleaned) if t]
        values = []
        for token in tokens:
            if not re.fullmatch(r"\d+", token):
                raise ValidationError(f"十进制字节无法解析：{token}")
            value = int(token, 10)
            if value > 255:
                raise ValidationError(f"十进制字节超出 0~255：{token}")
            values.append(value)
        return bytes(values)

    if base == "oct":
        tokens = [t for t in _TOKEN_SPLIT.split(cleaned) if t]
        values = []
        for token in tokens:
            token = token if token.startswith("0") else "0" + token
            if not re.fullmatch(r"0[0-7]+", token):
                raise ValidationError(f"八进制字节无法解析：{token}")
            value = int(token, 8)
            if value > 255:
                raise ValidationError(f"八进制字节超出 0~377：{token}")
            values.append(value)
        return bytes(values)

    # bin
    tokens = [t for t in _TOKEN_SPLIT.split(cleaned) if t]
    values = []
    for token in tokens:
        token = token.lower().replace("0b", "")
        if not re.fullmatch(r"[01]+", token):
            raise ValidationError(f"二进制字节无法解析：{token}")
        if len(token) > 8:
            # 允许更长 bit 串按 8 位一组
            if len(token) % 8 != 0:
                raise ValidationError(f"二进制片段长度须为 8 的倍数：{token}")
            for i in range(0, len(token), 8):
                values.append(int(token[i : i + 8], 2))
            continue
        token = token.zfill(8)
        values.append(int(token, 2))
    return bytes(values)


def format_checksum_bytes(value: int, nbytes: int, endian: str = "big") -> bytes:
    """把非负整数按指定字节数与字节序编码。"""
    if nbytes < 1 or nbytes > 64:
        raise ValidationError("校验字节数必须在 1~64 之间")
    endian = _normalize_endian(endian)
    if value < 0:
        raise ValidationError("校验值不能为负数")
    mask = (1 << (nbytes * 8)) - 1
    masked = value & mask
    return masked.to_bytes(nbytes, endian)


def _normalize_endian(endian: str) -> str:
    value = str(endian or "big").strip().lower()
    if value in ("big", "be", "大端"):
        return "big"
    if value in ("little", "le", "小端"):
        return "little"
    raise ValidationError("字节序仅支持 big / little")


def format_output(checksum: bytes, base: str, sep: str = " ") -> str:
    """把校验字节按进制格式化为展示字符串。"""
    base = _normalize_base(base, OUTPUT_BASES, "输出进制")
    if not checksum:
        return ""
    if base == "hex":
        return sep.join(f"{b:02X}" for b in checksum)
    if base == "dec":
        return sep.join(str(b) for b in checksum)
    if base == "oct":
        return sep.join(f"0{b:o}" for b in checksum)
    return sep.join(f"{b:08b}" for b in checksum)


# ---------------------------------------------------------------------------
# CRC 工具
# ---------------------------------------------------------------------------


def _reflect_bits(value: int, width: int) -> int:
    result = 0
    for _ in range(width):
        result = (result << 1) | (value & 1)
        value >>= 1
    return result


def _crc_generic(
    data: bytes,
    width: int,
    poly: int,
    init: int,
    refin: bool,
    refout: bool,
    xorout: int,
) -> int:
    top = 1 << (width - 1)
    mask = (1 << width) - 1
    crc = init & mask
    for byte in data:
        cur = _reflect_bits(byte, 8) if refin else byte
        if refout:
            crc ^= cur << (width - 8)
            for _ in range(8):
                crc = ((crc << 1) ^ poly) if (crc & top) else (crc << 1)
                crc &= mask
        else:
            crc ^= cur << (width - 8)
            for _ in range(8):
                crc = ((crc << 1) ^ poly) if (crc & top) else (crc << 1)
                crc &= mask
    if not refout and refin:
        # 某些实现先反射输入再反射输出；这里统一用参数化路径
        pass
    if refout and not refin:
        crc = _reflect_bits(crc, width)
    return (crc ^ xorout) & mask


def _crc_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def _crc_ccitt_false(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if (crc & 0x8000) else (crc << 1)
            crc &= 0xFFFF
    return crc


def _crc_xmodem(data: bytes) -> int:
    crc = 0x0000
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if (crc & 0x8000) else (crc << 1)
            crc &= 0xFFFF
    return crc


def _crc32_standard(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEDB88320 if (crc & 1) else (crc >> 1)
    return (crc ^ 0xFFFFFFFF) & 0xFFFFFFFF


def _crc32_mpeg2(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) if (crc & 0x80000000) else (crc << 1)
            crc &= 0xFFFFFFFF
    return crc


def _crc32_bzip2(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) if (crc & 0x80000000) else (crc << 1)
            crc &= 0xFFFFFFFF
    return (~crc) & 0xFFFFFFFF


def _crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) if (crc & 0x80) else (crc << 1)
            crc &= 0xFF
    return crc


def _crc8_maxim(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8C if (crc & 1) else (crc >> 1)
    return crc & 0xFF


def _crc8_sae_j1850(data: bytes) -> int:
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1D) if (crc & 0x80) else (crc << 1)
            crc &= 0xFF
    return crc ^ 0xFF


def _crc16_usb(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if (crc & 1) else (crc >> 1)
    return (~crc) & 0xFFFF


def _crc16_dnp(data: bytes) -> int:
    crc = 0x0000
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA6BC if (crc & 1) else (crc >> 1)
    return (~crc) & 0xFFFF


def _crc16_arc(data: bytes) -> int:
    crc = 0x0000
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if (crc & 1) else (crc >> 1)
    return crc


def _fletcher16(data: bytes) -> int:
    sum1 = 0
    sum2 = 0
    for byte in data:
        sum1 = (sum1 + byte) % 255
        sum2 = (sum2 + sum1) % 255
    return ((sum2 << 8) | sum1) & 0xFFFF


def _fletcher32(data: bytes) -> int:
    # 按 16 位字处理，不足补 0
    if len(data) % 2:
        data = data + b"\x00"
    sum1 = 0xFFFF
    sum2 = 0xFFFF
    for i in range(0, len(data), 2):
        word = data[i] | (data[i + 1] << 8)
        sum1 = (sum1 + word) % 65535
        sum2 = (sum2 + sum1) % 65535
    return ((sum2 << 16) | sum1) & 0xFFFFFFFF


def _adler32(data: bytes) -> int:
    a = 1
    b = 0
    for byte in data:
        a = (a + byte) % 65521
        b = (b + a) % 65521
    return ((b << 16) | a) & 0xFFFFFFFF


def _sum_width(data: bytes, width: int) -> int:
    mask = (1 << (width * 8)) - 1
    return sum(data) & mask


def _xor_width(data: bytes, width: int) -> int:
    if not data:
        return 0
    # 按 width 字节 XOR 折叠
    acc = bytearray(width)
    for index, byte in enumerate(data):
        acc[index % width] ^= byte
    return int.from_bytes(acc, "big")


# ---------------------------------------------------------------------------
# 算法注册表
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AlgorithmInfo:
    key: str
    label: str
    natural_width: int  # 默认输出字节数
    category: str
    description: str = ""
    fixed_width: bool = True  # True: 算法本身宽度固定；False: 可按请求宽度计算
    compute: Optional[Callable[[bytes], int]] = field(default=None, repr=False, compare=False)


def _build_algorithms() -> Dict[str, AlgorithmInfo]:
    items: List[AlgorithmInfo] = [
        AlgorithmInfo(
            "sum",
            "累加和 (SUM)",
            1,
            "简单校验",
            "全部字节求和后按校验字节数回绕",
            False,
        ),
        AlgorithmInfo(
            "xor",
            "异或 (XOR)",
            1,
            "简单校验",
            "按字节异或折叠到校验字节数",
            False,
        ),
        AlgorithmInfo(
            "crc8",
            "CRC-8",
            1,
            "CRC",
            "多项式 0x07，init 0x00",
            True,
            _crc8,
        ),
        AlgorithmInfo(
            "crc8_maxim",
            "CRC-8/MAXIM (Dallas)",
            1,
            "CRC",
            "多项式 0x31，反射，常用 1-Wire",
            True,
            _crc8_maxim,
        ),
        AlgorithmInfo(
            "crc8_j1850",
            "CRC-8/SAE-J1850",
            1,
            "CRC",
            "多项式 0x1D，init/xor 0xFF",
            True,
            _crc8_sae_j1850,
        ),
        AlgorithmInfo(
            "crc16_arc",
            "CRC-16/ARC (IBM)",
            2,
            "CRC",
            "多项式 0x8005，init 0x0000",
            True,
            _crc16_arc,
        ),
        AlgorithmInfo(
            "crc16_modbus",
            "CRC-16/MODBUS",
            2,
            "CRC",
            "多项式 0x8005，反射，工业总线常用",
            True,
            _crc_modbus,
        ),
        AlgorithmInfo(
            "crc16_ccitt",
            "CRC-16/CCITT-FALSE",
            2,
            "CRC",
            "多项式 0x1021，init 0xFFFF",
            True,
            _crc_ccitt_false,
        ),
        AlgorithmInfo(
            "crc16_xmodem",
            "CRC-16/XMODEM",
            2,
            "CRC",
            "多项式 0x1021，init 0x0000",
            True,
            _crc_xmodem,
        ),
        AlgorithmInfo(
            "crc16_usb",
            "CRC-16/USB",
            2,
            "CRC",
            "多项式 0x8005，反射，xor 0xFFFF",
            True,
            _crc16_usb,
        ),
        AlgorithmInfo(
            "crc16_dnp",
            "CRC-16/DNP",
            2,
            "CRC",
            "多项式 0x3D65 反射形式，常用于 DNP3",
            True,
            _crc16_dnp,
        ),
        AlgorithmInfo(
            "crc32",
            "CRC-32 (ISO-HDLC)",
            4,
            "CRC",
            "多项式 0x04C11DB7 反射，zip/以太网常用",
            True,
            _crc32_standard,
        ),
        AlgorithmInfo(
            "crc32_mpeg2",
            "CRC-32/MPEG-2",
            4,
            "CRC",
            "多项式 0x04C11DB7，init 全 1，不反射",
            True,
            _crc32_mpeg2,
        ),
        AlgorithmInfo(
            "crc32_bzip2",
            "CRC-32/BZIP2",
            4,
            "CRC",
            "多项式 0x04C11DB7，xor 全 1",
            True,
            _crc32_bzip2,
        ),
        AlgorithmInfo(
            "fletcher16",
            "Fletcher-16",
            2,
            "其他",
            " Fletcher 校验，轻量",
            True,
            _fletcher16,
        ),
        AlgorithmInfo(
            "fletcher32",
            "Fletcher-32",
            4,
            "其他",
            "Fletcher 32 位",
            True,
            _fletcher32,
        ),
        AlgorithmInfo(
            "adler32",
            "Adler-32",
            4,
            "其他",
            "zlib 常用 Adler 校验",
            True,
            _adler32,
        ),
        AlgorithmInfo(
            "md5",
            "MD5",
            16,
            "摘要",
            "消息摘要，16 字节",
            True,
            lambda d: int.from_bytes(hashlib.md5(d).digest(), "big"),
        ),
        AlgorithmInfo(
            "sha1",
            "SHA-1",
            20,
            "摘要",
            "消息摘要，20 字节",
            True,
            lambda d: int.from_bytes(hashlib.sha1(d).digest(), "big"),
        ),
        AlgorithmInfo(
            "sha256",
            "SHA-256",
            32,
            "摘要",
            "消息摘要，32 字节",
            True,
            lambda d: int.from_bytes(hashlib.sha256(d).digest(), "big"),
        ),
        AlgorithmInfo(
            "sha512",
            "SHA-512",
            64,
            "摘要",
            "消息摘要，64 字节",
            True,
            lambda d: int.from_bytes(hashlib.sha512(d).digest(), "big"),
        ),
    ]
    return {item.key: item for item in items}


ALGORITHMS: Dict[str, AlgorithmInfo] = _build_algorithms()

ALGORITHM_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("简单校验", tuple(k for k, v in ALGORITHMS.items() if v.category == "简单校验")),
    ("CRC", tuple(k for k, v in ALGORITHMS.items() if v.category == "CRC")),
    ("其他", tuple(k for k, v in ALGORITHMS.items() if v.category == "其他")),
    ("摘要", tuple(k for k, v in ALGORITHMS.items() if v.category == "摘要")),
)


def list_algorithms() -> Tuple[AlgorithmInfo, ...]:
    ordered: List[AlgorithmInfo] = []
    for _category, keys in ALGORITHM_GROUPS:
        for key in keys:
            ordered.append(ALGORITHMS[key])
    return tuple(ordered)


def get_algorithm(key: str) -> AlgorithmInfo:
    try:
        return ALGORITHMS[key]
    except KeyError as exc:
        raise ValidationError(f"未知校验算法：{key}") from exc


def compute_checksum(
    data: bytes,
    algorithm: str,
    checksum_bytes: Optional[int] = None,
    endian: str = "big",
) -> bytes:
    """计算校验并输出为指定字节数、指定字节序的字节串。"""
    if data is None:
        data = b""
    info = get_algorithm(algorithm)
    nbytes = int(checksum_bytes) if checksum_bytes is not None else info.natural_width
    if nbytes < 1 or nbytes > 64:
        raise ValidationError("校验字节数必须在 1~64 之间")
    endian = _normalize_endian(endian)

    if info.key == "sum":
        value = _sum_width(data, nbytes)
        return value.to_bytes(nbytes, endian)
    if info.key == "xor":
        value = _xor_width(data, nbytes)
        return value.to_bytes(nbytes, endian)

    if info.compute is None:
        raise ValidationError(f"算法 {info.label} 尚未实现")

    value = info.compute(data)
    natural = info.natural_width

    if nbytes == natural:
        # 摘要类按大端整数还原为 natural 字节
        if info.category == "摘要":
            raw = value.to_bytes(natural, "big")
        else:
            raw = value.to_bytes(natural, "big")
        # 对 CRC/校验，自然宽度即 big-endian 展示宽度
        if endian == "big":
            return raw
        return raw[::-1]

    # 请求宽度 ≠ 自然宽度：先得到自然 big-endian 字节，再截断/补零
    if info.category == "摘要":
        natural_bytes = value.to_bytes(natural, "big")
    else:
        natural_bytes = value.to_bytes(natural, "big")

    if nbytes < natural:
        adjusted = natural_bytes[:nbytes]
    else:
        adjusted = b"\x00" * (nbytes - natural) + natural_bytes

    if endian == "little":
        adjusted = adjusted[::-1]
    return adjusted


def checksum_int(checksum: bytes, endian: str = "big") -> int:
    endian = _normalize_endian(endian)
    return int.from_bytes(checksum, endian)


# ---------------------------------------------------------------------------
# 方案（预设）持久化
# ---------------------------------------------------------------------------

PRESET_SCHEMA_VERSION = 1


@dataclass
class ChecksumPreset:
    name: str
    algorithm: str
    input_base: str
    output_base: str
    data_text: str
    checksum_bytes: int
    endian: str = "big"
    notes: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict) -> "ChecksumPreset":
        if not isinstance(payload, dict):
            raise ValidationError("方案条目必须是对象")
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValidationError("方案名称不能为空")
        algorithm = str(payload.get("algorithm") or "").strip()
        get_algorithm(algorithm)
        input_base = _normalize_base(payload.get("input_base", "hex"), INPUT_BASES, "输入进制")
        output_base = _normalize_base(payload.get("output_base", "hex"), OUTPUT_BASES, "输出进制")
        data_text = str(payload.get("data_text") or "")
        try:
            checksum_bytes = int(payload.get("checksum_bytes", 1))
        except (TypeError, ValueError) as exc:
            raise ValidationError("校验字节数必须是整数") from exc
        if checksum_bytes < 1 or checksum_bytes > 64:
            raise ValidationError("校验字节数必须在 1~64 之间")
        endian = _normalize_endian(payload.get("endian", "big"))
        return cls(
            name=name,
            algorithm=algorithm,
            input_base=input_base,
            output_base=output_base,
            data_text=data_text,
            checksum_bytes=checksum_bytes,
            endian=endian,
            notes=str(payload.get("notes") or ""),
            updated_at=str(payload.get("updated_at") or ""),
        )


class ChecksumPresetStore:
    """方案库：JSON 落盘，支持增删改查与原子写。"""

    def __init__(self, filepath: Optional[str] = None):
        if filepath is None:
            directory = get_user_data_dir("校验计算")
            filepath = os.path.join(directory, "presets.json")
        self.filepath = filepath

    def load_all(self) -> List[ChecksumPreset]:
        if not os.path.exists(self.filepath):
            return []
        try:
            with open(self.filepath, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise ExportError(f"校验方案文件读取失败：{exc}") from exc
        if not isinstance(payload, dict):
            raise ExportError("校验方案文件格式错误")
        raw_items = payload.get("presets")
        if not isinstance(raw_items, list):
            return []
        presets: List[ChecksumPreset] = []
        for item in raw_items:
            try:
                presets.append(ChecksumPreset.from_dict(item))
            except ValidationError:
                continue
        return presets

    def save_all(self, presets: Sequence[ChecksumPreset]) -> None:
        directory = os.path.dirname(os.path.abspath(self.filepath)) or "."
        os.makedirs(directory, exist_ok=True)
        payload = {
            "schema": PRESET_SCHEMA_VERSION,
            "presets": [item.to_dict() for item in presets],
        }
        temp_path = ""
        try:
            descriptor, temp_path = tempfile.mkstemp(
                prefix=f".{os.path.basename(self.filepath)}.",
                suffix=".tmp",
                dir=directory,
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(temp_path, self.filepath)
        except OSError as exc:
            raise ExportError(f"校验方案保存失败：{exc}") from exc
        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass

    def upsert(self, preset: ChecksumPreset) -> List[ChecksumPreset]:
        presets = self.load_all()
        replaced = False
        for index, item in enumerate(presets):
            if item.name == preset.name:
                presets[index] = preset
                replaced = True
                break
        if not replaced:
            presets.append(preset)
        self.save_all(presets)
        return presets

    def delete(self, name: str) -> List[ChecksumPreset]:
        presets = [item for item in self.load_all() if item.name != name]
        self.save_all(presets)
        return presets


# ---------------------------------------------------------------------------
# 一站式计算
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ChecksumJob:
    algorithm: str
    input_base: str
    output_base: str
    data_text: str
    checksum_bytes: int
    endian: str = "big"


@dataclass(frozen=True)
class ChecksumResult:
    data: bytes
    checksum: bytes
    algorithm: str
    algorithm_label: str
    input_base: str
    output_base: str
    endian: str
    checksum_bytes: int
    checksum_int: int
    output_text: str

    @property
    def hex_data(self) -> str:
        return self.data.hex(" ").upper()

    @property
    def size(self) -> int:
        return len(self.data)


def run_checksum(job: ChecksumJob) -> ChecksumResult:
    """解析输入 → 计算校验 → 按进制输出。"""
    algorithm = get_algorithm(job.algorithm)
    data = parse_input_bytes(job.data_text, job.input_base)
    checksum = compute_checksum(
        data,
        algorithm.key,
        checksum_bytes=job.checksum_bytes,
        endian=job.endian,
    )
    output_base = _normalize_base(job.output_base, OUTPUT_BASES, "输出进制")
    endian = _normalize_endian(job.endian)
    return ChecksumResult(
        data=data,
        checksum=checksum,
        algorithm=algorithm.key,
        algorithm_label=algorithm.label,
        input_base=_normalize_base(job.input_base, INPUT_BASES, "输入进制"),
        output_base=output_base,
        endian=endian,
        checksum_bytes=job.checksum_bytes,
        checksum_int=checksum_int(checksum, endian),
        output_text=format_output(checksum, output_base),
    )
