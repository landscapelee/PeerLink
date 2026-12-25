"""Offline regression tests for local path proposals and the reader's empty state."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import file_reader

HERE = Path(__file__).resolve().parent


@unittest.skipUnless(shutil.which('node'), 'Node.js is needed for the composer tests')
class ComposerPaths(unittest.TestCase):
    def parse(self, message):
        html = (HERE / 'view.html').read_text(encoding='utf-8')
        js = html[html.index('function localPaths('):html.index('function proposePaths(')]
        js += '\nconsole.log(JSON.stringify(localPaths(' + json.dumps(message) + ')))'
        return json.loads(subprocess.check_output(['node', '-'], input=js.encode('utf-8'), timeout=10))

    def test_sentence_does_not_become_part_of_the_path(self):
        folder = r'E:\素材 示例\参考案例'
        for tail in (' 里面的视频', ' 里的两个视频', ' 下的文件', ' 中的图片', ' 目录下的文档'):
            with self.subTest(tail=tail):
                self.assertEqual(self.parse('请查看 ' + folder + tail + '，然后讨论怎么实现。'), [folder])

    def test_literal_names_and_subfolders_survive(self):
        folder = r'D:\素材 示例\参考案例 里面的视频'
        for start, end in [('“','”'), ('"','"'), ("'", "'"), ('`','`')]:
            with self.subTest(start=start):
                self.assertEqual(self.parse('请查看' + start + folder + end + '里的内容。'), [folder])
        for name in [folder + r'\样例.mp4', folder + '.mp4', r'D:\素材 示例\项目 文件夹', r'D:\目录\房间里面的视频']:
            with self.subTest(name=name):
                self.assertEqual(self.parse(name), [name])

    def test_multiple_paths_and_urls(self):
        self.assertEqual(self.parse('看一下（E:/素材/参考案例）和 D:/文件 夹 中的图片。'), ['E:/素材/参考案例','D:/文件 夹'])
        self.assertEqual(self.parse('https://example.org/a'), [])


class ReaderErrors(unittest.TestCase):
    def test_missing_path_is_not_reported_as_access_denied(self):
        with tempfile.TemporaryDirectory(dir=HERE) as home:
            result = file_reader.scan([str(Path(home) / '不存在 里面的视频')])
            self.assertFalse(result['files'])
            self.assertIn('路径不存在', ' '.join(result['skips']))

    def test_permission_error_is_identifiable(self):
        with patch.object(Path, 'lstat', side_effect=PermissionError()):
            result = file_reader.scan([str(HERE / 'folder')])
            self.assertIn('权限', ' '.join(result['skips']))
