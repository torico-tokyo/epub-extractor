import os
import stat
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from epub_extractor.epub_extractor import EpubExtractor

UNIX = 3

CONTAINER_XML = '''<?xml version="1.0"?>
<container version="1.0"
 xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="item/standard.opf"
 media-type="application/oebps-package+xml"/></rootfiles>
</container>'''

STANDARD_OPF = '''<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
<metadata/>
<manifest><item id="p1" href="image/p1.jpg" media-type="image/jpeg"/></manifest>
<spine><itemref idref="p1"/></spine>
</package>'''

JPEG = b'dummy-jpeg'


class EpubExtractorTest(unittest.TestCase):
    def setUp(self):
        work_dir = tempfile.TemporaryDirectory()
        self.addCleanup(work_dir.cleanup)
        self.epub_path = os.path.join(work_dir.name, 'test.epub')
        self.output_dir = os.path.join(work_dir.name, 'output')
        # 展開先が残っていないことを、他のプロセスの影響を受けずに確かめる
        self.temp_root = os.path.join(work_dir.name, 'temp')
        os.mkdir(self.temp_root)
        patcher = patch('tempfile.tempdir', self.temp_root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _make_epub(self, file_mode, dir_mode):
        entries = [
            ('META-INF/', b''),
            ('META-INF/container.xml', CONTAINER_XML),
            ('item/', b''),
            ('item/standard.opf', STANDARD_OPF),
            ('item/image/', b''),
            ('item/image/p1.jpg', JPEG),
        ]
        with zipfile.ZipFile(self.epub_path, 'w') as z:
            for name, body in entries:
                info = zipfile.ZipInfo(name)
                info.create_system = UNIX
                mode = dir_mode if name.endswith('/') else file_mode
                info.external_attr = mode << 16
                z.writestr(info, body)
                # writestr は権限が 0 だと 0o600 を補うので、書いた後に戻す
                info.external_attr = mode << 16

    def test_extracts_images_regardless_of_permissions_in_zip(self):
        for file_mode, dir_mode in [
            (0, 0),
            (stat.S_IFREG | 0o644, stat.S_IFDIR | 0o755),
        ]:
            with self.subTest(file_mode=oct(file_mode)):
                # Arrange
                self._make_epub(file_mode, dir_mode)
                with zipfile.ZipFile(self.epub_path) as z:
                    info = z.getinfo('META-INF/container.xml')
                    self.assertEqual(file_mode, info.external_attr >> 16)

                # Act
                extractor = EpubExtractor(self.epub_path)
                extractor.extract_images(
                    self.output_dir, delete_exists_dir=True
                )
                extractor.close(fail_silently=False)

                # Assert
                with open(
                    os.path.join(self.output_dir, '00001.jpg'), 'rb'
                ) as f:
                    self.assertEqual(JPEG, f.read())
                self.assertEqual([], os.listdir(self.temp_root))

    def test_does_not_change_permissions_outside_of_temp_dir(self):
        # Arrange
        outside_path = os.path.join(self.temp_root, 'outside')
        with open(outside_path, 'w'):
            pass
        os.chmod(outside_path, 0o400)
        self._make_epub(0, 0)
        with zipfile.ZipFile(self.epub_path, 'a') as z:
            info = zipfile.ZipInfo('item/link')
            info.create_system = UNIX
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, outside_path)

        # Act
        extractor = EpubExtractor(self.epub_path)

        # Assert
        link_path = os.path.join(extractor.temp_dir, 'item', 'link')
        self.assertTrue(os.path.islink(link_path))
        self.assertEqual(0o400, stat.S_IMODE(os.stat(outside_path).st_mode))
        extractor.close(fail_silently=False)


if __name__ == '__main__':
    unittest.main()
