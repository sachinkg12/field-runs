import json
import signal
import threading
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from runtime_supervisor import Supervisor, WorkerProcess, WorkerUnavailable


class Worker:
    token = 'local-private-token'
    instance = 'test-worker-instance'

    def __init__(self):
        self.starts = self.stops = 0
        self.start_entered = threading.Event()
        self.allow_start = threading.Event()
        self.fail_start = False

    def start(self, cancel=None):
        self.starts += 1
        self.start_entered.set()
        while not self.allow_start.wait(.01):
            if cancel is not None and cancel.is_set():
                raise RuntimeError('Startup cancelled')
        if self.fail_start:
            raise RuntimeError('Startup failed')

    def stop(self):
        self.stops += 1


class RecoveryTests(unittest.TestCase):
    def supervisor(self):
        value = Supervisor.__new__(Supervisor)
        value.worker = Worker()
        value.execution_lock = threading.Lock()
        value.journal_lock = threading.Lock()
        value.broken = value.recovering = False
        value.stopping = threading.Event()
        value.recovery_thread = None
        value.deadline = 1
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        value.journal = Path(temp.name)/'executions.jsonl'
        self.addCleanup(self.finish_recovery, value)
        return value

    def finish_recovery(self, value):
        value.stopping.set()
        value.worker.allow_start.set()
        if value.recovery_thread:
            value.recovery_thread.join(3)
            self.assertFalse(value.recovery_thread.is_alive())

    def execute(self, value):
        return value.execute({'code': 'async()=>1', 'task_token': 'a'*48})

    def test_timeout_returns_after_settlement_without_waiting_for_cold_start(self):
        value = self.supervisor()
        def exchange(url, *args, **kwargs):
            if url.endswith('/execute'):
                raise TimeoutError()
            if args[0]['action'] == 'close':
                self.assertEqual(value.worker.stops, 1)
                self.assertEqual(value.worker.starts, 0)
            return {'settled': True}
        with patch('runtime_supervisor.exchange', side_effect=exchange):
            result = self.execute(value)
        self.assertTrue(result['watchdog_stopped'])
        self.assertTrue(result['execution_closed'])
        self.assertTrue(result['worker_recovering'])
        self.assertTrue(value.worker.start_entered.wait(2))
        self.assertFalse(value.worker.allow_start.is_set())
        self.assertFalse(value.ready)
        with patch('runtime_supervisor.exchange') as exchange:
            with self.assertRaises(WorkerUnavailable) as error:
                self.execute(value)
            self.assertTrue(error.exception.retryable)
            exchange.assert_not_called()
        value.worker.allow_start.set()
        value.recovery_thread.join(2)
        self.assertFalse(value.recovery_thread.is_alive())
        self.assertTrue(value.ready)
        events = [json.loads(line) for line in value.journal.read_text().splitlines()]
        positions = {event['event']: i for i,event in enumerate(events)}
        self.assertLess(positions['worker-stopped'], positions['closed'])
        self.assertLess(positions['closed'], positions['result'])
        self.assertLess(positions['result'], positions['worker-recovery-started'])
        self.assertLess(positions['worker-recovery-started'], positions['worker-ready'])

    def test_recovered_worker_accepts_another_execution(self):
        value = self.supervisor()
        value.worker.allow_start.set()
        with patch('runtime_supervisor.exchange', side_effect=[{}, TimeoutError(), {}]):
            self.execute(value)
        value.recovery_thread.join(2)
        with patch('runtime_supervisor.exchange', side_effect=[{}, {'result': 42}, {}]):
            result = self.execute(value)
        self.assertEqual(result['result'], 42)
        self.assertFalse(result['worker_recovering'])
        self.assertEqual(value.worker.starts, 1)

    def test_recovery_failure_remains_unavailable(self):
        value = self.supervisor()
        value.worker.fail_start = True
        value.worker.allow_start.set()
        with patch('runtime_supervisor.exchange', side_effect=[{}, TimeoutError(), {}]):
            self.execute(value)
        value.recovery_thread.join(2)
        self.assertTrue(value.broken)
        self.assertFalse(value.ready)
        with patch('runtime_supervisor.exchange') as exchange:
            with self.assertRaises(WorkerUnavailable) as error:
                self.execute(value)
            self.assertFalse(error.exception.retryable)
            exchange.assert_not_called()

    def test_settlement_failure_never_reopens_admission_or_restarts_worker(self):
        for execution_result in [TimeoutError(), {'result': 1}]:
            with self.subTest(execution_result=execution_result):
                value = self.supervisor()
                with patch('runtime_supervisor.exchange', side_effect=[{}, execution_result, TimeoutError()]):
                    with self.assertRaisesRegex(RuntimeError, 'settlement uncertain'):
                        self.execute(value)
                self.assertTrue(value.broken)
                self.assertFalse(value.recovering)
                self.assertIsNone(value.recovery_thread)
                self.assertEqual(value.worker.starts, 0)
                with patch('runtime_supervisor.exchange') as exchange:
                    with self.assertRaises(WorkerUnavailable):
                        self.execute(value)
                    exchange.assert_not_called()

    def test_termination_failure_cannot_start_recovery(self):
        value = self.supervisor()
        value.worker.stop = Mock(side_effect=OSError('Kill failed'))
        with patch('runtime_supervisor.exchange', side_effect=[{}, TimeoutError(), {}]):
            with self.assertRaisesRegex(RuntimeError, 'termination uncertain'):
                self.execute(value)
        self.assertTrue(value.broken)
        self.assertFalse(value.ready)
        self.assertIsNone(value.recovery_thread)

    def test_shutdown_cancels_and_joins_recovery_before_final_stop(self):
        value = self.supervisor()
        with patch('runtime_supervisor.exchange', side_effect=[{}, TimeoutError(), {}]):
            self.execute(value)
        self.assertTrue(value.worker.start_entered.wait(2))
        with patch('runtime_supervisor.ThreadingHTTPServer.server_close'):
            value.server_close()
        self.assertFalse(value.recovery_thread.is_alive())
        self.assertTrue(value.stopping.is_set())
        self.assertFalse(value.ready)
        self.assertGreaterEqual(value.worker.stops, 2)

    def test_shutdown_joins_recovery_published_during_inflight_settlement(self):
        value = self.supervisor()
        settling = threading.Event()
        allow_settlement = threading.Event()
        recovery_recording = threading.Event()
        allow_record = threading.Event()
        closed = threading.Event()
        failures = []
        record = value.record
        def delayed_record(event):
            if event['event'] == 'worker-recovery-started':
                recovery_recording.set()
                if not allow_record.wait(3):
                    raise RuntimeError('Test recovery journal gate timed out')
            record(event)
        value.record = delayed_record
        def exchange(url, *args, **kwargs):
            if url.endswith('/execute'):
                raise TimeoutError()
            if args[0]['action'] == 'close':
                settling.set()
                if not allow_settlement.wait(3):
                    raise RuntimeError('Test settlement gate timed out')
            return {}
        def execute():
            try:self.execute(value)
            except Exception as error:failures.append(error)
        def close():
            try:
                value.server_close()
                closed.set()
            except Exception as error:failures.append(error)
        executing = threading.Thread(target=execute)
        closing = threading.Thread(target=close)
        try:
            with patch('runtime_supervisor.exchange', side_effect=exchange), \
                 patch('runtime_supervisor.ThreadingHTTPServer.server_close'):
                executing.start()
                self.assertTrue(settling.wait(2))
                closing.start()
                self.assertTrue(value.stopping.wait(2))
                allow_settlement.set()
                self.assertTrue(recovery_recording.wait(2))
                self.assertFalse(closed.wait(.05), 'Shutdown returned with recovery still running')
                allow_record.set()
                executing.join(2)
                closing.join(2)
        finally:
            allow_settlement.set()
            allow_record.set()
            if executing.ident is not None:executing.join(3)
            if closing.ident is not None:closing.join(3)
        self.assertFalse(executing.is_alive())
        self.assertFalse(closing.is_alive())
        self.assertTrue(closed.is_set())
        self.assertFalse(value.recovery_thread.is_alive())
        self.assertEqual(failures, [])


