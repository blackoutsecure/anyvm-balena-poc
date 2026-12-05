import struct
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]


class MarketplaceAssets(unittest.TestCase):
    def test_published_images_have_expected_dimensions(self):
        for path, size in (("logo.png", (512, 512)), ("assets/marketplace-banner.png", (1200, 630))):
            with self.subTest(path=path):
                header = (ROOT / path).read_bytes()[:24]
                self.assertEqual(header[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(struct.unpack(">II", header[16:24]), size)
        manifest = (ROOT / "balena.yml").read_text()
        self.assertRegex(
            manifest,
            r"https://raw\.githubusercontent\.com/blackoutsecure/anyvm-balena-poc/[0-9a-f]{40}/logo\.png",
        )

    def test_banner_source_references_packaged_artwork(self):
        root = ET.parse(ROOT / "assets/marketplace-banner.svg").getroot()
        image = root.find("{http://www.w3.org/2000/svg}image")
        self.assertIsNotNone(image)
        self.assertTrue((ROOT / "assets" / image.attrib["href"]).is_file())


if __name__ == "__main__":
    unittest.main()
