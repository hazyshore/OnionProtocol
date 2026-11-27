import tempfile
import unittest
from pathlib import Path

from core.koi_loader.zipmod_remote import (
    list_zipmod_remote_sources,
    parse_sideloader_autoindex,
    parse_size_text,
    query_zipmod_remote_links,
    scrape_sideloader_source,
    upsert_zipmod_remote_source,
)


ROOT_HTML = """
<html><body>
<table>
<tr><th>Name</th><th>Last modified</th><th>Size</th></tr>
<tr><th><a href="?C=N;O=D">Name</a></th><th>Last modified</th><th>Size</th></tr>
<tr class="odd">
  <td class="indexcolname"><a href="../">Parent Directory</a></td>
  <td class="indexcollastmod"></td><td class="indexcolsize">-</td>
</tr>
<tr class="even">
  <td class="indexcolname"><a href="Author%20One/">Author One/</a></td>
  <td class="indexcollastmod">2026-06-01 10:00</td><td class="indexcolsize">-</td>
</tr>
<tr class="odd">
  <td class="indexcolname"><a href="loose.zipmod">loose.zipmod</a></td>
  <td class="indexcollastmod">2026-06-02 11:00</td><td class="indexcolsize">1.5M</td>
</tr>
<tr class="even">
  <td class="indexcolname"><a href="notes.txt">notes.txt</a></td>
  <td class="indexcollastmod">2026-06-03 12:00</td><td class="indexcolsize">8K</td>
</tr>
</table>
</body></html>
"""

AUTHOR_HTML = """
<html><body>
<table>
<tr class="odd">
  <td class="indexcolname"><a href="../">Parent Directory</a></td>
  <td class="indexcollastmod"></td><td class="indexcolsize">-</td>
</tr>
<tr class="even">
  <td class="indexcolname"><a href="cool%20mod.zipmod">cool mod.zipmod</a></td>
  <td class="indexcollastmod">2026-06-04 13:00</td><td class="indexcolsize">2G</td>
</tr>
<tr class="odd">
  <td class="indexcolname"><a href="archive.zip">archive.zip</a></td>
  <td class="indexcollastmod">2026-06-05 14:00</td><td class="indexcolsize">512K</td>
</tr>
</table>
</body></html>
"""


class ZipmodRemoteTests(unittest.TestCase):
    def test_parse_size_text_supports_common_units(self):
        self.assertEqual(parse_size_text("1.5M"), int(1.5 * 1024 * 1024))
        self.assertEqual(parse_size_text("2G"), 2 * 1024 * 1024 * 1024)
        self.assertEqual(parse_size_text("512K"), 512 * 1024)
        self.assertEqual(parse_size_text("-"), 0)

    def test_parse_sideloader_autoindex_reads_files_and_directories(self):
        entries = parse_sideloader_autoindex(ROOT_HTML, "https://mods.example/root/")

        self.assertEqual([entry.name for entry in entries], ["Author One", "loose.zipmod", "notes.txt"])
        self.assertTrue(entries[0].is_directory)
        self.assertFalse(entries[1].is_directory)
        self.assertEqual(entries[1].url, "https://mods.example/root/loose.zipmod")
        self.assertEqual(entries[1].size_bytes, int(1.5 * 1024 * 1024))

    def test_scrape_sideloader_source_recurses_and_stores_zipmod_links(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            cache_path = Path(raw_tmp) / "remote.sqlite3"
            source = upsert_zipmod_remote_source(
                source_key="sideloader_test",
                name="Sideloader Test",
                root_url="https://mods.example/root/",
                cache_path=cache_path,
            )
            pages = {
                "https://mods.example/root/": ROOT_HTML,
                "https://mods.example/root/Author%20One/": AUTHOR_HTML,
            }

            result = scrape_sideloader_source(
                source,
                cache_path=cache_path,
                fetcher=lambda url: pages[url],
                max_pages=10,
            )
            links = query_zipmod_remote_links(cache_path=cache_path)
            sources = list_zipmod_remote_sources(cache_path=cache_path)

            self.assertEqual(result.errors, [])
            self.assertEqual(result.visited_pages, 2)
            self.assertEqual(result.discovered_links, 3)
            self.assertEqual(result.stored_links, 3)
            self.assertEqual([link.name for link in links], ["archive.zip", "cool mod.zipmod", "loose.zipmod"])
            self.assertEqual(links[1].relative_path, "Author One/cool mod.zipmod")
            self.assertEqual(sources[0].last_status, "ok")

    def test_query_remote_links_filters_keyword(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            cache_path = Path(raw_tmp) / "remote.sqlite3"
            source = upsert_zipmod_remote_source(
                source_key="sideloader_test",
                root_url="https://mods.example/root/",
                cache_path=cache_path,
            )
            scrape_sideloader_source(
                source,
                cache_path=cache_path,
                fetcher=lambda url: {
                    "https://mods.example/root/": ROOT_HTML,
                    "https://mods.example/root/Author%20One/": AUTHOR_HTML,
                }[url],
            )

            links = query_zipmod_remote_links(keyword="cool", cache_path=cache_path)

            self.assertEqual(len(links), 1)
            self.assertEqual(links[0].name, "cool mod.zipmod")


if __name__ == "__main__":
    unittest.main()
