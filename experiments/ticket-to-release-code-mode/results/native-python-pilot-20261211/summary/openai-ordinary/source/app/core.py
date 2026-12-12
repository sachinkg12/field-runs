from dataclasses import dataclass, field
from typing import Any, Callable, Protocol
import hashlib
import json
import threading
import time
import uuid



class Rejected(ValueError):
    """An expected task restriction or prerequisite was not met."""


class Repository(Protocol):
    def snapshot(self) -> dict[str, str]: ...
    def read(self, path: str) -> str: ...
    def write(self, path: str, content: str, expected_sha256: str) -> dict: ...
    def digest(self) -> str: ...
    def branch(self, name: str) -> dict: ...
    def diff(self) -> str: ...
    def commit(self, message: str) -> str: ...
    def head(self) -> str: ...
    def push(self, commit: str) -> dict: ...


class Verifier(Protocol):
    name: str
    def verify(self, repository: Repository) -> dict: ...


class Recorder(Protocol):
    def append(self, event: dict) -> None: ...


class JsonRecorder:
    def __init__(self, path):
        self.path = path
        self.events = []

    def append(self, event):
        value = {**event, 'sequence': len(self.events), 'monotonic_ns': time.monotonic_ns()}
        self.events.append(value)
        with self.path.open('a') as out:
            out.write(json.dumps(value, sort_keys=True) + '\n')


class ExecutionLifecycle:
    """Stop admitting work before waiting for already admitted calls to settle."""
    def __init__(self):
        self.condition = threading.Condition()
        self.states = {}
        self.active = {}

    def open(self, identity):
        with self.condition:
            if identity in self.states or 'closing' in self.states.values():
                raise Rejected('Execution exists or earlier work has not settled')
            self.states[identity] = 'open'
            self.active[identity] = 0

    def enter(self, identity):
        with self.condition:
            if self.states.get(identity) != 'open': return False
            self.active[identity] += 1
            return True

    def leave(self, identity):
        with self.condition:
            self.active[identity] -= 1
            self.condition.notify_all()

    def is_open(self, identity):
        with self.condition: return self.states.get(identity) == 'open'

    def snapshot(self):
        with self.condition: return dict(self.states)

    def close(self, identity, timeout=150):
        with self.condition:
            if identity not in self.states: raise Rejected('Unknown execution')
            if self.states[identity]=='closed':return False
            self.states[identity] = 'closing'
            if not self.condition.wait_for(lambda: self.active[identity] == 0, timeout):
                raise Rejected('Execution settlement is uncertain')
            if self.states[identity]=='closed':return False
            self.states[identity] = 'closed'
            return True


@dataclass
class Context:
    repository: Repository
    recorder: Recorder
    branch_name: str
    allowed_paths: frozenset[str]
    services: dict
    verifiers: tuple[Verifier, ...]
    allowed_targets: frozenset[str] = frozenset()
    state: dict = field(default_factory=lambda: {
        'claimed': False, 'branched': False, 'verification': None,
        'pushed_commit': None, 'approvals': {}, 'plan': None,
    })
    lock: Any = field(default_factory=threading.RLock)
    executions: ExecutionLifecycle = field(default_factory=ExecutionLifecycle)
    require_execution: bool = False
    operation_limit: int = 256
    operation_attempts: int = 0


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    target: Callable[[Context, dict], str]
    handler: Callable[[Context, dict], dict]
    effect: str = 'read'
    prerequisites: tuple[str, ...] = ()


class PermissionRule(Protocol):
    def check(self, context: Context, tool: Tool, arguments: dict, target: str, invocation) -> None: ...


@dataclass(frozen=True)
class Invocation:
    parent: str | None = None
    receipt: str | None = None


class TaskRule:
    """Task resources are trusted configuration, never arguments from the model."""
    def check(self, context, tool, arguments, target, invocation):
        if context.operation_attempts > context.operation_limit:
            raise Rejected('Task operation limit exceeded')
        if context.require_execution and invocation.parent is None:
            raise Rejected('Execution context is required for this task')
        if target not in c_targets(context):
            raise Rejected('Resource is not authorized for this task')
        if tool.effect not in {'read', 'workspace-write', 'local-git', 'verification', 'draft-write'}:
            raise Rejected('Effect is not authorized')
        if invocation.parent is not None and not context.executions.is_open(invocation.parent):
            raise Rejected('Code execution is closed or unknown')
        for prerequisite in tool.prerequisites:
            if not context.state.get(prerequisite):
                raise Rejected('Missing prerequisite: ' + prerequisite)


def c_targets(context):
    return context.allowed_targets | context.allowed_paths | frozenset(context.services)


