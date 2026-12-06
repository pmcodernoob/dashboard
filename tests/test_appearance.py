import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import appearance as a


class Device:
    def __init__(self):
        self.user = '0'
        self.identifier = '56123a9017abc123'
        self.enabled = '1'
        self.component = 'org.example/.Clock'
        self.received = {}
        self.stage = {}
        self.calls = []
        self.corrupt = self.reject_setting = False

    def __call__(self, *args, **kwargs):
        self.calls.append(args)
        if args == ('shell', 'getprop', 'ro.build.version.sdk'):
            return '30'
        if args == ('shell', 'am', 'get-current-user'):
            return self.user
        if args[:4] == ('shell','cmd','package','query-services'):
            return 'org.example/.Clock\norg.example/.Other'
        if args[:3] == ('shell', 'settings', '--user'):
            assert args[3] == self.user
            if args[4] == 'get':
                return {'android_id':self.identifier, 'screensaver_enabled':self.enabled,
                        'screensaver_components':self.component, 'screensaver_default_component':'null'}[args[6]]
            if args[6] == 'screensaver_components':
                self.component = args[7].strip("'") if args[4] == 'put' else 'null'
                return ''
            assert args[4:7] == ('put', 'secure', 'screensaver_enabled')
            if not self.reject_setting:
                self.enabled = args[7]
            return ''
        if args[:3] == ('shell','am','start'):
            return 'Status: ok'
        if args[0] == 'push':
            self.stage[args[2]] = Path(args[1]).read_bytes()
            return ''
        cmd = args[1] if args[0] == 'shell' else ''
        if cmd.startswith('content read'):
            name = cmd.split()[cmd.split().index('--uri')+1].rsplit('/',1)[1]
            data = self.received.get(name, b'')
            return hashlib.sha256(data).hexdigest() + '  -'
        if cmd.startswith('content write'):
            name = cmd.split()[cmd.split().index('--uri')+1].rsplit('/',1)[1]
            if not self.corrupt:
                self.received[name] = self.stage[cmd.split()[-1]]
            return ''
        if args[:3] == ('shell','rm','-f'):
            del self.stage[args[3]]
            return ''
        raise AssertionError(args)


