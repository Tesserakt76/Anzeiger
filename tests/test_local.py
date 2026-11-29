import io
import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from anzeiger import i18n, local, net
from anzeiger.layout import ImageOp, TextOp, render_html
from anzeiger.pages import BOOKMARKS_URL


def links(page) -> list[str]:
    return [op.style.href for op in page.ops if isinstance(op, TextOp) and op.style.href]


class LocalFileTest(unittest.TestCase):
    """Lokale Dateien und Verzeichnisse (file:)."""

    def setUp(self):
        i18n.set_language("de")
        self.addCleanup(i18n.set_language, i18n.SOURCE)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.url = local.path_url(self.tmp.name)

    def test_user_url_turns_paths_into_file_urls(self):
        self.assertEqual(net.user_url("/tmp/a b.html"), "file:///tmp/a%20b.html")
        self.assertEqual(net.user_url("~/x/"), Path.home().as_uri() + "/x/")
        self.assertEqual(net.user_url("file:///etc/"), "file:///etc/")
        self.assertEqual(net.user_url("view-source:/tmp/a.html"), "view-source:file:///tmp/a.html")
        with mock.patch("os.getcwd", return_value="/home/m"):
            self.assertEqual(net.user_url("./a.html"), "file:///home/m/a.html")

    def test_reads_files_with_type_from_extension(self):
        (self.dir / "Seite ä.html").write_text("<title>T</title><p>Grüße</p>", encoding="utf-8")
        (self.dir / "notiz").write_bytes(b"nur Text")
        (self.dir / "daten.bin").write_bytes(b"\0\1\2")
        response = net.fetch(self.url + "/Seite%20%C3%A4.html#oben")
        self.assertEqual((response.status, response.content_type), (200, "text/html"))
        self.assertEqual(response.url, self.url + "/Seite%20%C3%A4.html")
        self.assertIn("Grüße", net.decode_body(response.body, response.charset))
        self.assertEqual(net.fetch(self.url + "/notiz").content_type, "text/plain")
        self.assertEqual(net.fetch(self.url + "/daten.bin").content_type, "application/octet-stream")

    def test_errors(self):
        with self.assertRaisesRegex(net.FetchError, "nicht gefunden"):
            net.fetch(self.url + "/fehlt.html")
        with self.assertRaisesRegex(net.FetchError, "anderen Rechnern"):
            net.fetch("file://server/freigabe/a.html")
        (self.dir / "gross.txt").write_bytes(b"x" * 2048)
        with self.assertRaisesRegex(net.FetchError, "zu groß"):
            net.fetch(self.url + "/gross.txt", max_bytes=1024)

    def test_directory_listing(self):
        (self.dir / "b.txt").write_bytes(b"x" * 1500)
        (self.dir / "A Ordner").mkdir()
        (self.dir / "c.html").write_text("<p>c</p>")
        (self.dir / ".versteckt").write_text("")
        response = net.fetch(self.url)   # ohne „/“ am Ende
        self.assertEqual(response.url, self.url + "/")
        page = render_html(net.decode_body(response.body, response.charset), response.url)
        base = self.url + "/"
        self.assertEqual(links(page), [base.rsplit("/", 2)[0] + "/", base + "A%20Ordner/", base + "b.txt",
                                       base + "c.html", base + ".versteckt"])
        text = "".join(op.text for op in page.ops if isinstance(op, TextOp))
        self.assertIn("1,5 KB", text)
        self.assertIn("1 versteckter Eintrag", text)
        self.assertEqual(page.title, self.tmp.name)

    def test_root_has_no_parent_link(self):
        response = net.fetch("file:///")
        page = render_html(net.decode_body(response.body, response.charset), response.url)
        self.assertNotIn("Übergeordnetes Verzeichnis", "".join(getattr(op, "text", "") for op in page.ops))

    def test_web_pages_cannot_reach_local_files(self):
        self.assertTrue(net.reaches_local("https://a.de/", "file:///etc/passwd"))
        self.assertTrue(net.reaches_local("https://a.de/", "view-source:file:///etc/passwd"))
        self.assertTrue(net.reaches_local(None, "file:///etc/passwd"))
        self.assertFalse(net.reaches_local("file:///home/a.html", "file:///etc/passwd"))
        self.assertFalse(net.reaches_local("https://a.de/", "https://b.de/"))
        with self.assertRaisesRegex(net.FetchError, "keine lokalen Dateien"):
            net.fetch("file:///etc/hostname", first_party="https://a.de/")

    def test_same_server_means_same_directory_or_below(self):
        page = "file:///home/m/doc/a.html"
        self.assertTrue(net.same_server(page, "file:///home/m/doc/bild.png"))
        self.assertTrue(net.same_server(page, "file:///home/m/doc/img/bild.png"))
        self.assertTrue(net.same_server("file:///home/m/doc/", "file:///home/m/doc/bild.png"))
        self.assertFalse(net.same_server(page, "file:///home/m/bild.png"))
        self.assertFalse(net.same_server(page, "file:///home/m/doc/../bild.png"))
        self.assertFalse(net.same_server(page, "file:///home/m/doc/%2e%2e/bild.png"))
        self.assertFalse(net.same_server(page, "file:///home/m/docs/bild.png"))
        self.assertFalse(net.same_server(page, "https://a.de/bild.png"))
        self.assertFalse(net.same_server("https://a.de/", "file:///home/m/doc/bild.png"))