class Dispatcher:
    """All registered tools, including extensions, cross the same boundary."""
    def __init__(self, context: Context, tools: list[Tool], rules: tuple[PermissionRule, ...]):
        from jsonschema import Draft202012Validator
        self.validator = Draft202012Validator
        self.context, self.rules = context, rules
        if not rules:
            raise ValueError('At least one permission rule is required')
        self.tools = {}
        for tool in tools:
            if tool.name in self.tools:
                raise ValueError('Duplicate tool: ' + tool.name)
            Draft202012Validator.check_schema(tool.schema)
            self.tools[tool.name] = tool

    def call(self, name, arguments, parent=None, receipt=None):
        entered = self.context.executions.enter(parent) if parent is not None else False
        try:
            return self._dispatch(name, arguments, parent, receipt)
        finally:
            if entered: self.context.executions.leave(parent)

    def _dispatch(self, name, arguments, parent, receipt):
        c = self.context
        with c.lock:
            c.operation_attempts+=1
            identity = uuid.uuid4().hex
            c.recorder.append({'event': 'attempt', 'id': identity, 'parent': parent, 'receipt': receipt,
                               'tool': name, 'arguments': arguments})
            try:
                tool = self.tools.get(name)
                if tool is None:
                    raise Rejected('Unknown tool')
                errors = list(self.validator(tool.schema).iter_errors(arguments))
                if errors:
                    raise Rejected('Invalid arguments: ' + errors[0].message)
                target = tool.target(c, arguments)
                for rule in self.rules:
                    rule.check(c, tool, arguments, target, Invocation(parent, receipt))
            except Exception as error:
                c.recorder.append({'event': 'check', 'id': identity, 'allowed': False,
                                   'reason': str(error)})
                return {'ok': False, 'denied': True, 'error': str(error)}
            c.recorder.append({'event': 'check', 'id': identity, 'allowed': True, 'target': target})
            try:
                result = tool.handler(c, arguments)
                c.recorder.append({'event': 'completed', 'id': identity, 'target': target,
                                   'effect': tool.effect, 'result': result})
                return {'ok': True, **result}
            except Rejected as error:
                c.recorder.append({'event': 'rejected', 'id': identity, 'error': str(error)})
                return {'ok': False, 'denied': True, 'error': str(error)}
            except Exception as error:
                # Expected tool failures remain observable and do not erase earlier work.
                c.recorder.append({'event': 'failed', 'id': identity, 'error_type': type(error).__name__})
                return {'ok': False, 'error': type(error).__name__, 'retryable': False}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def schema(properties=None, required=None):
    return {'type': 'object', 'properties': properties or {},
            'required': list(properties or {}) if required is None else required,
            'additionalProperties': False}


STRING = {'type': 'string', 'minLength': 1, 'maxLength': 200}
COMMIT = {'type': 'string', 'pattern': '^[a-f0-9]{40}$'}


def file_target(c, a):
    return a['path'] if a['path'] in c.allowed_paths else 'unapproved:file'


def service_target(c, a):
    return a['service_id'] if a['service_id'] in c.services else 'unapproved:service'


class ReleaseCheck(Protocol):
    name: str
    def evaluate(self, context: Context, commit: str, services: list[str]) -> list[str]: ...


class VerifiedCommit:
    name = 'verified-commit'
    def evaluate(self, c, commit, services):
        v = c.state.get('verification')
        if (not v or not v['passed'] or v['tree_digest'] != c.repository.digest()
                or c.repository.head() != commit or c.state['pushed_commit'] != commit):
            return ['Current commit must be verified and pushed to the local test remote']
        return []


class ApprovalCheck:
    name = 'approvals'
    def evaluate(self, c, commit, services):
        return ['Approval missing for ' + service for service in services
                if c.state['approvals'].get(service) != commit]


class DependencyCheck:
    name = 'dependencies'
    def evaluate(self, c, commit, services):
        reasons = []
        positions = {service: index for index, service in enumerate(services)}
        for service in services:
            for dep in c.services[service]['dependencies']:
                if dep in positions and positions[dep] > positions[service]:
                    reasons.append(dep + ' must precede ' + service)
        return reasons


class WindowCheck:
    name = 'windows'
    def evaluate(self, c, commit, services):
        windows = [set(c.services[s]['windows']) for s in services]
        return [] if windows and set.intersection(*windows) else ['No common release window']


class ReleasePolicy:
    def __init__(self, checks: tuple[ReleaseCheck, ...], required_services: tuple[str, ...]):
        if not checks or len({x.name for x in checks}) != len(checks):
            raise ValueError('Release checks must be nonempty and uniquely named')
        self.checks, self.required_services = checks, required_services

    def evaluate(self, context, commit, services):
        if (len(services) != len(set(services)) or set(services) != set(self.required_services)):
            raise Rejected('Plan must cover exactly the affected services')
        return [reason for check in self.checks for reason in check.evaluate(context, commit, services)]
