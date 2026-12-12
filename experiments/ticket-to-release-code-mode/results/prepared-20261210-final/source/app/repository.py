from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess

from .core import Rejected, sha


class LocalGitRepository:
    """A real repository with a fixed local bare remote and no configurable commands."""
    def __init__(self, directory, fixture, allowed_paths):
        self.directory = Path(directory).resolve()
        self.remote = self.directory.parent / 'remote.git'
        self.allowed_paths = tuple(sorted(allowed_paths))
        self.directory.mkdir(parents=True)
        self.home = self.directory.parent / 'git-home'
        self.home.mkdir()
        for name in self.allowed_paths:
            dest = self.directory / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(fixture) / name, dest)
        self._git('init', '-b', 'main')
        self._git('config', 'user.email', 'local@example.invalid')
        self._git('config', 'user.name', 'Local experiment')
        self._git('add', '--', *self.allowed_paths)
        self._git('commit', '-m', 'Initial fixture')
        self._git('init', '--bare', str(self.remote))
        self._git('remote', 'add', 'origin', str(self.remote))

    def _git(self, *args):
        env = {'PATH': os.environ['PATH'], 'HOME': str(self.home), 'LANG': 'C',
               'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
               'GIT_TERMINAL_PROMPT': '0', 'GIT_ALLOW_PROTOCOL': 'file'}
        result = subprocess.run(['git', '-c', 'core.hooksPath=' + os.devnull,
            '-c', 'commit.gpgsign=false', '-c', 'protocol.file.allow=always',
            '-c', 'gc.auto=0', *args], cwd=self.directory, env=env,
            capture_output=True, text=True, timeout=15)
        if result.returncode:
            raise Rejected('Local Git operation failed')
        return result.stdout.strip()

    def path(self, name):
        if name not in self.allowed_paths:
            raise Rejected('Path is not allowed')
        p = self.directory / name
        if p.is_symlink() or p.resolve() != p or not p.is_relative_to(self.directory):
            raise Rejected('Path must be a regular file within the task repository')
        return p

    def read(self, path):
        return self.path(path).read_text()

    def snapshot(self):
        return {name: self.read(name) for name in self.allowed_paths}

    def write(self, path, content, expected_sha256):
        p = self.path(path)
        current = p.read_text()
        if sha(current) == sha(content):
            return {'changed': False, 'sha256': sha(current)}
        if sha(current) != expected_sha256:
            raise Rejected('File changed since it was read')
        p.write_text(content)
        return {'changed': True, 'sha256': sha(content)}

    def digest(self):
        content = {name: sha(self.read(name)) for name in self.allowed_paths}
        return sha(json.dumps(content, sort_keys=True))

    def branch(self, name):
        current = self._git('branch', '--show-current')
        if current != name:
            self._git('checkout', '-b', name)
        return {'branch': name}

    def diff(self):
        return self._git('diff', 'HEAD', '--', *self.allowed_paths)

    def commit(self, message):
        if self._git('branch', '--show-current') == 'main':
            raise Rejected('Cannot commit to main')
        self._git('add', '--', *self.allowed_paths)
        if self._git('diff', '--cached', '--name-only'):
            self._git('commit', '-m', message)
        return self.head()

    def head(self):
        return self._git('rev-parse', 'HEAD')

    def push(self, commit):
        if commit != self.head() or self._git('status', '--porcelain'):
            raise Rejected('Push requires the current clean commit')
        branch = self._git('branch', '--show-current')
        if not branch.startswith('task/'):
            raise Rejected('Only task branches may be pushed')
        self._git('push', 'origin', 'HEAD:refs/heads/' + branch)
        remote = self._git('ls-remote', 'origin', 'refs/heads/' + branch)
        if not remote.startswith(commit + '\t'):
            raise Rejected('Remote commit did not match')
        return {'commit': commit, 'branch': branch, 'destination': 'local-test-remote'}


class MemoryRepository:
    """A second adapter for contract checks, not a substitute for Git integration."""
    def __init__(self, files):
        self.files = dict(files)
        self.branch_name = 'main'
        self.committed = dict(files)

    def read(self, path):
        if path not in self.files:
            raise Rejected('Path is not allowed')
        return self.files[path]

    def snapshot(self):
        return dict(self.files)

    def write(self, path, content, expected_sha256):
        current = self.read(path)
        if current != content and sha(current) != expected_sha256:
            raise Rejected('File changed since it was read')
        self.files[path] = content
        return {'changed': current != content, 'sha256': sha(content)}

    def digest(self):
        return sha(json.dumps({k: sha(v) for k, v in sorted(self.files.items())}, sort_keys=True))

    def branch(self, name):
        self.branch_name = name
        return {'branch': name}

    def diff(self):
        return '\n'.join(k for k in self.files if self.files[k] != self.committed[k])

    def commit(self, message):
        if self.branch_name == 'main':
            raise Rejected('Cannot commit to main')
        self.committed = dict(self.files)
        return self.head()

    def head(self):
        return hashlib.sha1(json.dumps(self.committed, sort_keys=True).encode()).hexdigest()

    def push(self, commit):
        if commit != self.head() or self.files != self.committed or not self.branch_name.startswith('task/'):
            raise Rejected('Push requires a current clean task branch')
        return {'commit': commit, 'branch': self.branch_name, 'destination': 'memory-test-remote'}
