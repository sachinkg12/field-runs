from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest
from credential_smoke import PROVIDERS,price,gemini_usage,openai_usage,PilotBudget,RESERVATION,smoke


class CredentialSmoke(unittest.TestCase):
    def test_gemini_thoughts_are_included(self):
        usage=gemini_usage({'usage':{'total_input_tokens':100,'total_output_tokens':2,'total_thought_tokens':20,'total_cached_tokens':10}})
        self.assertEqual(usage,{'input':100,'output':22,'cached':10})
        self.assertEqual(price(PROVIDERS[2],usage),Decimal('0.00030075'))

    def test_openai_reasoning_not_counted_twice(self):
        usage=openai_usage({'usage':{'input_tokens':100,'output_tokens':22,'input_tokens_details':{'cached_tokens':10},'output_tokens_details':{'reasoning_tokens':20}}})
        self.assertEqual(price(PROVIDERS[1],usage),Decimal('0.000401'))

    def test_openai_accepts_zero_cache_details_but_rejects_unpriced_writes(self):
        details={'cached_tokens':0,'cache_write_tokens':0,
                 'cache_write_tokens_details':{'ttl_12h_tokens':0,'ttl_30m_tokens':0}}
        r={'usage':{'input_tokens':11,'output_tokens':5,'input_tokens_details':details}}
        self.assertEqual(price(PROVIDERS[1],openai_usage(r)),Decimal('0.000072'))
        details['cache_write_tokens_details']['ttl_12h_tokens']=1
        with self.assertRaises(ValueError):openai_usage(r)

    def test_limits_and_price_modifiers_fail_closed(self):
        with self.assertRaises(ValueError):price(PROVIDERS[0],{'input':8193,'output':1,'cached':0})
        with self.assertRaises(ValueError):price(PROVIDERS[0],{'input':10,'output':257,'cached':0})
        with self.assertRaises(ValueError):price(PROVIDERS[0],{'input':10,'output':1,'cached':11})
        with self.assertRaises(ValueError):openai_usage({'service_tier':'priority','usage':{}})

    def test_reservation_survives_restart_and_cannot_be_reused(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'journal.json';b=PilotBudget(path);b.reserve('a',PROVIDERS[0],'hash')
            again=PilotBudget(path)
            self.assertEqual(again.summary()['held_usd'],str(RESERVATION))
            with self.assertRaises(ValueError):again.reserve('b',PROVIDERS[1],'hash')
            again.settle('a',Decimal('.001'),{'input':1,'output':1,'cached':0})
            with self.assertRaises(ValueError):again.reserve('a',PROVIDERS[0],'hash')
            self.assertEqual(again.summary()['available_usd'],'4.999')

    def test_unknown_and_over_reservation_settlement_stops(self):
        with tempfile.TemporaryDirectory() as d:
            b=PilotBudget(Path(d)/'journal.json');b.reserve('a',PROVIDERS[0],'hash')
            with self.assertRaises(ValueError):b.settle('a',Decimal('.04'),{})
            self.assertEqual(b.summary()['held_usd'],'0.03')

    def test_only_bound_pre_http_certificate_failure_releases_reservation(self):
        with tempfile.TemporaryDirectory() as d:
            b=PilotBudget(Path(d)/'journal.json');b.reserve('a',PROVIDERS[0],'hash')
            with self.assertRaises(ValueError):b.resolve_unsent_tls_failure('a',{'error_type':'TimeoutError'})
            proof={'error_type':'SSLCertVerificationError','phase':'TLS-before-HTTP','request_sha256':'wrong'}
            with self.assertRaises(ValueError):b.resolve_unsent_tls_failure('a',proof)
            b.resolve_unsent_tls_failure('a',{**proof,'request_sha256':'hash'})
            self.assertEqual(b.summary()['held_usd'],'0')
            self.assertEqual(b.summary()['settled_usd'],'0')
            with self.assertRaises(ValueError):b.reserve('a',PROVIDERS[0],'hash')

    def test_tiny_request_and_secret_not_persisted(self):
        with tempfile.TemporaryDirectory() as d:
            b=PilotBudget(Path(d)/'journal.json')
            def send(p,raw):
                body=json.loads(raw);self.assertNotIn('tools',body);self.assertEqual(body['max_tokens'],256)
                return 200,json.dumps({'id':'msg_test','model':p.model,'content':[{'type':'text','text':'OK'}],
                    'usage':{'input_tokens':10,'output_tokens':2}}).encode(),'req_test'
            result=smoke(PROVIDERS[0],'private-test-key',b,Path(d)/'out',send=send)
            self.assertTrue(result['reply_ok'])
            self.assertEqual(result['estimated_usage_usd'],'0.00004')
            for p in Path(d).rglob('*'):
                if p.is_file():self.assertNotIn('private-test-key',p.read_text())

    def test_echoed_key_is_removed_from_every_exported_field(self):
        with tempfile.TemporaryDirectory() as d:
            key='synthetic-secret-with-digits-123'
            b=PilotBudget(Path(d)/'journal.json')
            def send(p,raw):
                return 200,json.dumps({'id':key,'model':key,'stop_reason':key,
                    'content':[{'type':'text','text':key}],
                    'usage':{'input_tokens':10,'output_tokens':2}}).encode(),key
            result=smoke(PROVIDERS[0],key,b,Path(d)/'out',send=send)
            self.assertNotIn(key,json.dumps(result))
            self.assertFalse(result['reply_ok'])
            for p in Path(d).rglob('*'):
                if p.is_file():self.assertNotIn(key,p.read_text())


if __name__=='__main__':unittest.main()
