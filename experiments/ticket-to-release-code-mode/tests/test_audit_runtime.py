import os
from pathlib import Path
import subprocess
import sys
import unittest

from audit_runtime import require_assertions

ROOT=Path(__file__).resolve().parents[1]
MODULES=('audit','live_audit','native_audit','summary_audit','controlled_audit','controlled_smoke','controlled_final')


class AuditRuntimeTests(unittest.TestCase):
    def run_python(self,script,flags=(),optimize=None):
        env=dict(os.environ)
        env.pop('PYTHONOPTIMIZE',None)
        env['PYTHONDONTWRITEBYTECODE']='1'
        if optimize is not None:env['PYTHONOPTIMIZE']=optimize
        return subprocess.run([sys.executable,*flags,'-B','-c',script],cwd=ROOT,
            env=env,capture_output=True,text=True,timeout=30)

    def check_refused(self,flags=(),optimize=None):
        for module in MODULES:
            with self.subTest(module=module,flags=flags,optimize=optimize):
                result=self.run_python('import '+module,flags,optimize)
                self.assertNotEqual(result.returncode,0)
                self.assertIn('Evidence auditing requires Python assertions.',result.stderr)

    def test_normal_python_runs_the_guard(self):
        self.assertIsNone(require_assertions(__debug__))

    def test_optimized_calling_module_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError,'Evidence auditing requires Python assertions.'):
            require_assertions(False)

    def check_compiled_modules_refused(self,optimization):
        for module in MODULES:
            with self.subTest(module=module,optimization=optimization):
                script=('from pathlib import Path; '
                    'source=Path('+repr(module+'.py')+').read_text(); '
                    'exec(compile(source,'+repr(module+'.py')+',"exec",optimize='+str(optimization)+'),'
                    '{"__name__":"compiled_audit"})')
                result=self.run_python(script)
                self.assertNotEqual(result.returncode,0)
                self.assertIn('Evidence auditing requires Python assertions.',result.stderr)

    def test_every_auditor_refuses_explicit_module_optimization_one(self):self.check_compiled_modules_refused(1)
    def test_every_auditor_refuses_explicit_module_optimization_two(self):self.check_compiled_modules_refused(2)

    def test_optimized_guard_helper_cannot_approve_normal_caller(self):
        for optimization in [1,2]:
            with self.subTest(optimization=optimization):
                script=('from pathlib import Path; ns={}; '
                    'exec(compile(Path("audit_runtime.py").read_text(),"audit_runtime.py","exec",optimize='
                    +str(optimization)+'),ns); ns["require_assertions"](True)')
                result=self.run_python(script)
                self.assertNotEqual(result.returncode,0)
                self.assertIn('Evidence auditing requires Python assertions.',result.stderr)

    def test_normal_python_imports_every_auditor(self):
        result=self.run_python(';'.join('import '+m for m in MODULES))
        self.assertEqual(result.returncode,0,result.stderr)

    def test_every_auditor_refuses_O(self):self.check_refused(('-O',))
    def test_every_auditor_refuses_OO(self):self.check_refused(('-OO',))
    def test_every_auditor_refuses_environment_optimization_one(self):self.check_refused(optimize='1')
    def test_every_auditor_refuses_environment_optimization_two(self):self.check_refused(optimize='2')

    def test_optimized_runner_stops_before_startup_or_budget_creation(self):
        result=self.run_python('import controlled_runner',('-O',))
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Evidence auditing requires Python assertions.',result.stderr)


if __name__=='__main__':unittest.main()