class LocalTabTest(unittest.TestCase):
    """Lokale Dateien im echten Fenster."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.tmp.name, "LANGUAGE": "de"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(i18n.set_language, i18n.SOURCE)
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("keine grafische Anzeige")
        self.root.withdraw()
        from anzeiger.app import App
        self.app = App(self.root)
        self.root.update()

    def tearDown(self):
        try:
            self.app.close()
        except tk.TclError:
            pass
        self.tmp.cleanup()

    def test_links_to_local_files_only_from_local_and_builtin_pages(self):
        tab = self.app.tab
        with mock.patch.object(tab, "navigate") as navigate:
            tab._page_loaded("https://a.de/", render_html("<p>x</p>", "https://a.de/"))
            tab.follow_link("file:///etc/passwd")
            tab.follow_link("view-source:file:///etc/passwd")
            self.app.open_in_new_tab("file:///etc/passwd")
            navigate.assert_not_called()
            self.assertEqual(len(self.app.tabs), 1)
            self.assertIn("nicht auf lokale Dateien", tab.status_text)
            tab._page_loaded("file:///tmp/a.html", render_html("<p>x</p>", "file:///tmp/a.html"))
            tab.follow_link("file:///tmp/b.html")
            tab._page_loaded(BOOKMARKS_URL, render_html("<p>x</p>", BOOKMARKS_URL))
            tab.follow_link("file:///tmp/c.html")
        self.assertEqual([c.args[0] for c in navigate.call_args_list], ["file:///tmp/b.html", "file:///tmp/c.html"])

    def test_lock_shows_local_file(self):
        tab = self.app.tab
        tab._page_loaded("file:///tmp/a.html", render_html("<p>x</p>", "file:///tmp/a.html"))
        self.assertTrue(tab.local)
        self.assertIsNone(tab.secure)
        self.assertEqual(self.app.lock_label.cget("image")[0], str(self.app.lock_icons["local"]))
        self.assertIn("Lokale Datei", self.app._lock_text())
        tab._page_loaded("https://a.de/", render_html("<p>x</p>", "https://a.de/"))
        self.assertFalse(tab.local)

    def test_local_images_on_web_pages_cannot_be_loaded(self):
        tab = self.app.tab
        page = render_html('<p><img src="file:///home/m/x.png"> <img src="https://b.de/y.png"></p>',
                           "https://a.de/")
        with mock.patch("anzeiger.net.fetch") as fetch:
            tab._show(page)
            self.assertEqual(tab.view.blocked_images(), [1])
            tab.view.load_images([0, 1])
            self.root.update()
        self.assertEqual(tab.view.blocked_images(), [])   # nur das fremde Bild war nachladbar
        self.assertEqual([c.args[0] for c in fetch.call_args_list], ["https://b.de/y.png"])
        note = tab._image_note(page.url, next(op for op in page.ops if isinstance(op, ImageOp)))
        self.assertIn("Lokale Datei auf einer Webseite", note)

    def test_local_page_loads_own_images(self):
        folder = Path(self.tmp.name)
        out = io.BytesIO()
        Image.new("RGB", (4, 3), "red").save(out, "PNG")
        (folder / "bild.png").write_bytes(out.getvalue())
        (folder / "seite.html").write_text('<p><img src="bild.png"></p>')
        tab = self.app.tab
        tab.navigate(local.path_url(str(folder / "seite.html")))
        for _ in range(100):
            self.root.update()
            if tab.view.text.image_names():
                break
            self.root.after(20)
        self.assertTrue(tab.local)
        self.assertEqual(len(tab.view.text.image_names()), 1)


if __name__ == "__main__":
    unittest.main()
