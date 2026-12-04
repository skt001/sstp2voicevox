import contextlib
import io
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import script2voicevox
import sstp2script


class ConvertTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.txt_queue = self.root / "txt_queue"
        self.txt_done = self.root / "txt_done"
        self.voice_queue = self.root / "voice_queue"
        for folder in (self.txt_queue, self.txt_done, self.voice_queue):
            folder.mkdir()
        self.text_file = self.txt_queue / (
            "00000000-0000-7000-8000-000000000001_3.txt")
        self.text_file.write_text("一文。二文。", encoding="utf-8")

    def test_synthesis_failure_does_not_publish_partial_wavs(self) -> None:
        with patch(
                "script2voicevox.synthesize",
                side_effect=[b"wav", RuntimeError("engine unavailable")]):
            with contextlib.redirect_stderr(io.StringIO()):
                result = script2voicevox.convert(
                    "http://engine", self.txt_queue, self.txt_done,
                    self.voice_queue, script2voicevox.Uuid7())

        self.assertFalse(result)
        self.assertTrue(self.text_file.exists())
        self.assertEqual(list(self.voice_queue.glob("*.wav")), [])
        self.assertEqual(list(self.voice_queue.iterdir()), [])

        with patch("script2voicevox.synthesize", return_value=b"wav"):
            self.assertTrue(script2voicevox.convert(
                "http://engine", self.txt_queue, self.txt_done,
                self.voice_queue, script2voicevox.Uuid7()))

        self.assertEqual(len(list(self.voice_queue.glob("*.wav"))), 2)
        self.assertFalse(self.text_file.exists())


class PlayTests(unittest.TestCase):
    def test_windows_auto_player_uses_winsound(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            wav = Path(temp_dir) / "sample.wav"
            winsound = types.ModuleType("winsound")
            winsound.SND_FILENAME = 1
            winsound.PlaySound = Mock()

            with patch.dict("sys.modules", {"winsound": winsound}):
                with patch(
                        "script2voicevox.platform.system",
                        return_value="Windows"):
                    result = script2voicevox.play_one("auto", wav)

            self.assertEqual(result, 0)
            winsound.PlaySound.assert_called_once_with(
                str(wav), winsound.SND_FILENAME)

    def test_non_windows_auto_player_uses_aplay(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            wav = Path(temp_dir) / "sample.wav"
            completed = types.SimpleNamespace(returncode=0)

            with patch(
                    "script2voicevox.platform.system",
                    return_value="Linux"):
                with patch(
                        "script2voicevox.subprocess.run",
                        return_value=completed) as run:
                    result = script2voicevox.play_one("auto", wav)

            self.assertEqual(result, 0)
            run.assert_called_once_with(["aplay", str(wav)])

    def test_player_oserror_is_reported_as_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            voice_queue = root / "voice_queue"
            voice_done = root / "voice_done"
            voice_queue.mkdir()
            voice_done.mkdir()
            wav = voice_queue / "sample.wav"
            wav.write_bytes(b"wav")

            with patch(
                    "script2voicevox.play_one",
                    side_effect=PermissionError("permission denied")):
                with contextlib.redirect_stderr(io.StringIO()):
                    result = script2voicevox.play(
                        voice_queue, voice_done, "player")

            self.assertFalse(result)
            self.assertTrue(wav.exists())
            self.assertEqual(list(voice_done.iterdir()), [])


class QueuePathTests(unittest.TestCase):
    def test_defaults_and_explicit_paths_in_both_entry_points(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            executable_dir = Path(temp_dir) / "app"
            executable = executable_dir / "program.exe"
            cases = (
                (sstp2script, [], [Path("txt_queue")]),
                (sstp2script, ["--out", "custom"], [Path("custom")]),
                (script2voicevox, [], [
                    Path("txt_queue"), Path("txt_done"),
                    Path("voice_queue"), Path("voice_done")]),
                (script2voicevox, ["--voice-done", "custom"], [
                    Path("txt_queue"), Path("txt_done"),
                    Path("voice_queue"), Path("custom")]),
            )
            for frozen in (False, True):
                for module, options, expected in cases:
                    with self.subTest(frozen=frozen, module=module.__name__,
                                      options=options):
                        paths = [
                            executable_dir / path
                            if frozen and path != Path("custom") else path
                            for path in expected
                        ]
                        with patch("sys.frozen", frozen, create=True), \
                                patch("sys.executable", str(executable)), \
                                patch("sys.argv", ["program", *options]), \
                                patch.object(Path, "mkdir", autospec=True) as mkdir, \
                                patch("sstp2script.socket.socket") as socket, \
                                patch("script2voicevox.convert",
                                      side_effect=KeyboardInterrupt), \
                                contextlib.redirect_stdout(io.StringIO()):
                            socket.return_value.accept.side_effect = KeyboardInterrupt
                            self.assertEqual(module.main(), 0)
                        self.assertEqual(
                            [call.args[0] for call in mkdir.call_args_list], paths)

if __name__ == "__main__":
    unittest.main()