def picture(content):
    return base64.b64encode(b'\xff\xd8\xff' + content + b'\xff\xd9').decode()


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = patch('appearance.app_data_dir',return_value=Path(self.tmp.name))
        self.addCleanup(root.stop)
        root.start()
        package = patch('appearance.find_launcher',return_value='org.example.home')
        self.addCleanup(package.stop)
        self.launcher = package.start()
        self.device = Device()

    def act(self, action, **kwargs):
        return a.handle(action, kwargs, self.device)

    def add(self, name='Mountain'):
        return self.act('wallpaper', name=name, image=picture(name.encode()),thumbnail=picture(b'small'))

    def test_input_and_action_errors_do_not_contact_tv(self):
        for action, payload in [('unknown',{}),('wallpaper',{'image':'%%%'}),('reuse-wallpaper',{'id':'../file'})]:
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.act(action, **payload)
        self.assertFalse(self.device.calls)

    def test_missing_launcher(self):
        self.launcher.return_value = None
        with self.assertRaisesRegex(ValueError, 'supported'):
            self.act('launcher-settings')

    def test_uploaded_picture_and_thumbnail_are_scoped_to_profile(self):
        item = self.add()
        data = a._picture(picture(b'Mountain'))
        self.assertEqual(self.device.received[item['filename']], data)
        self.assertFalse(self.device.stage)
        self.add()
        self.assertEqual(len([v for v in self.device.calls if v[0]=='push']), 1)
        items = self.act('gallery')['items']
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]['thumbnail'],picture(b'small'))
        self.assertEqual(items[0]['name'],'Mountain')
        self.device.identifier = 'bac321745678910a'
        self.assertEqual(self.act('gallery')['items'],[])
        with self.assertRaisesRegex(ValueError,'profile'):
            self.act('reuse-wallpaper',id=item['id'])

    def test_first_selection_opens_picker_later_selection_updates_same_slot(self):
        item = self.add('Dawn')
        first = self.act('reuse-wallpaper', id=item['id'])
        self.assertIn('once',first['message'])
        self.assertIn('/com.gathin.tvhome.MainActivity', self.device.calls[-1][-1])
        self.assertNotIn('-S', self.device.calls[-1])
        second = self.add('Dusk')
        again = self.act('reuse-wallpaper',id=second['id'])
        self.assertEqual(first['filename'],again['filename'])
        self.assertEqual(self.device.received[first['filename']],a._picture(picture(b'Dusk')))
        self.assertIn('-S', self.device.calls[-1])
        self.assertEqual(len(self.device.received),3)

    def test_corrupt_upload_is_not_cached_and_staging_is_removed(self):
        self.device.corrupt=True
        with self.assertRaisesRegex(ValueError,'verify'):
            self.add()
        self.assertFalse(self.device.stage)
        self.assertFalse(self.act('gallery')['items'])

    def test_legacy_upload_writes_the_active_users_collection(self):
        image=a._picture(picture(b'Legacy'))
        digest=hashlib.sha256(image).hexdigest()
        adb=Mock(side_effect=['28', '', '', '', digest + '  file', ''])
        a._save(adb,'org.example.home','10',image,'Dashboard-test.jpg')
        write=adb.call_args_list[3].args[1]
        self.assertIn('/storage/emulated/10/Android/data/org.example.home/files/wallpapers',write)
        self.assertIn('&& mv ',write)

    def test_profile_without_stable_id_does_not_mix_galleries(self):
        self.device.identifier = 'null'
        with self.assertRaisesRegex(ValueError,'stable'):
            self.add()
        self.assertFalse(self.device.received)

    def test_native_screensaver_info_and_verified_change(self):
        self.assertEqual(self.act('saver-state')['component'],'org.example/.Clock')
        self.assertFalse(self.act('saver-enabled', user=0, previous=True, enabled=False)['enabled'])
        self.assertEqual(self.device.enabled,'0')
        self.assertFalse(any('timeout' in ' '.join(args) for args in self.device.calls))

    def test_disable_preserves_stale_and_unreadable_state(self):
        for user,raw in ((10,'1'),(0,'0'),(0,'null')):
            self.device.enabled=raw
            with self.assertRaisesRegex(ValueError,'changed or is unavailable'):
                self.act('saver-enabled',user=user,previous=True,enabled=False)
        self.assertFalse(any('put' in args for args in self.device.calls))

    def test_can_select_an_installed_service_and_return_to_tv_default(self):
        self.act('saver-choice',user=0,previous='org.example/.Clock',component='org.example/.Other')
        self.assertEqual(self.act('saver-state')['component'],'org.example/.Other')
        self.act('saver-choice',user=0,previous='org.example/.Other',component=None)
        self.assertIsNone(self.act('saver-state')['configured'])
        self.assertEqual(self.device.enabled,'1')

    def test_unlisted_dream_and_stale_choice_are_refused(self):
        for component, previous in [('org.unlisted/.Clock','org.example/.Clock'),('org.example/.Other',None)]:
            with self.assertRaises(ValueError):
                self.act('saver-choice',user=0,previous=previous,component=component)
        self.assertFalse(any('put' in args for args in self.device.calls))

    def test_screensaver_write_is_verified(self):
        self.device.reject_setting=True
        with self.assertRaisesRegex(ValueError,'did not confirm'):
            self.act('saver-enabled',user=0,previous=True,enabled=False)

    def test_system_picker_falls_back_to_display(self):
        adb=Mock(side_effect=['10', ValueError('Unsupported'), 'Status: ok'])
        self.assertIn('Display settings',a.handle('screensaver',{},adb)['message'])
        self.assertIn('10', adb.call_args.args)

    def test_no_native_picker_guides_to_tv(self):
        with self.assertRaisesRegex(ValueError,'Ambient mode'):
            a.handle('screensaver',{},Mock(side_effect=['0', RuntimeError('Unsupported'), RuntimeError('Unsupported')]))
