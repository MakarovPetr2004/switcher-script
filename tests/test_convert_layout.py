import subprocess
import sys
import unittest
from unittest import mock

import convert_layout
from convert_layout import EN_TO_RU, convert_text


class TestConvertLayout(unittest.TestCase):

    def test_en_to_ru_basic(self):
        self.assertEqual(convert_text("Ghbdtn"), "Привет")

    def test_ru_to_en_basic(self):
        self.assertEqual(convert_text("Руддщ"), "Hello")

    def test_uppercase_en_to_ru(self):
        self.assertEqual(convert_text("GHBDTN"), "ПРИВЕТ")

    def test_uppercase_ru_to_en(self):
        self.assertEqual(convert_text("РУДДЩ"), "HELLO")

    def test_special_chars_en_to_ru(self):
        self.assertEqual(convert_text("@"), '"')
        self.assertEqual(convert_text("#"), "№")
        self.assertEqual(convert_text("~"), "Ё")
        self.assertEqual(convert_text("^"), ":")
        self.assertEqual(convert_text("&"), "?")
        self.assertEqual(convert_text("{"), "Х")
        self.assertEqual(convert_text("}"), "Ъ")
        self.assertEqual(convert_text(":"), "Ж")
        self.assertEqual(convert_text('"'), "Э")
        self.assertEqual(convert_text("<"), "Б")
        self.assertEqual(convert_text(">"), "Ю")
        self.assertEqual(convert_text("?"), ",")

    def test_special_chars_ru_to_en(self):
        self.assertEqual(convert_text("№"), "#")
        self.assertEqual(convert_text("Ж"), ":")
        self.assertEqual(convert_text("Э"), '"')

    def test_passthrough(self):
        for ch in "0123456789 \t-=_+*()!%":
            self.assertEqual(convert_text(ch), ch, f"'{ch}' should pass through unchanged")

    def test_phrase_with_punctuation(self):
        # Shift+7: EN '&' -> RU '?'
        self.assertEqual(convert_text("Rfr ltkf&"), "Как дела?")
        self.assertEqual(convert_text("Как дела?"), "Rfr ltkf&")
        # Shift+/: EN '?' -> RU ','
        self.assertEqual(convert_text("Rfr ltkf?"), "Как дела,")

    def test_mixed_text_per_word_swap(self):
        # Пословная конвертация: каждое слово конвертируется по своему скрипту
        # Кириллица → ru→en, латиница → en→ru
        self.assertEqual(convert_text("Привет Ghbdtn"), "Ghbdtn Привет")
        self.assertEqual(convert_text("Руддщ world"), "Hello цщкдв")

    def test_multiline(self):
        self.assertEqual(
            convert_text("Ghbdtn\nvbh"),
            "Привет\nмир",
        )


    def test_bijection_roundtrip(self):
        from convert_layout import convert_chars, EN_TO_RU, RU_TO_EN
        # Каждый символ из EN_TO_RU конвертируется туда и обратно
        for en_ch, ru_ch in EN_TO_RU.items():
            self.assertEqual(
                convert_chars(convert_chars(en_ch, EN_TO_RU), RU_TO_EN),
                en_ch,
                f"Roundtrip failed for EN '{en_ch}' -> RU '{ru_ch}'",
            )
        # И наоборот
        for ru_ch, en_ch in RU_TO_EN.items():
            self.assertEqual(
                convert_chars(convert_chars(ru_ch, RU_TO_EN), EN_TO_RU),
                ru_ch,
                f"Roundtrip failed for RU '{ru_ch}' -> EN '{en_ch}'",
            )


