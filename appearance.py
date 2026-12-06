"""Wallpaper collection and Android screensaver controls for the paired TV."""
import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import tempfile
from pathlib import Path

from launcher_target import find_launcher
from paths import app_data_dir

PACKAGE = 'com.gathin.tvhome'
MAX_BYTES = 8 * 1024 * 1024
PAGE_SIZE = 12
THUMB_BYTES = 64 * 1024


def _launcher(adb):
    package = find_launcher(adb)
    if not package:
        raise ValueError('Connect a TV with a supported CleanYourTV Home installation to change its wallpaper.')
    return package


def _open(adb, action, component=None, restart=False, user=None):
    args = ['shell', 'am', 'start', '-W']
    if user is not None:
        args += ['--user', user]
    if restart:
        args += ['-S', '-c', 'android.intent.category.HOME']
    args += ['-a', action]
    if component:
        args += ['-n', component]
    try:
        output = adb(*args, timeout=30).lower()
    except (RuntimeError, ValueError) as error:
        if getattr(error, 'status', 502) != 502:
            raise
        return False
    return ('error' not in output and 'exception' not in output and
            ('status: ok' in output or 'warning: activity not started' in output))


def _picker(adb, package, user=None):
    return _open(adb, PACKAGE + '.action.LAUNCHER_SETTINGS', package + '/' + PACKAGE + '.MainActivity', user=user)


