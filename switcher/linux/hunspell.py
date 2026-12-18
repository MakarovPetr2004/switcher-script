"""Словари hunspell через ctypes (без внешних python-обёрток)."""
import ctypes
from pathlib import Path

from switcher.core.dictionary import Dictionary

DICT_DIR = Path("/usr/share/hunspell")

_lib = ctypes.CDLL("libhunspell-1.7.so.0")
_lib.Hunspell_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
_lib.Hunspell_create.restype = ctypes.c_void_p
_lib.Hunspell_destroy.argtypes = [ctypes.c_void_p]
_lib.Hunspell_destroy.restype = None
_lib.Hunspell_spell.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
_lib.Hunspell_spell.restype = ctypes.c_int
_lib.Hunspell_get_dic_encoding.argtypes = [ctypes.c_void_p]
_lib.Hunspell_get_dic_encoding.restype = ctypes.c_char_p


class Hunspell:
    def __init__(self, aff: Path, dic: Path):
        self._h = None  # до проверок: __del__ должен работать и при ошибке
        for p in (aff, dic):
            if not Path(p).exists():
                raise FileNotFoundError(p)
        self._h = _lib.Hunspell_create(str(aff).encode(), str(dic).encode())
        if not self._h:
            raise RuntimeError(f"hunspell не смог загрузить {dic}")
        self._enc = (_lib.Hunspell_get_dic_encoding(self._h) or b"UTF-8").decode()

    def check(self, word: str) -> bool:
        if not self._h:
            raise ValueError("словарь закрыт")
        try:
            raw = word.encode(self._enc)
        except UnicodeEncodeError:
            return False  # символ вне кодировки словаря — слова в нём нет
        return bool(_lib.Hunspell_spell(self._h, raw))

    def close(self) -> None:
        if self._h:
            _lib.Hunspell_destroy(self._h)
            self._h = None

    def __del__(self):
        self.close()


def load_dictionaries() -> dict[str, Dictionary]:
    """{"us": en_US, "ru": ru_RU} из /usr/share/hunspell."""
    return {
        code: Hunspell(DICT_DIR / f"{name}.aff", DICT_DIR / f"{name}.dic")
        for code, name in (("us", "en_US"), ("ru", "ru_RU"))
    }