class TestCLIFlags(unittest.TestCase):

    def _run(self, *args, stdin_text=""):
        import subprocess, sys
        return subprocess.run(
            [sys.executable, "convert_layout.py", "--stdin", *args],
            input=stdin_text, capture_output=True, text=True,
        )

    def test_direction_en2ru_forces_conversion(self):
        result = self._run("--direction", "en2ru", stdin_text="Ghbdtn")
        self.assertEqual(result.stdout, "Привет")
        # Кириллический текст при force en2ru остаётся как есть (passthrough)
        result = self._run("--direction", "en2ru", stdin_text="Привет")
        self.assertEqual(result.stdout, "Привет")

    def test_direction_ru2en_forces_conversion(self):
        result = self._run("--direction", "ru2en", stdin_text="Руддщ")
        self.assertEqual(result.stdout, "Hello")
        # Латиница при force ru2en остаётся как есть (passthrough)
        result = self._run("--direction", "ru2en", stdin_text="Hello")
        self.assertEqual(result.stdout, "Hello")

    def test_stdin_with_direction_combined(self):
        # Смешанный текст + принудительное направление en2ru
        # Без --direction: "Привет Ghbdtn" → "Ghbdtn Привет" (пословный своп)
        # С --direction en2ru: всё через en2ru, кириллица passthrough
        result = self._run("--direction", "en2ru", stdin_text="Привет Ghbdtn")
        self.assertEqual(result.stdout, "Привет Привет")

    def test_help(self):
        import subprocess, sys
        result = subprocess.run(
            [sys.executable, "convert_layout.py", "--help"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("convert-layout", result.stdout)
        self.assertIn("--stdin", result.stdout)
        self.assertIn("--direction", result.stdout)


class TestDependencies(unittest.TestCase):

    def test_missing_tool_exits_with_error(self):
        import subprocess, sys
        # Запускаем скрипт с PATH, где нет wtype/wl-copy/wl-paste
        result = subprocess.run(
            [sys.executable, "convert_layout.py"],
            capture_output=True, text=True,
            env={"PATH": "/nonexistent", "HOME": "/tmp", "WAYLAND_DISPLAY": "wayland-0"},
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("не найден", result.stderr)

    def test_missing_wayland_display_exits_with_error(self):
        import subprocess, sys
        result = subprocess.run(
            [sys.executable, "convert_layout.py"],
            capture_output=True, text=True,
            env={"PATH": "/usr/bin:/bin", "HOME": "/tmp"},
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("WAYLAND_DISPLAY", result.stderr)


if __name__ == "__main__":
    unittest.main()


class TestBinaryClipboard(unittest.TestCase):
    """Буфер обмена может содержать не текст — например PNG после скриншота.

    Раньше wl-paste читался с text=True, и Python падал UnicodeDecodeError
    на первом же байте PNG (0x89). Причём падал ДО любого полезного действия:
    старый буфер читается первой строкой clipboard_flow.
    """

    PNG_HEAD = b"\x89PNG\r\n\x1a\n"

    def _flow_with_clipboard(self, raw: bytes) -> int:
        """Гоняет clipboard_flow, подменив вывод wl-paste на заданные байты."""
        calls = []

        def fake_run(cmd, *args, **kwargs):
            calls.append(cmd[0])
            stdout = raw if cmd[0] == "wl-paste" else b""
            return subprocess.CompletedProcess(cmd, 0, stdout=stdout)

        with mock.patch("subprocess.run", side_effect=fake_run), \
             mock.patch("time.sleep"):
            with self.assertRaises(SystemExit) as ctx:
                convert_layout.clipboard_flow()
        self.calls = calls
        return ctx.exception.code

    def test_png_in_clipboard_does_not_crash(self):
        self.assertEqual(self._flow_with_clipboard(self.PNG_HEAD), 0)

    def test_png_clipboard_is_not_overwritten(self):
        """Картинку вернуть в буфер нечем — и затирать её пустой строкой нельзя."""
        self._flow_with_clipboard(self.PNG_HEAD)
        self.assertNotIn("wl-copy", self.calls)

    def test_empty_clipboard_exits_quietly(self):
        self.assertEqual(self._flow_with_clipboard(b""), 0)


class TestResultLanguage(unittest.TestCase):

    def test_result_language(self):
        self.assertEqual(convert_layout.result_language("привет мир"), "ru")
        self.assertEqual(convert_layout.result_language("hello"), "us")
        self.assertEqual(convert_layout.result_language("привет hello world"), "us")

    def test_no_letters_defaults_to_us(self):
        self.assertEqual(convert_layout.result_language("123 !?"), "us")


class TestSetLayoutAfterConversion(unittest.TestCase):

    def _flow(self, clipboard: bytes, set_layout_side_effect=None):
        def fake_run(cmd, *args, **kwargs):
            stdout = clipboard if cmd[0] == "wl-paste" else b""
            return subprocess.CompletedProcess(cmd, 0, stdout=stdout)

        with mock.patch("subprocess.run", side_effect=fake_run), \
             mock.patch("time.sleep"), \
             mock.patch("switcher.linux.kde_layout_cli.set_layout",
                        side_effect=set_layout_side_effect) as set_layout:
            convert_layout.clipboard_flow()
        return set_layout

    def test_clipboard_flow_sets_layout_of_result(self):
        set_layout = self._flow(b"ghbdtn")
        set_layout.assert_called_once_with("ru")

    def test_clipboard_flow_sets_us_for_latin_result(self):
        set_layout = self._flow("руддщ".encode())
        set_layout.assert_called_once_with("us")

    def test_set_layout_failure_does_not_crash_flow(self):
        # KDE недоступен — флоу не падает, ошибка уходит в stderr
        with mock.patch("sys.stderr") as err:
            self._flow(b"ghbdtn", set_layout_side_effect=OSError("no bus"))
        self.assertTrue(err.write.called)

    def test_fix_layout_flag_removed(self):
        result = subprocess.run(
            [sys.executable, "convert_layout.py", "--stdin", "--fix-layout"],
            input="x", capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--fix-layout", result.stderr)


class TestSubprocessTimeouts(unittest.TestCase):

    def test_every_clipboard_flow_call_has_timeout(self):
        seen = []

        def fake_run(cmd, *args, **kwargs):
            seen.append((cmd[0], kwargs.get("timeout")))
            stdout = b"ghbdtn" if cmd[0] == "wl-paste" else b""
            return subprocess.CompletedProcess(cmd, 0, stdout=stdout)

        with mock.patch("subprocess.run", side_effect=fake_run), \
             mock.patch("time.sleep"), \
             mock.patch("switcher.linux.kde_layout_cli.set_layout"):
            convert_layout.clipboard_flow()
        self.assertEqual({name for name, _ in seen}, {"wl-paste", "wl-copy", "ydotool"})
        self.assertEqual({t for _, t in seen}, {2})


APPLE_MAPPING = {**EN_TO_RU, "\\": "ё", "|": "Ё", "`": "]", "~": "["}


class TestConvertWithMapping(unittest.TestCase):

    def test_default_mapping_unchanged(self):
        self.assertEqual(convert_text("ghbdtn", mapping=EN_TO_RU), convert_text("ghbdtn"))

    def test_custom_mapping_en2ru(self):
        self.assertEqual(convert_text("\\krf", mapping=APPLE_MAPPING), "ёлка")

    def test_custom_mapping_ru2en(self):
        self.assertEqual(convert_text("ёлка", mapping=APPLE_MAPPING), "\\krf")

    def test_custom_mapping_forced_direction(self):
        self.assertEqual(convert_text("ёлка", "ru2en", APPLE_MAPPING), "\\krf")
