"""Save and check an existing PI site's images without copying container state."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import time

SERVICES = (
    'backend', 'frontend', 'gateway', 'pi-invoice-dashboard', 'pi-chat-sync',
    'pi-task-archive-sync', 'pi-task-planning-runtime', 'postgres', 'document-renderer',
)


def docker(*args):
    return subprocess.check_output(['docker', *args], text=True).strip()


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def check_images(root):
    expected = dict(line.split() for line in (root / 'stack.ids').read_text().splitlines())
    services = json.loads((root / 'images.json').read_text())['services']
    if set(services) != set(SERVICES) or {v['image'] for v in services.values()} != set(expected):
        raise ValueError('Incomplete image inventory')
    for name in SERVICES:
        tag = services[name]['image']
        with tarfile.open(root / (name + '.tar')) as archive:
            entries = json.load(archive.extractfile('manifest.json'))
            if len(entries) != 1 or tag not in entries[0]['RepoTags']:
                raise ValueError('Wrong tag for ' + name)
            entry = entries[0]
            config = archive.extractfile(entry['Config']).read()
            if 'sha256:' + hashlib.sha256(config).hexdigest() != expected[tag]:
                raise ValueError('Wrong image ID for ' + name)
            layers = json.loads(config)['rootfs']['diff_ids']
            if len(layers) != len(entry['Layers']):
                raise ValueError('Incomplete layers for ' + name)
            for layer, digest in zip(entry['Layers'], layers):
                h = hashlib.sha256()
                with archive.extractfile(layer) as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        h.update(block)
                if 'sha256:' + h.hexdigest() != digest:
                    raise ValueError('Layer mismatch for ' + name)
        print(name, expected[tag], flush=True)
    return expected


def save(root, project, version):
    root.mkdir(mode=0o700)
    services = {}
    with (root / 'stack.ids').open('x') as ids:
        for name in SERVICES:
            container = docker('ps', '-q', '--filter', 'label=com.docker.compose.project=' + project,
                               '--filter', 'label=com.docker.compose.service=' + name).splitlines()
            if len(container) != 1:
                raise ValueError('Expected one running container for ' + name)
            image = docker('inspect', '-f', '{{.Image}}', container[0])
            tag = 'pi-release/' + name + ':' + version
            existing = docker('image', 'ls', '--no-trunc', '--format', '{{.ID}}', tag)
            if existing and existing != image:
                raise ValueError('Version already exists for ' + name)
            docker('tag', image, tag)
            services[name] = {'image': tag}
            print(tag, image, file=ids)
    (root / 'images.json').write_text(json.dumps({'services': services}, indent=2))
    for name in SERVICES:
        temp = root / (name + '.partial')
        with temp.open('xb') as out, subprocess.Popen(
                ['docker', 'save', services[name]['image']], stdout=subprocess.PIPE) as proc:
            for block in iter(lambda: proc.stdout.read(262144), b''):
                out.write(block)
                time.sleep(0.018)
            if proc.wait():
                raise RuntimeError('Export failed for ' + name)
        temp.rename(root / (name + '.tar'))
    check_images(root)
    files = ['images.json', 'stack.ids'] + [name + '.tar' for name in SERVICES]
    (root / 'SHA256SUMS').write_text(''.join(sha(root / p) + '  ' + p + '\n' for p in files))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['save', 'verify', 'load'])
    parser.add_argument('directory', type=Path)
    parser.add_argument('--project')
    parser.add_argument('--version')
    args = parser.parse_args()
    if args.action == 'save':
        if not args.project or not args.version:
            parser.error('save requires --project and --version')
        save(args.directory, args.project, args.version)
        return
    expected = check_images(args.directory)
    if args.action == 'load':
        for tag, image in expected.items():
            existing = docker('image', 'ls', '--no-trunc', '--format', '{{.ID}}', tag)
            if existing and existing != image:
                raise ValueError('Existing tag differs: ' + tag)
        for name in SERVICES:
            docker('load', '-i', str(args.directory / (name + '.tar')))
        for tag, image in expected.items():
            if docker('image', 'inspect', '-f', '{{.Id}}', tag) != image:
                raise ValueError('Loaded image differs: ' + tag)


if __name__ == '__main__':
    main()
