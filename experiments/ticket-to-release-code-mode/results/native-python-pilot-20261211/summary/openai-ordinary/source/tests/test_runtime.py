import threading
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from runtime_supervisor import Supervisor


class Worker:
    token = 'local-private-token'
    def __init__(self): self.starts=self.stops=0
    def start(self): self.starts+=1
    def stop(self): self.stops+=1


class RecoveryTests(unittest.TestCase):
    def supervisor(self):
        value=Supervisor.__new__(Supervisor)
        value.worker=Worker();value.execution_lock=threading.Lock()
        value.broken=False;value.deadline=1
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        value.journal=Path(temp.name)/'executions.jsonl'
        return value

    def test_watchdog_restarts_worker_even_if_settlement_fails(self):
        value=self.supervisor()
        with patch('runtime_supervisor.exchange',side_effect=[{'settled':True},TimeoutError(),TimeoutError()]):
            with self.assertRaisesRegex(RuntimeError,'settlement uncertain'):
                value.execute({'code':'async()=>1','task_token':'a'*48})
        self.assertEqual(value.worker.starts,1)
        self.assertTrue(value.broken)
        with patch('runtime_supervisor.exchange') as exchange:
            with self.assertRaises(RuntimeError):value.execute({'code':'async()=>1','task_token':'a'*48})
            exchange.assert_not_called()

    def test_settlement_failure_stops_and_recovers_a_live_worker(self):
        value=self.supervisor()
        with patch('runtime_supervisor.exchange',side_effect=[{'settled':True},{'result':1},TimeoutError()]):
            with self.assertRaises(RuntimeError):value.execute({'code':'async()=>1','task_token':'a'*48})
        self.assertEqual(value.worker.stops,1)
        self.assertEqual(value.worker.starts,1)
        self.assertTrue(value.broken)


if __name__=='__main__':unittest.main()
