import sys
import unittest
from unittest import mock

from scripts import serve


class ReloadPatchTests(unittest.TestCase):
    """scripts.serve: on Windows a reload ends the old worker directly, never by Ctrl+C."""

    def setUp(self) -> None:
        from uvicorn.supervisors.basereload import BaseReload

        original = BaseReload.restart
        self.addCleanup(setattr, BaseReload, "restart", original)
        self.BaseReload = BaseReload

    @unittest.skipUnless(sys.platform == "win32", "the patch applies on Windows only")
    def test_reload_ends_the_old_worker_and_starts_a_new_one(self) -> None:
        self.assertTrue(serve.patch_reload())
        old, new = mock.Mock(), mock.Mock()
        old.is_alive.return_value = False
        reloader = mock.Mock(process=old)
        with mock.patch("uvicorn._subprocess.get_subprocess", return_value=new), \
             mock.patch("os.kill") as kill:
            self.BaseReload.restart(reloader)
        old.terminate.assert_called_once()
        kill.assert_not_called()  # no console-wide Ctrl+C
        new.start.assert_called_once()
        self.assertIs(reloader.process, new)

    def test_other_systems_keep_uvicorn_as_it_is(self) -> None:
        before = self.BaseReload.restart
        with mock.patch.object(serve.sys, "platform", "linux"):
            self.assertFalse(serve.patch_reload())
        self.assertIs(self.BaseReload.restart, before)


if __name__ == "__main__":
    unittest.main()
