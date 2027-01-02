"""Read (never execute) the upstream Dockerfile's plugin packaging rules."""
import argparse
import json
import re
import shutil
from pathlib import Path


def rules(text):
    stages = re.findall(r'(?ms)^FROM[^\n]*\sAS prepare_plugins\s*\n(.*?)(?=^FROM|\Z)', text)
    if len(stages) != 1:
        raise ValueError('Cannot identify official prepare_plugins stage')
    stage = stages[0]
    refs = re.findall(r'(?m)^ARG MOVIEPILOT_PLUGINS_REF="([A-Za-z0-9_./-]+)"', stage)
    directories = re.findall(r'cp -a "\$\{plugin_root\}/(plugins\.v\d+)/\." /plugins/;?', stage)
    flags = re.findall(r'select\(\.value\.(v\d+) == true\)', stage)
    if len(refs) != 1 or len(directories) != 1 or len(flags) > 1:
        raise ValueError('Official plugin rules changed: review required; refusing a v2/v3 fallback')
    # Reject additional commands: unknown changes must not silently use stale rules.
    known = [
        r'ARG TARGETARCH',
        r'ARG MOVIEPILOT_PLUGINS_REF="[A-Za-z0-9_./-]+"', r'RUN set -eu;',
        r'test -n "\$\{MOVIEPILOT_PLUGINS_REF\}";',
        r'curl -fsSL "https://github.com/jxxghp/MoviePilot-Plugins/archive/\$\{MOVIEPILOT_PLUGINS_REF\}.zip" -o /tmp/plugins.zip;',
        r'busybox unzip -q /tmp/plugins.zip -d /tmp/plugins-src;',
        r'plugin_root="\$\(find /tmp/plugins-src -mindepth 1 -maxdepth 1 -type d -print -quit\)";',
        r'test -n "\$\{plugin_root\}";', r'mkdir -p /plugins;',
        r'cp -a "\$\{plugin_root\}/plugins\.v\d+/\." /plugins/;?',
        r"jq -r 'to_entries\[\] \| select\(\.value\.v\d+ == true\) \| \.key' \"\$\{plugin_root\}/package.json\" \| awk '\{print tolower\(\$0\)\}' \|",
        r'while read -r plugin_id; do', r'if \[ ! -d "/plugins/\$\{plugin_id\}" \]; then',
        r'cp -a "\$\{plugin_root\}/plugins/\$\{plugin_id\}" /plugins/;', r'fi;', r'done',
        r'case "\$\{TARGETARCH:-\$\(uname -m\)\}" in',
        r'arm64\|aarch64\) native=arm64; other=x64 ;;',
        r'amd64\|x86_64\) native=x64; other=arm64 ;;',
        r'\*\) exit 0 ;;', r'esac;',
        r'for archive in /plugins/lunatvsource/vendor/n_m3u8dl_re/N_m3u8DL-RE_\*_linux-"\$\{native\}"_\*.tar.gz; do',
        r'\[ -s "\$archive" \] \|\| continue;',
        r'counterpart="\$\{archive%_linux-\*\}_linux-\$\{other\}_\$\{archive##\*_linux-\$\{native\}_\}";',
        r'if \[ -f "\$counterpart" \]; then rm -- "\$counterpart"; fi;',
    ]
    for line in stage.splitlines():
        line = line.strip().removesuffix('\\').strip()
        if line and not line.startswith('#') and not any(re.fullmatch(p, line) for p in known):
            raise ValueError(f'Unrecognized official plugin instruction: {line}')
    if bool(flags) != ('while read -r plugin_id; do' in stage):
        raise ValueError('Incomplete official common-plugin selection rule')
    return refs[0], directories[0], flags[0] if flags else '-'


def copy_plugins(source, destination, directory, flag, arch=None):
    if not (source / directory).is_dir():
        raise ValueError(f'Official plugin directory missing: {directory}')
    shutil.copytree(source / directory, destination, dirs_exist_ok=True)
    if flag != '-':
        packages = json.loads((source / 'package.json').read_text(encoding='utf-8'))
        for name, metadata in packages.items():
            if metadata.get(flag) is not True:
                continue
            plugin_id = name.lower()
            if not re.fullmatch(r'[a-z0-9_-]+', plugin_id):
                raise ValueError(f'Unsafe plugin id: {name}')
            if not (destination / plugin_id).is_dir():
                shutil.copytree(source / 'plugins' / plugin_id, destination / plugin_id)
    # 与官方一致：仅在本机包存在时删除同版本的异构包，不动许可和其它资源。
    if arch is not None:
        native, other = ('arm64', 'x64') if arch == 'armv8' else ('x64', 'arm64')
        vendor = destination / 'lunatvsource/vendor/n_m3u8dl_re'
        for archive in vendor.glob(f'N_m3u8DL-RE_*_linux-{native}_*.tar.gz'):
            if not archive.is_file() or archive.stat().st_size == 0:
                continue
            prefix, suffix = archive.name.rsplit(f'_linux-{native}_', 1)
            counterpart = vendor / f'{prefix}_linux-{other}_{suffix}'
            if counterpart.is_file():
                counterpart.unlink()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('dockerfile', type=Path)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--destination', type=Path)
    parser.add_argument('--arch', choices=['x86_64', 'armv8'])
    args = parser.parse_args()
    ref, directory, flag = rules(args.dockerfile.read_text(encoding='utf-8'))
    if args.source or args.destination:
        if not (args.source and args.destination):
            parser.error('Both source and destination are required')
        copy_plugins(args.source, args.destination, directory, flag, args.arch)
    print(ref, directory, flag, sep='\t')
