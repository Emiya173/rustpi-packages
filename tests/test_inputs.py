import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('prepare', ROOT / 'ci/prepare.py')
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


class InputTests(unittest.TestCase):
    def test_kernel_source_version_and_stable_patch_selection(self):
        base = 'https://www.kernel.org/pub/linux/kernel/v7.x/'
        archive = base + 'linux-7.3.tar.xz'
        self.assertEqual(prepare.kernel_source_plan('7.3', 'linux-7.3', [archive]),
                         ('linux-7.3', [archive], '', False))
        patch = base + 'patch-7.3.1.xz'
        self.assertEqual(prepare.kernel_source_plan('7.3.1', 'linux-7.3', [archive, patch]),
                         ('linux-7.3', [archive, patch], 'patch-7.3.1.xz', False))
        # Regression: ALARM 7.3.1 commented out its stable patch source.
        full = base + 'linux-7.3.1.tar.xz'
        self.assertEqual(prepare.kernel_source_plan('7.3.1', 'linux-7.3', [archive]),
                         ('linux-7.3.1', [full], '', True))
        self.assertEqual(prepare.kernel_source_plan('7.3.1', 'linux-7.3.1', [full]),
                         ('linux-7.3.1', [full], '', False))
        with self.assertRaises(ValueError):
            prepare.kernel_source_plan('7.3.1', 'linux-7.3', [archive, base + 'patch-7.3.2.xz'])
        with self.assertRaises(ValueError):
            prepare.kernel_source_plan('7.3.1', 'linux-7.2', [base + 'linux-7.2.tar.xz'])

    def test_kernel_checksums_accept_both_formats_and_prefer_sha256(self):
        import hashlib
        data = b'kernel'
        for alg in ('md5', 'sha256'):
            value = hashlib.new(alg, data).hexdigest()
            recipe = f'{alg}sums=("{value}")'
            algorithm, checksums = prepare.kernel_checksums(recipe, ['kernel'])
            self.assertEqual((algorithm, checksums), (alg, [value]))
            prepare.verify_kernel_checksum(data, checksums[0], algorithm, 'kernel')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                prepare.verify_kernel_checksum(b'wrong', checksums[0], algorithm, 'kernel')
        both = f'md5sums=("{"a"*32}")\nsha256sums=("{"b"*64}")'
        self.assertEqual(prepare.kernel_checksums(both, ['kernel']), ('sha256', ['b'*64]))

    def test_kernel_checksums_reject_bad_inputs(self):
        for recipe in ('sha256sums=("SKIP")', 'sha256sums=("a")',
                       'sha256sums=()', 'md5sums=()', ''):
            with self.assertRaises(ValueError):
                prepare.kernel_checksums(recipe, ['kernel'])

    def test_kernel_release_includes_zero_sublevel(self):
        for version, pkgrel, expected in (
            ('7.3', '1', '7.3.0-1'),
            ('7.3.1', '1.1', '7.3.1-1.1'),
            ('7.2.12', '1', '7.2.12-1'),
        ):
            self.assertEqual(prepare.kernel_release(version, pkgrel),
                             expected + '-aarch64-emiya-rustpi')

    def test_kernel_patch_requires_a_reviewed_series(self):
        for version in ('7.3', '7.3.1', '7.3.12'):
            prepare.check_kernel_series(version, '7.3')
        for version in ('7.2.12', '7.4', '7.30', '7.3rc1'):
            with self.assertRaisesRegex(ValueError, 'needs a reviewed rebase'):
                prepare.check_kernel_series(version, '7.3')

    def test_upstream_arrays_keep_git_tag_and_quoted_paths(self):
        text = '''source=(git+https://example.org/a.git?signed#tag=n${pkgver}
          '0001-a.patch' "config")'''
        self.assertEqual(prepare.array(text, 'source'),
                         ['git+https://example.org/a.git?signed#tag=n${pkgver}', '0001-a.patch', 'config'])

    def test_versions_are_literal_and_missing_values_fail(self):
        self.assertEqual(prepare.scalar('pkgver="7.2.12"\npkgrel=1\n', 'pkgver'), '7.2.12')
        with self.assertRaises(ValueError):
            prepare.scalar('pkgver=$(untrusted-command)', 'pkgver')

    def test_build_outputs_do_not_change_recipe_identity(self):
        old_root = prepare.ROOT
        with tempfile.TemporaryDirectory() as d:
            prepare.ROOT = Path(d)
            p = prepare.ROOT / 'packages/example'
            p.mkdir(parents=True)
            (p / 'PKGBUILD').write_text('pkgver=1\n')
            baseline = prepare.package_digest('example')
            for dirname in ('src', 'pkg', '__pycache__'):
                (p / dirname).mkdir()
                (p / dirname / 'binary').write_bytes(b'unrelated output')
            (p / 'example-1-1-any.pkg.tar.zst').write_bytes(b'archive')
            (p / '.SRCINFO').write_text('generated metadata')
            self.assertEqual(prepare.package_digest('example'), baseline)
            (p / 'PKGBUILD').write_text('pkgver=2\n')
            self.assertNotEqual(prepare.package_digest('example'), baseline)
        prepare.ROOT = old_root

    def test_kernel_triplet_is_generated_from_one_version(self):
        recipe = (ROOT / 'packages/kernel/PKGBUILD').read_text()
        self.assertIn('pkgname=("$pkgbase" "$pkgbase-headers" "$pkgbase-rknpu")', recipe)
        self.assertEqual(recipe.count('depends=("$pkgbase=$pkgver-$pkgrel"'), 2)
        self.assertIn('--fuzz=0', recipe)


if __name__ == '__main__':
    unittest.main()