def _picture(encoded, limit=MAX_BYTES):
    if not isinstance(encoded, str) or len(encoded) > 4 * ((limit + 2) // 3):
        raise ValueError('Choose a smaller picture (up to 8 MB after conversion).')
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError('The picture could not be decoded.') from None
    if len(data) > limit or not data.startswith(b'\xff\xd8\xff') or not data.endswith(b'\xff\xd9'):
        raise ValueError('Choose a JPEG, PNG or WebP that your browser can display.')
    return data


def _save(adb, package, user, data, name):
    digest = hashlib.sha256(data).hexdigest()
    uri = 'content://' + package + '.theme/wallpapers/' + name
    sdk = adb('shell', 'getprop', 'ro.build.version.sdk')
    if not sdk.isdigit():
        raise ValueError('Could not identify the Android version.')
    legacy = int(sdk) < 29
    folder = '/storage/emulated/' + user + '/Android/data/' + package + '/files/wallpapers'
    dest = folder + '/' + name
    if legacy:
        check = 'toybox sha256sum ' + dest + ' 2>/dev/null || true'
    else:
        check = 'content read --user ' + user + ' --uri ' + uri + ' 2>/dev/null | toybox sha256sum'
    if adb('shell', check).split()[:1] == [digest]:
        return
    stage = '/data/local/tmp/dashboard-' + secrets.token_hex(12) + '.jpg'
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / 'picture.jpg'
        src.write_bytes(data)
        try:
            adb('push', str(src), stage, timeout=45)
            if legacy:
                # The pre-Android 10 content command cannot write. Publish via a temporary
                # file in the writable launcher collection; a failed copy leaves the old slot intact.
                temp = folder + '/.' + secrets.token_hex(12)
                write = ('mkdir -p ' + folder + ' && cp ' + stage + ' ' + temp +
                         ' && mv ' + temp + ' ' + dest + ' || { rm -f ' + temp + '; exit 1; }')
            else:
                write = 'content write --user ' + user + ' --uri ' + uri + ' < ' + stage
            output = adb('shell', write, timeout=45)
            if ('error' in output.lower() or 'exception' in output.lower()
                    or adb('shell', check, timeout=45).split()[:1] != [digest]):
                raise ValueError('The TV could not verify this wallpaper. Check that this launcher supports theme uploads.')
        finally:
            try:
                adb('shell', 'rm', '-f', stage)
            except (RuntimeError, ValueError):
                pass


def _user(adb):
    raw = adb('shell', 'am', 'get-current-user')
    if not re.fullmatch(r'\d{1,6}', raw):
        raise ValueError('The TV did not identify the active Android profile.')
    return raw


def _secure(adb, user, key):
    value = adb('shell', 'settings', '--user', user, 'get', 'secure', key)
    return value if value and value != 'null' else None


def _gallery_dir(adb, package, user):
    identifier = _secure(adb, user, 'android_id')
    if not identifier or not re.fullmatch('[a-fA-F0-9]{16}', identifier) or int(identifier, 16) == 0:
        raise ValueError('The TV did not provide a stable profile ID for its saved wallpaper gallery.')
    key = hashlib.sha256((package + '/' + user + '/' + identifier.lower()).encode()).hexdigest()
    return app_data_dir() / 'wallpapers' / key


def _atomic(path, data):
    fd, slot = tempfile.mkstemp(dir=path.parent)
    temp = Path(slot)
    try:
        with os.fdopen(fd, 'wb') as file:
            file.write(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _cache(directory, picture, thumb, label):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    item = hashlib.sha256(picture).hexdigest()
    if not (directory / (item + '.jpg')).is_file():
        _atomic(directory / (item + '.jpg'), picture)
    _atomic(directory / (item + '.preview'), thumb)
    _atomic(directory / (item + '.json'), json.dumps({'name':label}).encode())
    return item


def _items(directory, page):
    if type(page) is not int or page < 0:
        raise ValueError('Invalid wallpaper page.')
    paths = sorted(directory.glob('*.json'), key=lambda file: file.stat().st_mtime, reverse=True)
    items = []
    for path in paths[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
        if not re.fullmatch('[a-f0-9]{64}', path.stem):
            continue
        try:
            metadata = json.loads(path.read_text(encoding='utf8'))
            thumb = path.with_suffix('.preview').read_bytes()
            if (len(thumb) > THUMB_BYTES or not isinstance(metadata, dict) or
                    not isinstance(metadata.get('name'), str) or not path.with_suffix('.jpg').is_file()):
                continue
            items.append({'id':path.stem, 'name':metadata['name'], 'filename':'Dashboard-' + path.stem[:12] + '.jpg',
                          'thumbnail':base64.b64encode(thumb).decode()})
        except (OSError, ValueError):
            continue
    return {'items':items, 'more':len(paths) > (page + 1) * PAGE_SIZE}


def _slot(directory):
    key = directory / 'selected-slot'
    try:
        name = key.read_text(encoding='ascii')
    except FileNotFoundError:
        name = 'Dashboard-selected-' + secrets.token_hex(6) + '.jpg'
        # The first launcher window to create this file owns the selected name.
        try:
            with key.open('x', encoding='ascii') as out:
                out.write(name)
        except FileExistsError:
            name = key.read_text(encoding='ascii')
    if not re.fullmatch(r'Dashboard-selected-[a-f0-9]{12}\.jpg', name):
        raise ValueError('The saved wallpaper slot is invalid.')
    return name


COMPONENT = re.compile(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*/[.A-Za-z_$][A-Za-z0-9_.$]*')


def _dream_services(adb, user):
    try:
        output = adb('shell', 'cmd', 'package', 'query-services', '--user', user, '--components',
                     '-a', 'android.service.dreams.DreamService')
    except (RuntimeError, ValueError) as error:
        if getattr(error, 'status', 502) != 502:
            raise
        return []
    return sorted({line.strip() for line in output.splitlines() if COMPONENT.fullmatch(line.strip())})


def _saver_state(adb):
    user = _user(adb)
    enabled = _secure(adb, user, 'screensaver_enabled')
    configured = _secure(adb, user, 'screensaver_components')
    readable = configured is None or all(COMPONENT.fullmatch(value) for value in configured.split(','))
    component = configured or _secure(adb, user, 'screensaver_default_component')
    if component and not all(COMPONENT.fullmatch(value) for value in component.split(',')):
        component = None
    return {'user':int(user), 'enabled':{'0':False,'1':True}.get(enabled), 'component':component,
            'configured': configured if readable else None, 'services': _dream_services(adb, user) if readable else []}


def _choose_saver(adb, payload):
    state = _saver_state(adb)
    if (type(payload.get('user')) is not int or payload['user'] != state['user'] or
            'previous' not in payload or payload['previous'] != state['configured']):
        raise ValueError('The TV screensaver selection has changed. Refresh before saving.')
    selected = payload.get('component')
    if not state['services'] or not (selected in state['services'] or ('component' in payload and selected is None)):
        raise ValueError('Choose an installed screensaver listed by the TV.')
    if selected != state['configured']:
        user = str(state['user'])
        if selected is None:
            output = adb('shell', 'settings', '--user', user, 'delete', 'secure', 'screensaver_components')
        else:
            # ADB shell joins tokens; quote a valid class name to preserve nested-class dollar signs.
            output = adb('shell', 'settings', '--user', user, 'put', 'secure', 'screensaver_components',
                         "'" + selected + "'")
        if ('error' in output.lower() or 'exception' in output.lower() or
                _secure(adb, user, 'screensaver_components') != selected):
            raise ValueError('Android did not confirm this screensaver selection. Use TV settings.')
    return {'ok':True, 'message':'Android screensaver selection saved.'}


def handle(action, payload, adb, target=None):
    """Operate on one selected ADB transport. Cache keys come from the TV and active profile."""
    if action == 'screensaver':
        user = _user(adb)
        if _open(adb, 'android.settings.DREAM_SETTINGS', user=user):
            return {'ok': True, 'message': 'Screensaver settings are open on your TV.'}
        if _open(adb, 'android.settings.DISPLAY_SETTINGS', user=user):
            return {'ok': True, 'message': 'Display settings are open. Look for Screensaver or Ambient mode.'}
        raise ValueError('On the TV, open Settings → Device Preferences or System → Ambient mode.')
    if action == 'saver-choice':
        return _choose_saver(adb, payload)
    if action == 'saver-state':
        return {'ok':True, **_saver_state(adb)}
    if action == 'saver-enabled':
        desired, previous, user = payload.get('enabled'), payload.get('previous'), payload.get('user')
        if type(desired) is not bool or type(previous) is not bool or type(user) is not int:
            raise ValueError('Refresh the screensaver status before changing it.')
        state = _saver_state(adb)
        if state['enabled'] is None or state['enabled'] != previous or state['user'] != user:
            raise ValueError('Screensaver state changed or is unavailable. Refresh before saving.')
        if desired != previous:
            output = adb('shell', 'settings', '--user', str(user), 'put', 'secure', 'screensaver_enabled', str(int(desired)))
            if 'error' in output.lower() or 'exception' in output.lower() or _secure(adb, str(user), 'screensaver_enabled') != str(int(desired)):
                raise ValueError('Android did not confirm this change. Use the TV screensaver settings.')
        return {'ok':True, 'enabled':desired, 'message':'Android screensaver setting saved.'}
    if action == 'launcher-settings':
        if _picker(adb, _launcher(adb), _user(adb)):
            return {'ok':True, 'message':'On your TV, select Wallpaper in launcher settings.'}
        raise ValueError('Open the launcher settings from Home, then select Wallpaper.')
    if action == 'gallery':
        return {'ok':True, **_items(_gallery_dir(adb, _launcher(adb), _user(adb)), payload.get('page',0))}
    if action == 'wallpaper':
        picture = _picture(payload.get('image'))
        thumb = _picture(payload.get('thumbnail'), THUMB_BYTES)
        label = payload.get('name')
        if not isinstance(label, str) or not label.strip() or len(label) > 100 or any(ord(c)<32 for c in label):
            raise ValueError('Give the picture a short name.')
        package = _launcher(adb)
        user = _user(adb)
        directory = _gallery_dir(adb, package, user)
        item = hashlib.sha256(picture).hexdigest()
        filename = 'Dashboard-' + item[:12] + '.jpg'
        # Stage the local gallery only after the TV verifies the picture.
        _save(adb, package, user, picture, filename)
        _cache(directory, picture, thumb, label.strip())
        return {'ok':True,'filename':filename,'id':item,'message':'Added to this TV’s wallpaper collection.'}
    if action == 'reuse-wallpaper':
        item = payload.get('id')
        if not isinstance(item, str) or not re.fullmatch('[a-f0-9]{64}', item):
            raise ValueError('Choose an image from the gallery.')
        package = _launcher(adb)
        user = _user(adb)
        directory = _gallery_dir(adb, package, user)
        src = directory / (item + '.jpg')
        if not src.is_file():
            raise ValueError('This picture is not in the current TV profile’s gallery.')
        picture = src.read_bytes()
        if len(picture) > MAX_BYTES or hashlib.sha256(picture).hexdigest() != item:
            raise ValueError('The saved picture is damaged. Import it again.')
        filename = _slot(directory)
        _save(adb, package, user, picture, filename)
        seen = directory / 'slot-initialized'
        if not seen.exists():
            opened = _picker(adb, package, user)
            if opened:
                _atomic(seen, b'1')
            message = 'In launcher settings → Wallpaper, select ' + filename + ' once. Future selections reuse it.'
        else:
            opened = _open(adb, 'android.intent.action.MAIN', package + '/' + PACKAGE + '.MainActivity', restart=True, user=user)
            message = 'Home reopened. If the picture is unchanged, choose ' + filename + ' in the TV wallpaper picker.'
        if not opened:
            message = 'Picture saved. Open the TV wallpaper picker and choose ' + filename + '.'
        return {'ok':True, 'filename':filename, 'message':message}
    raise ValueError('Unknown appearance action.')
