"""Negative tests for the one-release exception; no website or product execution."""
import copy
import json
from pathlib import Path
import unittest
import zipfile
from release_126_exception import validate_report, archived

class Policy(unittest.TestCase):
    def setUp(self):
        self.root = Path('release-evidence')
        with zipfile.ZipFile(self.root / 'verification.zip') as z:
            self.values = [json.loads(z.read(name)) for name in (
                'christmas-youtube-results/report.json',
                'christmas-youtube-results/watch-before-address-click.json',
                'christmas-youtube-results/final.json',
                'christmas-native-results/report.json')]

    def reject(self, edit):
        values = copy.deepcopy(self.values)
        edit(values)
        with self.assertRaises((ValueError, KeyError)):
            validate_report(*values)

    def test_exact_record_stays_blocked(self):
        validate_report(*self.values)
        self.assertEqual(archived(self.root)['status'], 'blocked')

    def test_fake_pass_rejected(self):
        self.reject(lambda x:x[0].update(status='passed'))

    def test_other_stage_rejected(self):
        self.reject(lambda x:x[0].update(stage='watch'))

    def test_other_source_rejected(self):
        self.reject(lambda x:x[0].update(source_sha='0'*40))

    def test_other_failure_rejected(self):
        self.reject(lambda x:x[0].update(error='timeout'))

    def test_missing_watch_success_rejected(self):
        self.reject(lambda x:x[0].update(checks=[]))

    def test_truncated_copy_rejected(self):
        self.reject(lambda x:x[0]['steps'][1].update(copied='https://www.youtube.com/'))

    def test_focused_address_rejected(self):
        def edit(x):
            for item in x[1]['items']:
                if item.get('id')=='address':item['focused']=True
        self.reject(edit)

    def test_missing_restriction_rejected(self):
        self.reject(lambda x:x[2].update(items=[]))

    def test_native_failure_rejected(self):
        self.reject(lambda x:x[3].update(status='failed'))

if __name__=='__main__':unittest.main()