class WorkerProcessTests(unittest.TestCase):
    def test_wrong_instance_cannot_bypass_startup_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = WorkerProcess.__new__(WorkerProcess)
            worker.folder = Path(tmp)
            worker.config = worker.folder/'worker-config.json'
            worker.config.write_text(json.dumps({'vars': {}}))
            worker.stop = Mock()
            process = Mock()
            process.poll.return_value = None
            probe = Mock()
            probe.connect_ex.return_value = 1
            with patch('runtime_supervisor.socket.socket') as socket_factory, \
                 patch('runtime_supervisor.subprocess.Popen', return_value=process), \
                 patch('runtime_supervisor.exchange', return_value={'instance': 'wrong'}), \
                 patch('runtime_supervisor.time.monotonic', side_effect=[0, 0, 61]), \
                 patch('runtime_supervisor.time.sleep'):
                socket_factory.return_value.__enter__.return_value = probe
                with self.assertRaisesRegex(RuntimeError, 'startup deadline'):
                    worker.start()
            worker.stop.assert_called_once()
            worker.log.close()

    def test_stop_kills_process_group_even_when_parent_exits_on_term(self):
        worker = WorkerProcess.__new__(WorkerProcess)
        worker.process = Mock(pid=12345)
        worker.log = Mock()
        with patch('runtime_supervisor.os.killpg') as kill:
            worker.stop()
        self.assertEqual(kill.call_args_list[0].args, (12345, signal.SIGTERM))
        self.assertEqual(kill.call_args_list[1].args, (12345, signal.SIGKILL))
        self.assertIsNone(worker.process)
        self.assertIsNone(worker.log)


if __name__ == '__main__':
    unittest.main()
